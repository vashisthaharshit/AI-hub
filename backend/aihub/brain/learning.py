"""Learning from history: which model sizes actually pass which kinds of steps.

Every attempt at a Brain step is logged (step type, difficulty, agent, model,
model size, mode, passed?, how it was checked, tokens, cost). Only passes with
real evidence count (brain/verify.py: a check command or the tests passed); a
pass on the agent's word alone would teach "small models are fine" from steps
nobody checked. The router reads the totals:

  - a SMALLER model size has passed this kind of step often enough
    (>= MIN_SAMPLES tries, >= DOWN_RATE passed) -> use the smaller size (cheaper)
  - the planned size fails this kind of step too often
    (>= MIN_SAMPLES tries, < UP_RATE passed)   -> go one size up (fewer retries)

Best mode never steps down. Everything stays explainable: the step's reason
says what was learned ("learned: small models passed 9 of 10 easy test steps").
Stats are shared across workspaces (they're about the agents, not the repo).
"""

from aihub.db import Database
from aihub.models import BrainLearning, StepStat

MIN_SAMPLES = 5
DOWN_RATE = 0.85
UP_RATE = 0.6
TIERS = ("small", "medium", "strong")

Stats = dict[tuple[str, str, str], tuple[int, int]]   # (type, difficulty, tier) -> (passed, total)
Costs = dict[tuple[str, str, str], float]


def load(db: Database, rows: list[dict] | None = None) -> Stats:
    return {(r["step_type"], r["difficulty"], r["tier"]): (int(r["passed"] or 0), int(r["total"]))
            for r in (rows if rows is not None else db.step_stats())}


def costs_per_verified_pass(rows: list[dict]) -> Costs:
    """Include failed and unverified attempts in spend. Require complete pricing and a sample."""
    return {(row["step_type"], row["difficulty"], row["tier"]): row["reported_usd"] / row["passed"]
            for row in rows
            if row["priced"] == row["attempts"] and row["passed"] >= MIN_SAMPLES}


def lower_verified_cost(level: int, step_type: str, difficulty: str,
                        stats: Stats | None, costs: Costs | None) -> tuple[int, str | None]:
    if not stats or not costs:
        return level, None
    key = (step_type, difficulty, TIERS[level])
    if key not in costs:
        return level, None
    wins, total = stats[key]
    for other in sorted(range(len(TIERS)), key=lambda n: costs.get((step_type, difficulty, TIERS[n]), float("inf"))):
        candidate = (step_type, difficulty, TIERS[other])
        passed, count = stats.get(candidate, (0, 1))
        if (candidate in costs and costs[candidate] < costs[key] * 0.9
                and passed / count >= max(DOWN_RATE, wins / total)):
            return other, f"learned: {TIERS[other]} models cost less per verified pass on similar steps"
    return level, None


def adjust(level: int, step_type: str, difficulty: str, mode: str, stats: Stats | None) -> tuple[int, str | None]:
    """(new model size level 0-2, reason or None)."""
    if not stats:
        return level, None
    if level > 0 and mode != "best":
        passed, total = stats.get((step_type, difficulty, TIERS[level - 1]), (0, 0))
        if total >= MIN_SAMPLES and passed / total >= DOWN_RATE:
            return level - 1, (f"learned: {TIERS[level - 1]} models passed {passed} of {total} "
                               f"{difficulty} {step_type} steps")
    passed, total = stats.get((step_type, difficulty, TIERS[level]), (0, 0))
    if level < 2 and total >= MIN_SAMPLES and passed / total < UP_RATE:
        return level + 1, (f"learned: {TIERS[level]} models passed only {passed} of {total} "
                           f"{difficulty} {step_type} steps")
    return level, None


def record(db: Database, *, workspace_id: str | None, task_id: str, step_type: str, difficulty: str,
           agent_id: str, model: str | None, tier: str, mode: str, passed: bool, attempt: int,
           evidence: str | None = None, input_tokens: int | None = None, output_tokens: int | None = None, cost_usd: float | None = None,
           duration_ms: int | None = None) -> None:
    db.log_step(workspace_id=workspace_id, task_id=task_id, step_type=step_type, difficulty=difficulty,
                agent_id=agent_id, model=model, tier=tier, mode=mode, passed=int(passed), attempt=attempt,
                evidence=evidence, input_tokens=input_tokens, output_tokens=output_tokens, cost_usd=cost_usd, duration_ms=duration_ms)


def count_override(db: Database, kind: str) -> None:
    """Triage overrides ("small_to_plan", "big_to_direct"): shown to the user, a hint the rules need tuning."""
    data = db.get_setting("brain_overrides", {}) or {}
    data[kind] = int(data.get(kind, 0)) + 1
    db.set_setting("brain_overrides", data)


def count_tool_use(db: Database, agent_id: str, tool: str) -> None:
    """Memory/graph tool calls per agent: shows whether agents actually use them."""
    data = db.get_setting("memory_tool_use", {}) or {}
    tools = data.setdefault(agent_id, {})
    tools[tool] = int(tools.get(tool, 0)) + 1
    db.set_setting("memory_tool_use", data)


def summary(db: Database) -> BrainLearning:
    stats = load(db)
    unverified = {(r["step_type"], r["difficulty"], r["tier"]): int(r["unverified"] or 0) for r in db.step_stats()}
    rows = [StepStat(step_type=t, difficulty=d, tier=tier, passed=p, total=n, unverified=unverified.get((t, d, tier), 0))
            for (t, d, tier), (p, n) in sorted(stats.items())]
    adjustments = []
    for step_type, difficulty in sorted({(t, d) for t, d, _ in stats}):
        for level in range(3):
            new, why = adjust(level, step_type, difficulty, "balanced", stats)
            if why and new != level:
                adjustments.append(f"{difficulty} {step_type} steps: {TIERS[level]} → {TIERS[new]} model ({why})")
    return BrainLearning(stats=rows, adjustments=adjustments,
                         triage_overrides=db.get_setting("brain_overrides", {}) or {},
                         tool_use=db.get_setting("memory_tool_use", {}) or {},
                         steps_by_agent=db.steps_by_agent())
