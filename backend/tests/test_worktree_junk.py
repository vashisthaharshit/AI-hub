"""Junk files (bytecode, caches, installed packages) never get into a run's diff or commits."""

import asyncio
import subprocess
from pathlib import Path

from aihub import worktree


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "main.py").write_text("print(1)\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "start")
    return repo


def write(path: Path, text: str = "x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_commit_leaves_junk_out(tmp_path):
    repo = make_repo(tmp_path)
    write(repo / "utils.py", "def f(): pass\n")
    write(repo / "tests" / "test_utils.py", "def test_f(): pass\n")
    for junk in ("__pycache__/main.cpython-314.pyc", "tests/__pycache__/t.pyc", "stray.pyc", ".pytest_cache/v/x",
                 "web/node_modules/pkg/index.js", ".venv/bin/python", ".DS_Store", "docs/Thumbs.db"):
        write(repo / junk)

    assert asyncio.run(worktree.commit_all(repo, "step")) is True
    committed = sorted(git(repo, "show", "--name-only", "--format=", "HEAD").split())
    assert committed == ["tests/test_utils.py", "utils.py"]


def test_only_junk_is_nothing_to_commit(tmp_path):
    repo = make_repo(tmp_path)
    write(repo / "__pycache__" / "main.cpython-314.pyc")
    assert asyncio.run(worktree.commit_all(repo, "step")) is False


def test_diff_ignores_junk(tmp_path):
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD").strip()
    write(repo / "utils.py", "a = 1\n")
    write(repo / "tests" / "__pycache__" / "t.pyc")
    files, added, _ = asyncio.run(worktree.diff_stats(repo, base))
    assert files == ["utils.py"] and added == 1
