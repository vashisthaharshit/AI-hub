"""Shared helpers for the AI-Hub evaluation suite (stdlib only)."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
FIXTURE = EVAL_DIR / "fixture"
HIDDEN = EVAL_DIR / "hidden"
SOLUTIONS = EVAL_DIR / "solutions"
RESULTS = EVAL_DIR / "results"
DEFAULT_HOME = Path.home() / "aihub-eval"          # outside any git repo, so agents' sandboxes can write there
QUIET_ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
JUNK = shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules", "shop.json")


def load_tasks():
    return json.loads((EVAL_DIR / "tasks.json").read_text(encoding="utf-8"))


def python_cmd():
    return subprocess.list2cmdline([sys.executable]) if sys.platform == "win32" else f'"{sys.executable}"'


def visible_test_command():
    """The project's own tests (what an agent is told to keep green)."""
    return f"{python_cmd()} -B -m unittest discover -s tests -q && cd web && node --test"


def check_names(task):
    out = subprocess.run([sys.executable, "-B", str(HIDDEN / "run_check.py"), "--list", task],
                         capture_output=True, text=True, check=True, env=QUIET_ENV)
    return out.stdout.split()


def check_argv(task, name):
    return [sys.executable, "-B", str(HIDDEN / "run_check.py"), task, name]


def run_check(folder, task, name, timeout=60):
    try:
        done = subprocess.run(check_argv(task, name), cwd=folder, capture_output=True, text=True,
                              timeout=timeout, env=QUIET_ENV)
    except subprocess.TimeoutExpired:
        return False, "timed out"
    return done.returncode == 0, (done.stdout + done.stderr).strip()[-800:]


def run_visible_tests(folder, timeout=180):
    try:
        done = subprocess.run(visible_test_command(), shell=True, cwd=folder, capture_output=True, text=True,
                              timeout=timeout, env=QUIET_ENV)
    except subprocess.TimeoutExpired:
        return False, "timed out"
    return done.returncode == 0, (done.stdout + done.stderr).strip()[-800:]


def git(folder, *args, check=True):
    return subprocess.run(["git", *args], cwd=folder, capture_output=True, text=True, check=check, timeout=60)


def remove_tree(path):
    """shutil.rmtree that also clears read-only files (git objects on Windows)."""
    import stat

    def unlock(func, target, _info):
        os.chmod(target, stat.S_IWRITE)
        func(target)

    if Path(path).exists():
        shutil.rmtree(path, onerror=unlock)


def make_project(dest, solution=None):
    """Copy the fixture to dest as a fresh git repo with one commit. Optionally lay a solution over it."""
    dest = Path(dest)
    shutil.copytree(FIXTURE, dest, ignore=JUNK)
    git(dest, "init", "-q")
    git(dest, "config", "core.autocrlf", "false")
    git(dest, "add", "-A")
    git(dest, "-c", "user.name=AI-Hub eval", "-c", "user.email=eval@example.invalid",
        "commit", "-qm", "shopkit starting point")
    if solution:
        shutil.copytree(SOLUTIONS / solution, dest, dirs_exist_ok=True, ignore=JUNK)
    return dest


def changed_paths(folder, base="HEAD"):
    diff = git(folder, "diff", "--name-only", "-z", base, check=False).stdout.split("\0")
    new = git(folder, "ls-files", "--others", "--exclude-standard", "-z", check=False).stdout.split("\0")
    return sorted(set(diff + new) - {""})


def unrelated_paths(changed, allowed):
    return [p for p in changed if not any(p == a or (a.endswith("/") and p.startswith(a)) for a in allowed)]


LIMIT_TEXT = re.compile(r"hit your .{0,24}limit|usage limit|limit reached|rate.?limit|resets \d", re.I)


def usage_limit_note(row):
    """The agent's own message when it could not run because a usage limit was reached, else None.

    Only calls that actually failed count, so an agent that merely mentions "rate limit" in a good answer
    (for a task about rate limiting, say) is never mistaken for an agent that ran out of usage.
    """
    for call in row.get("calls") or []:
        if (call.get("result") or {}).get("success"):
            continue
        text = f"{call.get('last_text') or ''}\n{call.get('error') or ''}"
        if LIMIT_TEXT.search(text):
            found = re.search(r"(?:You(?:'|\u2019)ve|You have)[^\n]{0,90}|[^\n]{0,60}limit[^\n]{0,60}", text)
            return (found.group(0) if found else "usage limit reached").strip()
    return None


def read_rows(path):
    """Read a JSONL file written by any tool (UTF-8, or UTF-16 from a PowerShell '>' redirect)."""
    raw = Path(path).read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return rows
