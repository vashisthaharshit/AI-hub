"""Checking a Brain step with evidence, not only the agent's word.

After a step's turn, besides "no error / not blocked / the tests pass":

  free checks (no AI, a second or two)
    - build / fix / test steps must change something (an empty diff = not done)
    - changed Python files must compile; changed .js/.mjs/.cjs files must pass `node --check`
    - no test file deleted, and no new skip / only marks (pytest.skip, it.skip, xit, it.only...)
    - the planned files: if none of them changed, that's shown as a warning (plans guess files)
  the step's own check command (done_when made runnable, e.g. "pytest tests/test_auth.py -q")
    run in the step's folder with a time limit; it must exit with 0

How strong the evidence for a passed step is:
  verified  its check command passed, or the tests passed and the step added or changed tests
  tests     the repo's tests passed (nothing broke, but nothing tested the new work itself)
  self      only the agent's word (no tests, no check command)

Learning (brain/learning.py) counts only passes with real evidence, so it
doesn't learn "small models are fine" from steps nobody checked.
"""

from __future__ import annotations

import asyncio
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from aihub import checks, worktree
from aihub.brain.graph import is_test_file

CHECK_TIMEOUT_S = 180
SYNTAX_FILES = 25          # at most this many files are syntax-checked per step
MAX_CHECK_LENGTH = 300

SKIP_MARKS = re.compile(
    r"@pytest\.mark\.(?:skip|xfail)\b|\bpytest\.skip\(|@unittest\.skip|"
    r"\b(?:it|test|describe)\.(?:skip|only)\s*\(|(?<![.\w])x(?:it|describe|test)\s*\(|(?<![.\w])f(?:it|describe)\s*\("
)
# A check command must be a quick, read-only check. These never are.
DANGEROUS = re.compile(
    r"\brm\s+-|\brmdir\b|\bdel\s|\berase\b|\bformat\s+[a-z]:|\bmkfs|\bshutdown\b|\breboot\b|\bsudo\b|"
    r"\bgit\s+(?:push|reset|clean|checkout|commit|rebase|merge)\b|\bcurl\b|\bwget\b|Invoke-WebRequest|"
    r"\bpip\s+install\b|\bnpm\s+(?:install|i|publish)\b|\buv\s+(?:add|pip)\b|>\s*[^&\s]|\|\s*(?:sh|bash|iex)\b|"
    r"Remove-Item|\bkill\b|taskkill",
    re.I,
)
CHANGING_TYPES = ("build", "fix", "test")


@dataclass
class FreeCheck:
    problems: list[str] = field(default_factory=list)   # the step didn't pass
    warnings: list[str] = field(default_factory=list)   # shown, but the step can still pass
    changed: list[str] = field(default_factory=list)
    tests_changed: bool = False


def check_command_problem(command: str | None) -> str | None:
    """Why a planned check command won't be run (None = fine)."""
    if not command:
        return None
    if len(command) > MAX_CHECK_LENGTH or "\n" in command:
        return "it is too long (one short command, please)"
    if DANGEROUS.search(command):
        return "it could change files or reach the network; a check must only look"
    return None


async def _changes(folder: Path, base: str) -> tuple[dict[str, str], str]:
    """({path: status letter}, the lines added to test files)."""
    await worktree._track_new_files(folder)
    out = await worktree._git("diff", base, "--name-status", "--no-renames", "-z", cwd=folder)
    parts = [p for p in out.split("\0") if p]
    status = {path: st[0] for st, path in zip(parts[0::2], parts[1::2])}
    patch = await worktree._git("diff", base, "-U0", "--no-renames", "--no-color", cwd=folder)
    added, current = [], None
    for line in patch.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("+") and current and is_test_file(current):
            added.append(line[1:])
    return status, "\n".join(added)


def _py_syntax(folder: Path, rel: str) -> str | None:
    try:
        text = (folder / rel).read_text(encoding="utf-8", errors="replace")
        compile(text, rel, "exec", dont_inherit=True)
    except SyntaxError as exc:
        return f"{rel} line {exc.lineno}: {exc.msg}"
    except (OSError, ValueError):
        return None
    return None


