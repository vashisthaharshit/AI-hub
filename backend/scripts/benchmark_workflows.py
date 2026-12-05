"""Run fixed coding tasks with a standalone CLI and AI-Hub's application handlers."""

import argparse
import asyncio
import json
import os
import random
import shlex
import shutil
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path


FILES = {
    "labels.py": 'TITLE = "Welcom"\n',
    "cart.py": "def subtotal(lines):\n    return sum(price for price, quantity in lines)\n",
    "service.py": "def summary(name):\n    return {'name': name}\n",
    "render.py": "def render(data):\n    return data['name']\n",
    "test_smoke.py": (
        "import unittest\nfrom cart import subtotal\nfrom render import render\n"
        "from service import summary\n\nclass Smoke(unittest.TestCase):\n"
        "    def test_existing_behavior(self):\n"
        "        self.assertEqual(subtotal([(5, 1)]), 5)\n"
        "        self.assertEqual(render(summary('Ana')), 'Ana')\n"
    ),
}

# Each independent assertion scores one point. A success also requires the
# existing smoke suite, a successful workflow, and zero unrelated changed paths.
TASKS = {
    "edit": (
        "Fix the typo in labels.py. Set TITLE to exactly Welcome. Keep the change focused.",
        {"labels.py"},
        ["from labels import TITLE; assert TITLE == 'Welcome'"],
    ),
    "diagnosis": (
        "Fix the cart subtotal bug. Buying three items priced at 5 currently reports 5. "
        "Honor quantities, including zero, and add a regression test.",
        {"cart.py", "test_smoke.py", "test_cart.py"},
        ["from cart import subtotal; assert subtotal([(5, 3), (2, 0), (4, 2)]) == 23",
         "from pathlib import Path; import re; assert any(re.search(r'def test_(?!existing_behavior)', "
         "p.read_text()) for p in Path('.').glob('test_*.py'))"],
    ),
    "multi": (
        "Implement an integration between service.py and render.py for optional status labels. "
        "summary(name, status=None) should omit status when None and include it otherwise. "
        "render should show 'Ana [active]' for a provided status and 'Ana' without one. "
        "Keep existing callers working and add a regression test.",
        {"service.py", "render.py", "test_smoke.py", "test_status.py", "test_render.py", "test_service.py"},
        ["from service import summary; assert summary('Ana', 'active') == {'name':'Ana','status':'active'}",
         "from render import render; assert render({'name':'Ana','status':'active'}) == 'Ana [active]'",
         "from service import summary; from render import render; "
         "assert summary('Ana') == {'name':'Ana'} and render(summary('Ana')) == 'Ana'",
         "from pathlib import Path; import re; assert any(re.search(r'def test_(?!existing_behavior)', "
         "p.read_text()) for p in Path('.').glob('test_*.py'))"],
    ),
}


TRACE_ITEMS = 12

# AI-Hub's own setting names for the Free models feature (aihub/free_models.py).
FREE_KEYS = ("free_models", "free_catalog")


def read_free_settings(db_path):
    """The user's Free models settings, copied out of their real AI-Hub database.

    The database is copied first, so the running app is never touched. Keys are not in it:
    they stay in the OS keychain, which the benchmark reads the same way the app does.
    """
    db_path = Path(db_path)
    if not db_path.exists():
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        for suffix in ("", "-wal", "-shm"):
            source = Path(str(db_path) + suffix)
            if source.exists():
                shutil.copy2(source, Path(tmp) / (db_path.name + suffix))
        conn = sqlite3.connect(str(Path(tmp) / db_path.name))
        try:
            rows = conn.execute("SELECT key, value_json FROM settings WHERE key IN (?, ?)", FREE_KEYS).fetchall()
        except sqlite3.Error:
            rows = []
        finally:
            conn.close()
    return {key: json.loads(value) for key, value in rows}


def free_models_ready(seed):
    """Would Brain's planner really try free models with these settings and the saved keys?"""
    from aihub.free_models import FreeModels
    from aihub.secrets_store import default_store

    class Stored:  # FreeModels only needs get_setting to read its settings
        def get_setting(self, key, default=None):
            return seed.get(key, default)

    free = FreeModels(Stored(), default_store())
    return free.usable("planning"), free.settings()


# The script's own checks never write __pycache__ (agents' sandboxes can leave folders we can't delete).
QUIET_ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}


def command(folder, *args, check=True):
    return subprocess.run(args, cwd=folder, check=check, capture_output=True, text=True, timeout=30, env=QUIET_ENV)


