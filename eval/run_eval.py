"""Run the shopkit tasks automatically: Brain vs Manual vs the agent's own CLI (standalone).

Run it with AI-Hub's Python (the backend venv), from the AI-Hub folder:

    backend\\.venv\\Scripts\\python eval\\run_eval.py --agent claude-code --repeat 3
    backend\\.venv\\Scripts\\python eval\\run_eval.py --agent codex --mode standalone --mode brain
    backend\\.venv\\Scripts\\python eval\\run_eval.py --agent claude-code --task wishlist --task coupons

It uses backend/scripts/benchmark_workflows.py for the actual runs and writes one result line per
trial to eval/results/<agent>-<time>.jsonl. Then make the report:  python eval/report.py
"""

import argparse
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evalkit  # noqa: E402

LABELS = {"claude-code": "Claude Code", "codex": "Codex", "antigravity": "Antigravity"}


def prepare(home):
    """A fresh source repo + a manifest the benchmark script understands. Returns (repo, manifest)."""
    home.mkdir(parents=True, exist_ok=True)
    repo = home / "source"
    evalkit.remove_tree(repo)
    evalkit.make_project(repo)
    tasks = evalkit.load_tasks()["tasks"]
    manifest = {
        "test_command": evalkit.visible_test_command(),
        "tasks": {name: {"prompt": t["prompt"], "allowed_paths": t["allowed_paths"],
                         "checks": [evalkit.check_argv(name, c) for c in evalkit.check_names(name)]}
                  for name, t in tasks.items()},
    }
    path = home / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return repo, path


def enrich(row, run_id, tasks):
    task = tasks.get(row.get("task"), {})
    checks = evalkit.check_names(row["task"]) if row.get("task") in tasks else []
    passed = row.get("criteria") or []
    free = row.get("free_models") or {}
    kind = "brainfree" if row["mode"] == "brain" and free.get("enabled") else row["mode"]
    row.update({
        "source": "auto", "run_id": run_id, "recorded_at": datetime.now().isoformat(timespec="seconds"),
        "system": f"{kind}:{row['agent']}",
        "difficulty": task.get("difficulty"), "kind": task.get("kind"), "areas": task.get("areas"),
        "check_names": checks, "score": (sum(passed) / len(passed)) if passed else 0.0,
        "minutes": round(row.get("seconds", 0) / 60, 2),
        # Brain/Manual ended up waiting on you (a question, a blocked step) instead of finishing alone.
        "needed_you": row.get("state") in ("waiting", "asking", "stopped") or
                      "clarification" in str(row.get("error") or ""),
    })
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agent", choices=sorted(LABELS), action="append", required=True)
    parser.add_argument("--mode", choices=("standalone", "manual", "brain"), action="append",
                        help="default: all three")
    parser.add_argument("--task", action="append", help="default: all tasks in eval/tasks.json")
    parser.add_argument("--repeat", type=int, default=1, help="trials per task and mode (3 recommended)")
    parser.add_argument("--timeout", type=int, default=900, help="seconds per trial (hard tasks take a while)")
    parser.add_argument("--no-free-models", action="store_true",
                        help="Brain pays its own agent for planning and triage (the baseline). By default Brain "
                             "uses the free models you set up in AI-Hub, Settings > Free models.")
    parser.add_argument("--model")
    parser.add_argument("--effort")
    parser.add_argument("--home", type=Path, default=evalkit.DEFAULT_HOME,
                        help="working folder outside any git repo (default ~/aihub-eval)")
    parser.add_argument("--backend", type=Path, default=evalkit.EVAL_DIR.parent / "backend")
    args = parser.parse_args()

    script = args.backend / "scripts" / "benchmark_workflows.py"
    if not script.exists():
        parser.error(f"benchmark script not found: {script}")
    try:
        import fastapi  # noqa: F401
    except ImportError:
        parser.error("run this with AI-Hub's Python, e.g. backend\\.venv\\Scripts\\python eval\\run_eval.py ...")
    if shutil.which("node") is None:
        parser.error("node is needed for the frontend checks")

    tasks = evalkit.load_tasks()["tasks"]
    unknown = [t for t in args.task or [] if t not in tasks]
    if unknown:
        parser.error(f"unknown task(s) {unknown}; choose from {list(tasks)}")
    repo, manifest = prepare(args.home.resolve())
    evalkit.RESULTS.mkdir(exist_ok=True)

    for agent in args.agent:
        run_id = f"{agent}-{datetime.now():%Y%m%d-%H%M%S}"
        out_path = evalkit.RESULTS / f"{run_id}.jsonl"
        cmd = [sys.executable, str(script), "--backend", str(args.backend.resolve()), "--agent", agent,
               "--repo", str(repo), "--manifest", str(manifest), "--scratch", str(args.home.resolve() / "scratch"),
               "--repeat", str(args.repeat), "--timeout", str(args.timeout)]
        for mode in args.mode or ():
            cmd += ["--mode", mode]
        for task in args.task or ():
            cmd += ["--task", task]
        if args.model:
            cmd += ["--model", args.model]
        if args.effort:
            cmd += ["--effort", args.effort]
        if not args.no_free_models:
            cmd.append("--free-models")
        trials = len(args.task or tasks) * len(args.mode or (1, 2, 3)) * args.repeat
        print(f"\n== {LABELS[agent]}: {trials} trials -> {out_path}")
        print("   Brain's small jobs: " + ("your own agent (--no-free-models, the baseline)" if args.no_free_models
                                         else "free models first (as in the real app)"))
        started = time.monotonic()
        done = 0
        in_a_row = 0
        out_of_usage = None
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                              env=evalkit.QUIET_ENV) as proc, out_path.open("a", encoding="utf-8") as out:
            for line in proc.stdout:
                line = line.strip()
                if not line.startswith("{"):
                    if line:
                        print("   ", line)
                    continue
                row = json.loads(line)
                if "summary" in row:
                    continue          # report.py makes better summaries
                row = enrich(row, run_id, tasks)
                out.write(json.dumps(row) + "\n")
                out.flush()
                done += 1
                limit_note = evalkit.usage_limit_note(row)
                in_a_row = in_a_row + 1 if limit_note else 0
                cost = (row.get("totals") or {}).get("cost_usd")
                free = row.get("free_models")
                print(f"  [{done}/{trials}] {row['task']:14} {row['mode']:10} "
                      f"{'PASS' if row['success'] else 'fail'}  score {row['score']:.0%}  "
                      f"{row['minutes']:.1f} min" + (f"  ${cost:.4f}" if cost is not None else "")
                      + (f"  free {free['ok']} ok/{free['failed']} failed" if free else "")
                      + (f"  ({row['error'][:80]})" if row.get("error") else "")
                      + ("  <- agent out of usage, not counted" if limit_note else ""))
                if in_a_row >= 2:
                    # Every further trial would fail the same way and cost nothing but time.
                    out_of_usage = limit_note
                    proc.terminate()
                    break
        print(f"   finished in {(time.monotonic() - started) / 60:.1f} min (exit {proc.returncode})")
        if out_of_usage:
            print(f"\n   STOPPED EARLY: {LABELS[agent]} ran out of usage ({out_of_usage}).\n"
                  f"   {done} of {trials} trials ran; the last {in_a_row} hit the limit and are left out of the report.\n"
                  "   Wait for the reset, then run the same command again for the missing trials.")
        elif proc.returncode:
            print("   The benchmark stopped with an error (see the message above).")
    print("\nNext: python eval/report.py")


if __name__ == "__main__":
    main()
