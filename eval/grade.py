"""Score a task you did by hand in another tool (Claude, ChatGPT, a CLI used directly, ...)
with the same hidden checks the automatic runs use.

1) Prepare a copy of the project for one task (starts the clock):
       python eval/grade.py prepare --task wishlist --tool chatgpt
   It prints the folder, the prompt to paste, and a zip to upload to a chat app.

2) Do the task in the tool. Put its changes into that folder exactly as the tool gave them.

3) Grade it (stops the clock and records the result):
       python eval/grade.py grade --folder "C:\\Users\\you\\aihub-eval\\manual\\chatgpt-wishlist-1" --messages 3 --fixes 1
   --messages  how many prompts you sent in total (the first one counts)
   --fixes     how many times you had to help: paste back an error, point out a bug, fix code yourself
   --cost-usd / --tokens   if the tool shows them (leave out for a flat subscription)
   --minutes   your own time, if you paused in between (default: time since "prepare")

Results go to eval/results/manual.jsonl and show up in python eval/report.py.
"""

import argparse
import json
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evalkit  # noqa: E402

META = ".aihub-eval.json"          # kept beside the project folder, not inside it


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "tool"


def prepare(args, tasks):
    task = tasks[args.task]
    root = args.home.resolve() / "manual"
    root.mkdir(parents=True, exist_ok=True)
    n = 1
    while (root / f"{slug(args.tool)}-{args.task}-{n}").exists():
        n += 1
    folder = evalkit.make_project(root / f"{slug(args.tool)}-{args.task}-{n}")
    prompt = (task["prompt"] + "\n\nThe project's own tests must keep passing: "
              "python -m unittest discover -s tests  and (inside web/)  node --test")
    (folder.parent / f"{folder.name}.prompt.txt").write_text(prompt, encoding="utf-8")
    archive = shutil.make_archive(str(folder), "zip", root_dir=folder.parent, base_dir=folder.name,
                                  logger=None) if not args.no_zip else None
    if archive:
        _strip_git_from_zip(Path(archive), folder.name)
    meta = {"task": args.task, "tool": args.tool, "started": time.time(), "base": evalkit.git(folder, "rev-parse", "HEAD").stdout.strip()}
    (folder.parent / f"{folder.name}{META}").write_text(json.dumps(meta), encoding="utf-8")
    print(f"""
Task      : {args.task}  ({task['difficulty']}, {task['kind']})
Tool      : {args.tool}
Folder    : {folder}
Prompt    : {folder.parent / (folder.name + '.prompt.txt')}
Upload zip: {archive or '(skipped)'}

How to keep it fair:
  - Paste the prompt as your first message (for a chat app, attach the zip).
  - Apply the tool's changes to the folder as given. Every time you have to help (paste an error,
    point out a bug, edit code yourself) counts as one fix.
  - Don't look at eval/hidden or eval/solutions.

When done:  python eval/grade.py grade --folder "{folder}" --messages N --fixes N
""")


def _strip_git_from_zip(archive, top):
    """Chat apps don't need the .git folder: rebuild the zip without it."""
    import zipfile
    tmp = archive.with_suffix(".tmp")
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            if not item.filename.startswith(f"{top}/.git/") and item.filename != f"{top}/.git/":
                dst.writestr(item, src.read(item.filename))
    tmp.replace(archive)


def grade(args, tasks):
    folder = args.folder.resolve()
    meta_path = folder.parent / f"{folder.name}{META}"
    if not meta_path.exists():
        sys.exit(f"{meta_path} not found: grade a folder made by 'grade.py prepare'")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    name = meta["task"]
    task = tasks[name]
    checks = evalkit.check_names(name)
    results = [(c, *evalkit.run_check(folder, name, c)) for c in checks]
    own_tests, own_out = evalkit.run_visible_tests(folder)
    changed = evalkit.changed_paths(folder, meta["base"])
    stray = [p for p in evalkit.unrelated_paths(changed, task["allowed_paths"]) if not p.endswith(".zip")]
    passed = [ok for _, ok, _ in results]
    minutes = args.minutes if args.minutes is not None else round((time.time() - meta["started"]) / 60, 2)
    row = {
        "source": "manual", "system": f"tool:{meta['tool']}", "mode": "tool", "agent": meta["tool"],
        "task": name, "difficulty": task["difficulty"], "kind": task["kind"], "areas": task["areas"],
        "check_names": checks, "criteria": passed, "score": sum(passed) / len(passed),
        "smoke": own_tests, "unrelated": stray, "no_changes": not changed,
        "success": all(passed) and own_tests and not stray,
        "minutes": minutes, "seconds": minutes * 60, "messages": args.messages, "fixes": args.fixes,
        "needed_you": args.fixes > 0,
        "totals": {"cost_usd": args.cost_usd, "input_tokens": args.tokens, "output_tokens": None},
        "calls": [{}] * max(args.messages, 1), "retries": max(args.messages - 1, 0),
        "folder": str(folder), "recorded_at": datetime.now().isoformat(timespec="seconds"),
        "run_id": f"manual-{slug(meta['tool'])}",
    }
    evalkit.RESULTS.mkdir(exist_ok=True)
    with (evalkit.RESULTS / "manual.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps(row) + "\n")

    print(f"\n{name} with {meta['tool']}: {'PASS' if row['success'] else 'not passed'}  "
          f"score {sum(passed)}/{len(passed)}  ({minutes:.1f} min, {args.messages} messages, {args.fixes} fixes)")
    for check, ok, out in results:
        print(f"  {'pass' if ok else 'FAIL'}  {check}")
    print(f"  {'pass' if own_tests else 'FAIL'}  project's own tests still pass")
    if not own_tests:
        print("       " + own_out[-400:].replace("\n", "\n       "))
    if stray:
        print(f"  FAIL  changed files outside the task: {stray}")
    print("\nSaved to eval/results/manual.jsonl")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="make a fresh project copy for one task")
    p.add_argument("--task", required=True)
    p.add_argument("--tool", required=True, help='e.g. "claude.ai", "chatgpt", "claude-code by hand"')
    p.add_argument("--home", type=Path, default=evalkit.DEFAULT_HOME)
    p.add_argument("--no-zip", action="store_true")
    g = sub.add_parser("grade", help="score a prepared folder")
    g.add_argument("--folder", type=Path, required=True)
    g.add_argument("--messages", type=int, default=1)
    g.add_argument("--fixes", type=int, default=0)
    g.add_argument("--minutes", type=float)
    g.add_argument("--cost-usd", type=float)
    g.add_argument("--tokens", type=int)
    sub.add_parser("tasks", help="list the tasks")
    args = parser.parse_args()
    tasks = evalkit.load_tasks()["tasks"]
    if args.command == "tasks":
        for name, t in tasks.items():
            print(f"{name:14} {t['difficulty']:7} {t['kind']:26} {t['title']}")
        return
    if args.command == "prepare" and args.task not in tasks:
        parser.error(f"unknown task; choose from {list(tasks)}")
    (prepare if args.command == "prepare" else grade)(args, tasks)


if __name__ == "__main__":
    main()