def smoke_check(folder, test_command):
    try:
        return subprocess.run(test_command, shell=True, cwd=folder, capture_output=True, timeout=120,
                              env=QUIET_ENV).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def criterion_passed(folder, criterion):
    try:
        return command(folder, *criterion, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def fixture(folder, source=None, commit=None):
    if source:
        command(folder.parent, "git", "clone", "--quiet", "--no-hardlinks", "--no-checkout", str(source), str(folder))
        command(folder, "git", "checkout", "--quiet", "--detach", commit)
        command(folder, "git", "remote", "remove", "origin")
        return
    folder.mkdir()
    for name, body in FILES.items():
        (folder / name).write_text(body, encoding="utf-8")
    (folder / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    command(folder, "git", "init", "-q")
    command(folder, "git", "add", ".")
    command(folder, "git", "-c", "user.name=Benchmark", "-c", "user.email=bench@example.invalid",
            "commit", "-qm", "Fixed benchmark state")


@asynccontextmanager
async def application(main, config):
    """Use the real lifespan and let agent MCP tools reach the local API."""
    import uvicorn

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        config.PORT = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(main.app, log_level="error",
                                               host="127.0.0.1", port=config.PORT))
        job = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            while not server.started:
                if job.done():
                    await job
                    raise RuntimeError("Benchmark API did not start")
                await asyncio.sleep(0.02)
            yield
        finally:
            server.should_exit = True
            await job


async def trial(args, root, name, mode):
    from aihub import config, main
    from aihub.agents.base import RunOptions
    from aihub.agents.registry import AgentRegistry, default_registry
    from aihub.models import BrainCreate, BrainTaskEdit, RunCreate, SummarySettings

    request, scope, criteria = args.cases[name]
    repo = root / "repo"
    fixture(repo, args.repo, args.commit)
    base = command(repo, "git", "rev-parse", "HEAD").stdout.strip()
    config.DATA_DIR = root / "data"
    config.DB_PATH = config.DATA_DIR / "test.db"
    config.WORKTREES_DIR = config.DATA_DIR / "worktrees"
    adapter = default_registry().get(args.agent)
    actual_run = adapter.run
    calls = []

    async def observe(prompt, folder, options):
        call = {"model": options.model, "effort": options.effort, "prompt_bytes": len(prompt.encode()),
                "resumed": bool(options.resume_session_id), "result": None, "events": {}, "trace": []}
        calls.append(call)
        async for event in actual_run(prompt, folder, options):
            counts = call["events"]
            counts[event.kind] = counts.get(event.kind, 0) + 1
            if event.kind == "result":
                call["result"] = {key: value for key, value in event.data.items() if key != "summary"}
            if event.kind == "error":
                call["error"] = str(event.data.get("message", ""))[:300]
            if event.kind == "tool_result" and event.data.get("is_error"):
                call["tool_error"] = str(event.data.get("output", ""))[-400:]
            # A short trace, so a trial that "succeeded" without changing anything can be explained.
            if event.kind == "tool_call" and len(call["trace"]) < TRACE_ITEMS:
                call["trace"].append(f"call {event.data.get('name')}: {str(event.data.get('input', ''))[:160]}")
            elif event.kind == "tool_result" and len(call["trace"]) < TRACE_ITEMS:
                call["trace"].append(f"result: {str(event.data.get('output', ''))[-200:]}")
            elif event.kind == "text":
                call["last_text"] = str(event.data.get("text", ""))[-400:]
            yield event

    adapter.run = observe
    registry = AgentRegistry([adapter])
    main.default_registry = lambda: registry
    test = args.test_command
    folder = repo
    state = "failed"
    error = None
    planned = False
    retries = 0
    verification = None
    free_log = []
    start = time.monotonic()
    try:
        async with asyncio.timeout(args.timeout):
            if mode == "standalone":
                async for event in adapter.run(request, repo, RunOptions(model=args.model, effort=args.effort)):
                    if event.kind == "result" and event.data.get("success"):
                        state = "succeeded"
                verification = await asyncio.to_thread(smoke_check, repo, test)
            else:
                async with application(main, config):
                    task = None
                    if mode == "brain":
                        main.app.state.summarizer.save_settings(SummarySettings(
                            provider="agent", agent_id=args.agent, model=args.model, effort=args.effort))
                        if args.free_seed is not None:
                            # The trial's database is new, so load the user's Free models settings into it
                            # and count what the free models answer (they cost nothing and make no agent call).
                            free = main.app.state.summarizer.free
                            for key, value in args.free_seed.items():
                                free.db.set_setting(key, value)
                            real_ask = free.ask

                            async def counted(job, *call_args, **call_kwargs):
                                try:
                                    answer, who = await real_ask(job, *call_args, **call_kwargs)
                                except Exception as exc:
                                    free_log.append({"job": job, "ok": False, "why": str(exc)[:200]})
                                    raise
                                free_log.append({"job": job, "ok": True, "who": who})
                                return answer, who

                            free.ask = counted
                        task = await main.create_brain_task(BrainCreate(
                            repo_path=str(repo), request=request, test_command=test))
                    if task and task.state == "planned":
                        planned = True
                        if args.model or args.effort:
                            for step in task.plan.steps:
                                if step.assignment:
                                    step.assignment = step.assignment.model_copy(update={
                                        "manual": True, "model": args.model or step.assignment.model,
                                        "effort": args.effort or step.assignment.effort,
                                    })
                            task = await main.edit_brain_task(task.id, BrainTaskEdit(steps=task.plan.steps))
                        await main.run_brain_task(task.id)
                        while True:
                            task = await main.get_brain_task(task.id)
                            if task.execution.worktree_path:
                                folder = Path(task.execution.worktree_path)
                            retries = sum(max(0, step.attempts - 1) for step in task.execution.steps.values())
                            if task.execution.state != "running":
                                break
                            await asyncio.sleep(0.1)
                        state = task.execution.state
                        verification = task.execution.final_tests
                        if state == "waiting":
                            error = task.execution.message
                    elif task is None or task.state == "direct":
                        pick = task.direct if task else None
                        run = await main.create_run(RunCreate(
                            repo_path=str(repo), prompt=request, agent_id=args.agent, test_command=test,
                            brain_task_id=task.id if task else None,
                            model=args.model or (pick.model if pick else None),
                            effort=args.effort or (pick.effort if pick else None)))
                        folder = Path(run.worktree_path)
                        run = await main.runs().wait(run.id)
                        state = run.state
                        verification = run.metrics.tests_passed if run.metrics else None
                    else:
                        state, error = task.state, "The planner requested clarification."
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"

    elapsed = time.monotonic() - start
    diff = command(folder, "git", "diff", "--name-only", "-z", base, check=False)
    untracked = command(folder, "git", "ls-files", "--others", "--exclude-standard", "-z", check=False)
    changed = set(diff.stdout.split("\0") + untracked.stdout.split("\0")) - {""}
    passed = [criterion_passed(folder, criterion) for criterion in criteria]
    smoke = smoke_check(folder, test)
    unrelated = sorted(path for path in changed if not any(
        path == allowed or (allowed.endswith("/") and path.startswith(allowed)) for allowed in scope))
    totals = {}
    reported = {}
    for key in ("input_tokens", "output_tokens", "cost_usd"):
        values = [(call["result"] or {}).get(key) for call in calls]
        totals[key] = sum(values) if values and all(v is not None for v in values) else None
        known = [value for value in values if value is not None]
        reported[key] = sum(known) if known else None
    retries = max(retries, sum(call["resumed"] for call in calls))
    return {
        "task": name, "mode": mode, "agent": args.agent, "state": state, "criteria": passed,
        "smoke": smoke, "internal_verification": verification, "unrelated": unrelated, "planned": planned,
        "success": all(passed) and smoke and not unrelated and state in ("done", "succeeded"),
        "seconds": round(elapsed, 3), "calls": calls, "retries": retries, "totals": totals,
        "reported_subtotals": reported, "error": error,
        # The work was right but the time limit hit first: raise --timeout rather than blame the agent.
        "timed_out_after_work": bool(error and error.startswith("TimeoutError") and passed and all(passed)),
        "no_changes": not changed,
        "free_models": ({"enabled": True, "ok": sum(1 for e in free_log if e["ok"]),
                         "failed": sum(1 for e in free_log if not e["ok"]), "calls": free_log}
                        if mode == "brain" and args.free_seed is not None else None),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--agent", choices=("claude-code", "codex", "antigravity"), required=True)
    parser.add_argument("--model")
    parser.add_argument("--effort")
    parser.add_argument("--task", action="append")
    parser.add_argument("--mode", choices=("standalone", "manual", "brain"), action="append")
    parser.add_argument("--timeout", type=int, default=300, help="Seconds per trial (agents can be slow to start)")
    parser.add_argument("--scratch", type=Path, default=Path(tempfile.gettempdir()) / "aihub-benchmark",
                        help="Folder for trial repos; keep it outside any git repo")
    parser.add_argument("--repeat", type=int, default=1, help="Trials per task and workflow")
    parser.add_argument("--seed", type=int, default=683, help="Run order seed when repeating")
    parser.add_argument("--free-models", action="store_true",
                        help="Let Brain's small jobs (planning, triage) use the free models set up in AI-Hub, "
                             "as the real app does. Default: they use the agent under test and are paid for.")
    parser.add_argument("--repo", type=Path, help="Local source repository for a custom case manifest")
    parser.add_argument("--manifest", type=Path, help="JSON with test_command and tasks keyed by case name")
    args = parser.parse_args()
    sys.path.insert(0, str(args.backend.resolve()))
    args.free_seed = None
    if args.free_models:
        from aihub import config as real_config   # read before any trial changes the data folder

        seed = read_free_settings(real_config.DB_PATH)
        ready, free_settings = free_models_ready(seed)
        if not ready:
            parser.error("--free-models: free models are not ready in AI-Hub. Turn them on and save a key in "
                         "Settings > Free models (and keep 'Planning' ticked), or run without --free-models.")
        args.free_seed = seed
        print("Free models on for Brain's small jobs: "
              + ", ".join(f"{c.provider}/{c.model}" for c in free_settings.ladder), file=sys.stderr)
    args.scratch.mkdir(parents=True, exist_ok=True)
    inside = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=args.scratch,
                            capture_output=True, text=True)
    if inside.returncode == 0:
        print(f"Warning: --scratch is inside the git repo {inside.stdout.strip()}. Some agents (Codex's sandbox) "
              "may not write there; use a folder outside any repo.", file=sys.stderr)
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    if bool(args.repo) != bool(args.manifest):
        parser.error("--repo and --manifest must be supplied together")
    args.commit = None
    if args.repo:
        args.repo = args.repo.resolve()
        args.commit = command(args.repo, "git", "rev-parse", "HEAD").stdout.strip()
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        args.test_command = manifest["test_command"]
        args.cases = {name: (case["prompt"], set(case["allowed_paths"]), case["checks"])
                      for name, case in manifest["tasks"].items()}
        if not args.test_command.strip() or any(
                not checks or any(not isinstance(check, list) or not check
                                  for check in checks) for _, _, checks in args.cases.values()):
            parser.error("The manifest needs a test command and one or more argv checks for every case")
    else:
        python = subprocess.list2cmdline([sys.executable]) if sys.platform == "win32" else shlex.quote(sys.executable)
        args.test_command = f"{python} -m unittest discover -q"
        args.cases = {name: (prompt, scope, [[sys.executable, "-B", "-c", check] for check in criteria])
                      for name, (prompt, scope, criteria) in TASKS.items()}
    if not args.cases or any(task not in args.cases for task in (args.task or [])):
        parser.error("Select tasks present in the case list")
    rows = []
    cases = [(task, mode) for task in args.task or args.cases
             for mode in args.mode or ("standalone", "manual", "brain")]
    ordering = random.Random(args.seed)
    for repeat in range(1, args.repeat + 1):
        if args.repeat > 1:
            ordering.shuffle(cases)
        for task, mode in cases:
            # ignore_cleanup_errors: a folder an agent's sandbox locked must not stop the whole benchmark
            with tempfile.TemporaryDirectory(dir=args.scratch.resolve(), ignore_cleanup_errors=True) as tmp:
                row = asyncio.run(trial(args, Path(tmp), task, mode))
                row["repeat"] = repeat
                rows.append(row)
                print(json.dumps(row), flush=True)
    for mode in dict.fromkeys(mode for _, mode in cases):
        trials = [row for row in rows if row["mode"] == mode]
        successes = sum(row["success"] for row in trials)
        costs = [row["totals"]["cost_usd"] for row in trials]
        total = sum(costs) if all(cost is not None for cost in costs) else None
        print(json.dumps({
            "summary": mode, "trials": len(trials), "successes": successes,
            "median_seconds": statistics.median(row["seconds"] for row in trials),
            "invocations": sum(len(row["calls"]) for row in trials),
            "retries": sum(row["retries"] for row in trials),
            "total_reported_usd": total,
            "usd_per_success": total / successes if total is not None and successes else None,
        }), flush=True)


if __name__ == "__main__":
    main()
