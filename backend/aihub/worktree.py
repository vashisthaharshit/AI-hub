"""Git worktrees: a safe, separate copy of the repo for every run.

A worktree is a second working folder attached to the same git repo, on its
own branch. The agent edits files there, so the user's main folder and
`main` branch are never touched. Each run's changes stay on a branch called
aihub/run-<id>, which makes them easy to compare, keep or throw away.

Folders that don't use Git yet: AI-Hub can set it up for the user
(setup_managed). That makes a "managed" repo: a hidden .git folder with local
save points only (nothing is ever pushed or uploaded). In a managed repo
AI-Hub also takes care of what a Git user would do by hand: it saves the
user's own edits before each run (so agents start from the newest files),
and "Keep" puts the run's changes straight into the user's folder.

All diffs compare against the run's BASE COMMIT (where it started), not
HEAD. That way the diff stays correct even if the agent makes its own
commits, and after "keep" we can still diff base..branch.
"""

import asyncio
import shutil
from pathlib import Path

from aihub import config
from aihub.models import ChangedFile


class GitError(RuntimeError):
    pass


# Files tools make on their own (Python bytecode, test/lint caches, installed
# packages, OS clutter). An agent running tests creates them; they must never
# end up in a run's diff or commits, even when the repo's .gitignore forgets
# them. Git "exclude" pathspecs: nothing in the repo's settings is changed.
JUNK_DIRS = ("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", "node_modules", ".venv")
JUNK_FILES = ("*.pyc", "*.pyo", ".DS_Store", "Thumbs.db", "desktop.ini")
NO_JUNK = [".", *(f":(exclude,glob)**/{d}/**" for d in JUNK_DIRS), *(f":(exclude,glob)**/{f}" for f in JUNK_FILES)]


# A managed repo is marked in its own local git config (never in the user's files).
MANAGED_KEY = "aihub.managed"

# What a managed repo never saves: the junk above, build output, logs and secret
# files (so they can't leak if the user ever pushes the repo somewhere). Written
# to .git/info/exclude, which works like .gitignore without adding a file.
MANAGED_EXCLUDES = [
    *(f"{d}/" for d in JUNK_DIRS), *JUNK_FILES, "dist/", "build/", ".next/", ".cache/", "*.log",
    ".env", ".env.*", "!.env.example", "*.pem", "*.key",
]


class MergeConflict(GitError):
    """The run's changes and the user's own edits touch the same lines."""


async def _git_bytes(*args: str, cwd: Path) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        "git", *args, cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise GitError(err.decode(errors="replace").strip() or f"git {' '.join(args)} failed")
    return out


async def _git(*args: str, cwd: Path) -> str:
    return (await _git_bytes(*args, cwd=cwd)).decode(errors="replace")


# ---------- creating ----------

async def repo_root(path: Path) -> Path:
    """Return the top folder of the git repo that contains `path`."""
    if not path.is_dir():
        raise GitError(f"Folder not found: {path}")
    try:
        top = await _git("rev-parse", "--show-toplevel", cwd=path)
    except GitError:
        raise GitError(f"Not a git repository: {path}") from None
    try:
        await _git("rev-parse", "--verify", "HEAD", cwd=path)
    except GitError:
        raise GitError("The repository has no commits yet. Make one commit first.") from None
    return Path(top.strip())


async def head_commit(repo: Path) -> str:
    return (await _git("rev-parse", "HEAD", cwd=repo)).strip()


# ---------- folders without Git: AI-Hub sets it up ----------

def git_installed() -> bool:
    return shutil.which("git") is not None


async def folder_state(path: Path) -> dict:
    """What a folder needs before it can be a workspace.

    state: ready | no_git | no_commits | broken | missing | git_missing
    root:  the repo's top folder (may be a parent of `path`)
    """
    path = path.expanduser()
    if not git_installed():
        return {"state": "git_missing", "root": None, "managed": False, "error": None}
    if not path.is_dir():
        return {"state": "missing", "root": None, "managed": False, "error": None}
    try:
        top = Path((await _git("rev-parse", "--show-toplevel", cwd=path)).strip())
    except GitError as exc:
        if (path / ".git").exists():   # a repo git refuses to read (e.g. "dubious ownership")
            return {"state": "broken", "root": str(path), "managed": False, "error": str(exc)}
        return {"state": "no_git", "root": None, "managed": False, "error": None}
    try:
        await _git("rev-parse", "--verify", "HEAD", cwd=top)
    except GitError:
        return {"state": "no_commits", "root": str(top), "managed": await is_managed(top), "error": None}
    return {"state": "ready", "root": str(top), "managed": await is_managed(top), "error": None}


def _too_big_a_folder(path: Path) -> bool:
    resolved = path.resolve()
    return resolved.parent == resolved or resolved == Path.home().resolve()


