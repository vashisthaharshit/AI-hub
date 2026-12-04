"""Folders without Git: AI-Hub sets up local save points and handles git for the user."""

import asyncio
import subprocess
from pathlib import Path

import pytest

from aihub import config, worktree, workspaces
from aihub.db import Database
from aihub.models import RunCreate, WorkspaceCreate
from aihub.runner import RunError

from test_runner import FakeAdapter, make_manager, wait_turn


def git(folder: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def plain(tmp_path, monkeypatch) -> Path:
    """A project folder that has never used Git."""
    monkeypatch.setattr(config, "WORKTREES_DIR", tmp_path / "worktrees")
    config.WORKTREES_DIR.mkdir()
    folder = tmp_path / "project"
    (folder / "node_modules" / "lib").mkdir(parents=True)
    (folder / "node_modules" / "lib" / "index.js").write_bytes(b"junk\n")
    (folder / "app.py").write_bytes(b"print('hi')\n")
    (folder / ".env").write_bytes(b"SECRET=1\n")
    return folder


def test_folder_states(plain, tmp_path):
    assert asyncio.run(worktree.folder_state(plain))["state"] == "no_git"
    assert asyncio.run(worktree.folder_state(tmp_path / "nope"))["state"] == "missing"


def test_setup_makes_local_save_points_without_touching_files(plain):
    root = asyncio.run(worktree.setup_managed(plain))
    assert root == plain
    state = asyncio.run(worktree.folder_state(plain))
    assert state["state"] == "ready" and state["managed"] is True
    saved = git(plain, "ls-files").split()
    assert saved == ["app.py"]                       # no junk, no secrets
    assert not (plain / ".gitignore").exists()      # rules live in .git/info/exclude
    assert git(plain, "remote").strip() == ""       # nothing to push to
    assert git(plain, "config", "core.autocrlf").strip() == "false"   # line endings never rewritten
    assert (plain / ".env").read_bytes() == b"SECRET=1\n"


def test_whole_drive_or_home_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    with pytest.raises(worktree.GitError, match="own folder"):
        asyncio.run(worktree.setup_managed(tmp_path))


def test_repo_without_commits_gets_a_first_save_point(tmp_path):
    folder = tmp_path / "r"
    folder.mkdir()
    git(folder, "init")
    (folder / "a.txt").write_bytes(b"a\n")
    assert asyncio.run(worktree.folder_state(folder))["state"] == "no_commits"
    asyncio.run(worktree.setup_managed(folder))
    assert git(folder, "ls-files").split() == ["a.txt"]
    assert asyncio.run(worktree.is_managed(folder)) is False   # the user's own repo: not taken over


def test_workspace_create_needs_the_tick(plain, tmp_path):
    db = Database(tmp_path / "t.db")
    with pytest.raises(workspaces.WorkspaceError, match="Set it up for me"):
        asyncio.run(workspaces.create(db, WorkspaceCreate(repo_path=str(plain))))
    ws = asyncio.run(workspaces.create(db, WorkspaceCreate(repo_path=str(plain), setup_git=True)))
    assert Path(ws.repo_path) == plain


def test_run_starts_from_the_users_latest_edits_and_keep_applies(plain, tmp_path):
    async def scenario():
        await worktree.setup_managed(plain)
        (plain / "app.py").write_bytes(b"print('edited by me')\n")      # not saved by the user
        runs = make_manager(tmp_path, FakeAdapter())
        info = await runs.start(RunCreate(agent_id="fake", repo_path=str(plain), prompt="add a file"))
        await wait_turn(runs, info.id)
        wt = Path(runs.db.get_run(info.id).worktree_path)
        assert (wt / "app.py").read_bytes() == b"print('edited by me')\n"   # the agent saw the edit
        assert (wt / ".env").read_bytes() == b"SECRET=1\n"                  # secrets copied, not committed

        (plain / "notes.txt").write_bytes(b"mine\n")                        # the user keeps working meanwhile
        kept = await runs.keep(info.id)
        assert kept.outcome == "kept" and kept.applied is True
        assert (plain / "file1.txt").read_bytes() == b"hi\n"                # the agent's file is in the folder
        assert (plain / "notes.txt").read_bytes() == b"mine\n"              # and the user's edit is kept
        assert "file1.txt" not in git(plain, "status", "--porcelain")
        assert ".env" not in git(plain, "ls-files")

    asyncio.run(scenario())


class EditsApp(FakeAdapter):
    async def run(self, prompt, workdir, options=None):
        async for event in super().run(prompt, workdir, options):
            if event.kind == "result":
                (workdir / "app.py").write_bytes(b"print('agent')\n")
            yield event


def test_conflict_keeps_both_sides_and_explains(plain, tmp_path):
    async def scenario():
        await worktree.setup_managed(plain)
        runs = make_manager(tmp_path, EditsApp())
        info = await runs.start(RunCreate(agent_id="fake", repo_path=str(plain), prompt="change app"))
        await wait_turn(runs, info.id)
        (plain / "app.py").write_bytes(b"print('me')\n")
        with pytest.raises(RunError, match="app.py"):
            await runs.keep(info.id)
        assert (plain / "app.py").read_bytes() == b"print('me')\n"          # the user's version untouched
        assert runs.db.get_run(info.id).outcome is None                     # can try again later
        assert not (plain / ".git" / "MERGE_HEAD").exists()

    asyncio.run(scenario())


def test_git_users_keep_working_as_before(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKTREES_DIR", tmp_path / "worktrees")
    config.WORKTREES_DIR.mkdir()
    folder = tmp_path / "repo"
    folder.mkdir()
    git(folder, "init")
    (folder / "README.md").write_bytes(b"x\n")
    git(folder, "add", ".")
    git(folder, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "init")

    async def scenario():
        runs = make_manager(tmp_path, FakeAdapter())
        info = await runs.start(RunCreate(agent_id="fake", repo_path=str(folder), prompt="x"))
        await wait_turn(runs, info.id)
        kept = await runs.keep(info.id)
        assert kept.applied is False and not (folder / "file1.txt").exists()   # stays on its branch

    asyncio.run(scenario())