async def _js_syntax(folder: Path, rel: str) -> str | None:
    node = shutil.which("node")
    if not node:
        return None
    proc = await asyncio.create_subprocess_exec(node, "--check", rel, cwd=str(folder),
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 20)
    except asyncio.TimeoutError:
        proc.kill()
        return None
    if proc.returncode == 0:
        return None
    text = out.decode(errors="replace").strip().splitlines()
    msg = next((ln for ln in text if "SyntaxError" in ln), text[-1] if text else "syntax error")
    return f"{rel}: {msg.strip()[:160]}"


async def free_checks(folder: Path, base: str, step_type: str, planned: list[str]) -> FreeCheck:
    result = FreeCheck()
    try:
        status, added = await _changes(folder, base)
    except worktree.GitError as exc:
        result.problems.append(f"couldn't inspect the step's changes: {exc}")
        return result
    result.changed = sorted(status)
    if step_type in CHANGING_TYPES and not status:
        result.problems.append("no files were changed, so the step can't be done yet")
        return result

    errors = []
    for rel in [p for p, st in status.items() if st != "D"][:SYNTAX_FILES]:
        if rel.endswith(".py"):
            err = await asyncio.to_thread(_py_syntax, folder, rel)
        elif rel.endswith((".js", ".mjs", ".cjs")):
            err = await _js_syntax(folder, rel)
        else:
            err = None
        if err:
            errors.append(err)
    if errors:
        result.problems.append("syntax errors: " + "; ".join(errors[:4]))

    deleted_tests = [p for p, st in status.items() if st == "D" and is_test_file(p)]
    if deleted_tests:
        result.problems.append(f"test files were deleted ({', '.join(deleted_tests[:4])}); keep the tests and make them pass")
    marks = sorted({m.group(0).strip() for m in SKIP_MARKS.finditer(added)})
    if marks:
        result.problems.append(f"new skip/only marks were added to tests ({', '.join(marks[:4])}); "
                               "make the tests pass instead of skipping them")

    result.tests_changed = any(is_test_file(p) and st != "D" for p, st in status.items())
    wanted = [p.strip().strip("/") for p in planned if p.strip()]
    if wanted and status and not any(c == w or c.startswith(w + "/") for c in status for w in wanted):
        result.warnings.append(f"none of the planned files changed (planned: {', '.join(wanted[:4])})")
    return result


async def run_check(command: str, folder: Path) -> tuple[int, str]:
    """Run a step's check command. (exit code, end of the output)."""
    # no .pyc caches: a file rewritten within the same second could be read from a stale cache
    code, output, _ = await checks.run_tests(command, folder, timeout_s=CHECK_TIMEOUT_S,
                                             env={"PYTHONDONTWRITEBYTECODE": "1"})
    return code, output[-1500:]


# Errors that mean "the AI service is busy right now", not "this model can't do the step".
_BUSY = re.compile(
    r"high traffic|overloaded|rate.?limit|too many requests|\b(429|503|529)\b|try again (later|in)"
    r"|temporarily unavailable|service unavailable|capacity|server(s)? (is|are) busy",
    re.IGNORECASE,
)


def provider_busy(error: str) -> bool:
    """True for a temporary error from the agent's AI service (busy, rate limited, overloaded).
    The Brain retries those with the same model after a pause instead of stepping up, and
    doesn't count them in learning: they say nothing about whether the model can do the step."""
    return bool(_BUSY.search(error or ""))


def environment_blocked(error: str) -> bool:
    """A local tool runtime failure that changing models cannot fix."""
    return "app runtime provisioning service is unavailable" in error.lower()


def evidence(*, check_passed: bool | None, tests_passed: bool | None, tests_changed: bool) -> str:
    if check_passed:
        return "verified"
    if tests_passed and tests_changed:
        return "verified"
    if tests_passed:
        return "tests"
    return "self"