async def setup_managed(path: Path) -> Path:
    """Make a folder usable by AI-Hub: local save points in a hidden .git folder.

    No git yet  -> git init, ignore junk and secrets (in .git/info/exclude, so no
                   file of the user's is added or changed), mark it managed,
                   first save point.
    No commits  -> just the first save point (the user's own repo: not marked).
    Nothing is pushed or uploaded, ever."""
    path = path.expanduser()
    state = await folder_state(path)
    if state["state"] == "git_missing":
        raise GitError("Git isn't installed. Install it (winget install --id Git.Git -e, or git-scm.com), "
                       "then restart AI-Hub.")
    if state["state"] == "missing":
        raise GitError(f"Folder not found: {path}")
    if state["state"] == "broken":
        raise GitError(f"Git can't read the repository in this folder: {state['error']}")
    if state["state"] == "ready":
        return Path(state["root"])
    if state["state"] == "no_git":
        if _too_big_a_folder(path):
            raise GitError("Pick your project's own folder, not a whole drive or your home folder.")
        await _git("init", cwd=path)
        exclude = path / ".git" / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        old = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        exclude.write_text(old.rstrip() + "\n\n# Added by AI-Hub: never saved in the local save points\n"
                           + "\n".join(MANAGED_EXCLUDES) + "\n", encoding="utf-8")
        await _git("config", MANAGED_KEY, "true", cwd=path)
        # Never rewrite line endings (Windows git turns LF into CRLF on checkout by default):
        # files must stay byte for byte as the user and the agents wrote them.
        await _git("config", "core.autocrlf", "false", cwd=path)
        root = path
    else:
        root = Path(state["root"])
    await _git("add", "--all", "--", *NO_JUNK, cwd=root)
    await _git(*await _identity(root), "commit", "--allow-empty", "-m", "AI-Hub: starting point", cwd=root)
    return root


async def is_managed(repo: Path) -> bool:
    try:
        return (await _git("config", "--get", MANAGED_KEY, cwd=repo)).strip().lower() == "true"
    except GitError:
        return False


async def save_point(repo: Path, message: str = "AI-Hub: your changes") -> bool:
    """Managed repos: save the user's own edits (so a new run starts from them)."""
    try:
        await _git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=repo)
        return False   # a merge is half done: don't commit in the middle of it
    except GitError:
        pass
    return await commit_all(repo, message)


async def apply_branch(repo: Path, branch: str) -> None:
    """Managed repos: put a kept run's changes into the user's folder.

    The user's own edits are saved first, then the branch is merged. If both
    changed the same lines, the merge is undone (nothing is lost: both sides
    stay saved) and MergeConflict says which files."""
    await save_point(repo, "AI-Hub: your changes (saved before applying a run)")
    identity = await _identity(repo)
    try:
        await _git(*identity, "merge", "--no-edit", "-m", f"AI-Hub: apply {branch}", branch, cwd=repo)
    except GitError as exc:
        try:
            files = (await _git("diff", "--name-only", "--diff-filter=U", cwd=repo)).split()
        except GitError:
            files = []
        try:
            await _git("merge", "--abort", cwd=repo)
        except GitError:
            pass
        if files:
            raise MergeConflict(
                "Couldn't put the changes into your folder: you also changed "
                + ", ".join(files[:5]) + (" and more" if len(files) > 5 else "")
                + " while the agent was working. Nothing is lost: your edits and the agent's work are both saved. "
                "Undo your edits to those files, or ask the agent to redo the change, then click Keep again.") from None
        raise GitError(f"Couldn't put the changes into your folder: {exc}") from None


async def create_worktree(repo: Path, run_id: str, base_commit: str) -> tuple[str, Path]:
    """Create a new branch + worktree for a run. Returns (branch, worktree path)."""
    branch = f"aihub/run-{run_id}"
    path = config.WORKTREES_DIR / run_id
    await _git("worktree", "add", "-b", branch, str(path), base_commit, cwd=repo)
    await copy_local_files(repo, path)
    return branch, path


async def copy_local_files(repo: Path, worktree: Path) -> list[str]:
    """Copy the repo's ignored .env files into a new worktree.

    They aren't in git (on purpose: they hold secrets), so a fresh worktree
    wouldn't have them and the app or its tests could fail there. Only files
    git ignores are copied, so they can never end up in a commit."""
    copied = []
    for file in sorted(repo.glob(".env*")):
        if not file.is_file() or file.name == ".env.example" or (worktree / file.name).exists():
            continue
        try:
            await _git("check-ignore", "-q", file.name, cwd=repo)
        except GitError:
            continue   # not ignored (git would track it): leave it alone
        try:
            shutil.copy2(file, worktree / file.name)
            copied.append(file.name)
        except OSError:
            pass
    return copied


# ---------- reading changes ----------

async def _track_new_files(worktree: Path) -> None:
    # `git diff` ignores untracked (new) files. "Intent to add" (-N) makes git
    # aware of them without staging their content, so they show in diffs.
    await _git("add", "--intent-to-add", "--all", "--", *NO_JUNK, cwd=worktree)


async def diff(worktree: Path, base: str = "HEAD") -> str:
    """Everything the agent changed as unified diff text, including new files."""
    await _track_new_files(worktree)
    return await _git("diff", base, cwd=worktree)


