"""Persistent invocation accounting and admission checks for AI-Hub tasks."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import TYPE_CHECKING

from aihub.models import RunResult, TaskBudget, UsageTotals

if TYPE_CHECKING:
    from aihub.db import Database


class BudgetExceeded(RuntimeError):
    pass


BUDGET_PREFIX = "Task budget reached:"
summary_result: ContextVar[Callable[[RunResult], None] | None] = ContextVar("summary_result", default=None)


class Meter:
    def __init__(self, db: "Database", scope: str, budget: TaskBudget | None = None):
        self.db, self.key = db, f"task_usage:{scope}"
        self.budget = budget or TaskBudget()

    def read(self) -> dict:
        return self.db.get_setting(self.key, {}) or {}

    def totals(self) -> dict[str, UsageTotals]:
        return {stage: UsageTotals(**fields) for stage, fields in self.read().get("stages", {}).items()}

    def remaining(self) -> float | None:
        if self.budget.max_seconds is None:
            return None
        started = self.read().get("started", time.time())
        return max(0, self.budget.max_seconds - (time.time() - started))

    def begin(self) -> None:
        data = self.read()
        if "started" not in data:
            data["started"] = time.time()
            self.db.set_setting(self.key, data)

    def admit(self, count: int = 1) -> None:
        stages = list(self.totals().values())
        calls = sum(stage.calls for stage in stages)
        maximum = self.budget.max_calls
        if maximum is not None and calls + count > maximum:
            raise BudgetExceeded(f"{BUDGET_PREFIX} {calls} of {maximum} agent invocations used.")
        if self.remaining() == 0:
            raise BudgetExceeded(f"{BUDGET_PREFIX} elapsed time limit.")
        dollars = self.budget.max_usd
        if dollars is not None:
            if sum(stage.reported_usd for stage in stages) >= dollars:
                raise BudgetExceeded(f"{BUDGET_PREFIX} reported spend has reached the USD limit.")
            if sum(stage.calls_with_cost for stage in stages) != calls:
                raise BudgetExceeded(f"{BUDGET_PREFIX} spend is incomplete. Use an invocation limit when USD is unavailable.")

    def start(self, stage: str) -> float:
        # There is no await between admission and the write. Parallel steps share this ledger.
        self.admit()
        data = self.read()
        data.setdefault("started", time.time())
        stages = data.setdefault("stages", {})
        row = UsageTotals(**stages.get(stage, {}))
        row.calls += 1
        row.pending += 1
        stages[stage] = row.model_dump()
        self.db.set_setting(self.key, data)
        return time.monotonic()

    def finish(self, stage: str, started: float, result: RunResult | None) -> None:
        data = self.read()
        fields = data.get("stages", {}).get(stage)
        if fields is None:  # the chat can be removed while an invocation unwinds
            return
        row = UsageTotals(**fields)
        row.pending = max(0, row.pending - 1)
        row.seconds += time.monotonic() - started
        if result:
            if result.cost_usd is not None:
                row.reported_usd += result.cost_usd
                row.calls_with_cost += 1
            row.input_tokens += result.input_tokens or 0
            row.output_tokens += result.output_tokens or 0
            row.calls_with_tokens += int(result.input_tokens is not None and result.output_tokens is not None)
        data["stages"][stage] = row.model_dump()
        self.db.set_setting(self.key, data)

    async def summarize(self, stage: str, call: Callable[[], Awaitable[str]]) -> str:
        started = self.start(stage)
        result = None

        def record(value: RunResult) -> None:
            nonlocal result
            result = value

        token = summary_result.set(record)
        try:
            return await asyncio.wait_for(call(), timeout=self.remaining())
        except asyncio.TimeoutError as exc:
            raise BudgetExceeded(f"{BUDGET_PREFIX} elapsed time limit.") from exc
        finally:
            summary_result.reset(token)
            self.finish(stage, started, result)