async def diff_stats(worktree: Path, base: str) -> tuple[list[str], int, int]:
    """(changed file paths, lines added, lines removed) compared to `base`."""
    await _track_new_files(worktree)
    out = await _git("diff", base, "--numstat", "--no-renames", "-z", cwd=worktree)
    files, added, removed = [], 0, 0
    for entry in (e for e in out.split("\0") if e):
        # Each entry: "<added>\t<removed>\t<path>"; binary files show "-" for counts.
        parts = entry.split("\t", 2)
        if len(parts) != 3:
            continue
        a, r, path = parts
        files.append(path)
        added += int(a) if a.isdigit() else 0
        removed += int(r) if r.isdigit() else 0
    return files, added, removed


# Files bigger than this are listed but their content is not sent to the UI.
MAX_FILE_BYTES = 1_000_000


async def changed_files(repo_dir: Path, base: str, target: str | None = None) -> list[ChangedFile]:
    """Each changed file with its old and new content, for a side-by-side diff.

    target=None compares `base` with the files on disk in `repo_dir` (a live
    worktree). target="<branch>" compares two commits (a kept run whose
    worktree folder is gone).

    A unified diff only has the changed lines. A side-by-side viewer like
    Monaco needs both full versions of each file, so we fetch them.
    """
    if target is None:
        await _track_new_files(repo_dir)
    range_args = [base, target] if target else [base]
    # -z: NUL-separated output, safe for paths with spaces or odd characters.
    # --no-renames: a rename shows as one delete + one add (simpler to display).
    out = await _git("diff", *range_args, "--name-status", "--no-renames", "-z", cwd=repo_dir)
    parts = [p for p in out.split("\0") if p]

    files = []
    for status, path in zip(parts[0::2], parts[1::2]):
        status = status[0]  # A (added), M (modified), D (deleted), T (type change)
        original = modified = None
        binary = too_large = False

        if status != "A":
            original, binary, too_large = _decode(await _git_bytes("show", f"{base}:{path}", cwd=repo_dir))
        if status != "D" and not binary and not too_large:
            if target:
                raw = await _git_bytes("show", f"{target}:{path}", cwd=repo_dir)
            else:
                raw = (repo_dir / path).read_bytes()
            modified, binary, too_large = _decode(raw)
        if binary or too_large:
            original = modified = None

        files.append(ChangedFile(
            path=path, status=status, original=original, modified=modified,
            binary=binary, too_large=too_large,
        ))
    return files


def _decode(raw: bytes) -> tuple[str | None, bool, bool]:
    """Returns (text, is_binary, is_too_large)."""
    if len(raw) > MAX_FILE_BYTES:
        return None, False, True
    if b"\0" in raw:
        return None, True, False
    try:
        return raw.decode("utf-8"), False, False
    except UnicodeDecodeError:
        return None, True, False


# ---------- keep / discard ----------

async def commit_all(worktree: Path, message: str) -> bool:
    """Commit every change in the worktree to its branch (junk files left out).
    False if nothing to commit."""
    await _git("add", "--all", "--", *NO_JUNK, cwd=worktree)
    if not (await _git("diff", "--cached", "--name-only", cwd=worktree)).strip():
        return False
    await _git(*await _identity(worktree), "commit", "-m", message, cwd=worktree)
    return True


async def _identity(folder: Path) -> list[str]:
    """No git identity configured: commit as AI-Hub instead of failing."""
    try:
        await _git("config", "user.email", cwd=folder)
        return []
    except GitError:
        return ["-c", "user.name=AI-Hub", "-c", "user.email=aihub@localhost"]


async def remove_worktree(repo: Path, worktree: Path) -> None:
    """Delete the worktree folder (the branch stays).

    On Windows `git worktree remove` can fail with "Directory not empty" when a
    file is read-only or still open for a moment (a test run, an agent's
    process, a cache folder). Then: delete the folder ourselves, retrying a
    few times, and let git forget it.
    """
    try:
        await _git("worktree", "remove", "--force", str(worktree), cwd=repo)
        return
    except GitError as exc:
        first_error = exc
    gone = await asyncio.to_thread(_delete_folder, worktree)
    try:
        await _git("worktree", "prune", cwd=repo)
    except GitError:
        pass
    if not gone:
        raise GitError(f"Couldn't delete the folder {worktree} (a program may still be using a file in it). "
                       f"You can delete it by hand later. ({first_error})")


def _delete_folder(path: Path, attempts: int = 6) -> bool:
    import os
    import shutil
    import stat
    import time

    def make_writable(func, target, _exc_info):
        try:
            os.chmod(target, stat.S_IWRITE)
            func(target)
        except OSError:
            pass

    for attempt in range(attempts):
        if not path.exists():
            return True
        try:
            shutil.rmtree(path, onerror=make_writable)
        except OSError:
            pass
        if not path.exists():
            return True
        time.sleep(0.4 * (attempt + 1))
    return not path.exists()


async def delete_branch(repo: Path, branch: str) -> None:
    await _git("branch", "-D", branch, cwd=repo)


async def prune(repo: Path) -> None:
    """Forget worktrees whose folders were deleted by hand."""
    await _git("worktree", "prune", cwd=repo)
