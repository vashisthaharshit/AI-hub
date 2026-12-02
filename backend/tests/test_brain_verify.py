"""Evidence for Brain steps (brain/verify.py), the code graph (brain/graph.py) and
the planner using it (code facts, path fixes, difficulty floor, check commands)."""

import asyncio
import json
from pathlib import Path

from aihub.brain import graph as graph_module, memory as memory_module, planner, verify
from aihub.brain.graph import CodeGraph, is_test_file
from aihub.brain.memory import CodeIndex
from aihub.models import BrainAnswer, BrainCreate, BrainPlanRequest, PlanStep

from test_brain import FakeSummarizer, brain as make_brain
from test_brain_run import cmd, git, repo, setup, step, until  # noqa: F401 (repo is a fixture)


# ---------- free checks and evidence, in real runs ----------

def test_empty_diff_fails_a_build_step_then_passes(tmp_path, repo):
    script = {"API": [{}, {"files": {"api.py": "x = 1\n"}}]}
    db, adapter, runner = setup(tmp_path, repo, script, [step("s1", "API")])

    async def go():
        await runner.start("t1")
        task = await until(runner, {"done", "failed", "waiting"})
        prog = task.execution.steps["s1"]
        assert task.execution.state == "done" and prog.attempts == 2
        assert "no files were changed" in adapter.prompts[1][0]
        assert prog.evidence == "self" and "agent's word" in prog.evidence_detail

    asyncio.run(go())


def test_unavailable_local_runtime_pauses_without_model_escalation(tmp_path, repo):
    script = {"API": [{"tool_error": "Failed to create unified exec process: "
                                   "app runtime provisioning service is unavailable"}]}
    _, adapter, runner = setup(tmp_path, repo, script, [step("s1", "API")])

    async def go():
        await runner.start("t1")
        task = await until(runner, {"waiting", "done", "failed"})
        assert task.execution.state == "waiting"
        assert "app runtime provisioning service is unavailable" in task.execution.message
        assert len(adapter.prompts) == 1
        await runner.stop("t1")

    asyncio.run(go())


def test_syntax_error_and_skipped_tests_fail(tmp_path, repo):
    script = {"API": [{"files": {"api.py": "def broken(:\n"}},
                      {"files": {"api.py": "def ok():\n    return 1\n",
                                 "tests/test_api.py": "import pytest\n\n@pytest.mark.skip\ndef test_x():\n    pass\n"}}],
              }
    db, adapter, runner = setup(tmp_path, repo, script, [step("s1", "API")])

    async def go():
        await runner.start("t1")
        task = await until(runner, {"done", "failed", "waiting"})
        assert task.execution.state == "waiting"      # failed twice: the user decides
        assert "syntax errors: api.py line 1" in adapter.prompts[1][0]
        assert "skip" in task.execution.message and "@pytest.mark.skip" in task.execution.message
        await runner.stop("t1")

    asyncio.run(go())


def test_check_command_makes_a_step_verified(tmp_path, repo):
    check = cmd("import api, sys; sys.exit(0 if api.login() == 1 else 1)")
    s = step("s1", "API")
    s.check = check
    script = {"API": [{"files": {"api.py": "def login():\n    return 2\n"}},
                      {"files": {"api.py": "def login():\n    return 1\n"}}]}
    db, adapter, runner = setup(tmp_path, repo, script, [s])

    async def go():
        await runner.start("t1")
        task = await until(runner, {"done", "failed", "waiting"})
        prog = task.execution.steps["s1"]
        assert task.execution.state == "done" and prog.attempts == 2, task.execution.message
        assert "its check command failed" in adapter.prompts[1][0] and check in adapter.prompts[0][0]
        assert prog.evidence == "verified" and "check passed" in prog.evidence_detail
        build = {r["tier"]: (r["passed"], r["total"]) for r in db.step_stats() if r["step_type"] == "build"}
        assert build == {"small": (1, 2)}  # targeted check failure resumes the same model
        assert adapter.prompts[1][1].resume_session_id

    asyncio.run(go())


def test_tests_passing_without_new_tests_is_tests_evidence(tmp_path, repo):
    script = {"API": [{"files": {"api.py": "x = 1\n"}}]}
    db, adapter, runner = setup(tmp_path, repo, script, [step("s1", "API")], test_command=cmd("import sys; sys.exit(0)"))

    async def go():
        await runner.start("t1")
        task = await until(runner, {"done", "failed", "waiting"})
        assert task.execution.steps["s1"].evidence == "tests"

    asyncio.run(go())


def test_focused_plan_reuses_matching_check_and_rejects_unrelated_edits(tmp_path, repo, monkeypatch):
    (repo / "api.py").write_text("x = 0\n", encoding="utf-8")
    git(repo, "add", "api.py")
    git(repo, "commit", "-qm", "Add API fixture")
    check = cmd("import sys; sys.exit(0)")
    work = step("s1", "API", files=["api.py"])
    work.check = check
    script = {"API": [{"files": {"api.py": "x = 1\n", "unrelated.py": "y = 2\n"}},
                      {}, {"files": {"unrelated.py": None}}]}
    db, adapter, runner = setup(tmp_path, repo, script, [work], test_command=check)
    task = db.get_brain_task("t1")
    task.plan = planner.build_plan([task.plan.steps[0]], signals={"api.py": {"is_file": True}}, proportional=True)
    db.save_brain_task(task)

    async def duplicate_check(*args):
        raise AssertionError("the identical command should not run twice")

    monkeypatch.setattr(verify, "run_check", duplicate_check)

    async def go():
        await runner.start("t1")
        task = await until(runner, {"waiting", "done", "failed"})
        assert task.execution.state == "waiting", task.execution.message
        assert "outside the checked step's file scope" in task.execution.message
        await runner.answer("t1", BrainAnswer(action="retry"))
        task = await until(runner, {"waiting", "done", "failed"})
        assert task.execution.state == "done", task.execution.message
        assert task.execution.steps["s1"].evidence == "verified"
        assert len(adapter.prompts) == 3

    asyncio.run(go())


def test_path_correction_reuses_one_repository_listing(repo, monkeypatch):
    (repo / "api.py").write_text("x = 0\n", encoding="utf-8")
    list_files = graph_module.list_files
    calls = []

    def counted(folder):
        calls.append(folder)
        return list_files(folder)

    monkeypatch.setattr(graph_module, "list_files", counted)
    monkeypatch.setattr(memory_module, "list_files", counted)
    graph = CodeGraph(CodeIndex())
    signals = graph.signals(repo, ["incorrect/api.py"])
    assert signals["incorrect/api.py"]["suggest"] == "api.py"
    assert signals["api.py"]["is_file"] is True
    assert calls == [repo]


def test_plan_budget_stop_preserves_completed_work_and_can_continue(tmp_path, repo):
    from aihub.models import BrainTaskEdit, TaskBudget

    db, adapter, runner = setup(tmp_path, repo, {"API": [{"files": {"api.py": "x = 1\n"}}]}, [step("s1", "API")])

    async def go():
        await runner.brain.edit("t1", BrainTaskEdit(budget=TaskBudget(max_calls=1)))
        await runner.start("t1")
        task = await until(runner, {"stopped", "done", "failed"})
        assert task.execution.state == "stopped" and "1 of 1" in task.execution.message
        assert task.execution.steps["s1"].state == "passed"
        assert (Path(task.execution.worktree_path) / "api.py").is_file()
        assert len(adapter.prompts) == 1
        await runner.brain.edit("t1", BrainTaskEdit(budget=TaskBudget(max_calls=2)))
        await runner.start("t1")
        task = await until(runner, {"stopped", "done", "failed"})
        assert task.execution.state == "done"
        assert len(adapter.prompts) == 2 and task.usage["review"].calls == 1

    asyncio.run(go())


def test_planned_acceptance_checks_starting_and_final_code(tmp_path, repo):
    from aihub.models import TaskControls

    db, _, runner = setup(tmp_path, repo, {"API": [{"files": {"api.py": "x = 1\n"}}]}, [step("s1", "API")])
    task = db.get_brain_task("t1")
    task.controls = TaskControls(
        acceptance_command=cmd("from pathlib import Path; assert Path('api.py').exists()"),
        require_regression=True,
    )
    db.save_brain_task(task)

    async def go():
        await runner.start("t1")
        task = await until(runner, {"done", "waiting", "failed"})
        assert task.execution.state == "done", task.execution.message
        assert task.execution.acceptance.baseline_exit == 1
        assert task.execution.acceptance.passed

    asyncio.run(go())


def test_parallel_steps_are_upgraded_when_the_combined_tests_pass(tmp_path, repo):
    script = {"A": [{"files": {"a.py": "a = 1\n"}}], "B": [{"files": {"b.py": "b = 1\n"}}]}
    steps = [step("s1", "A", files=["a.py"]), step("s2", "B", files=["b.py"])]
    db, adapter, runner = setup(tmp_path, repo, script, steps, test_command=cmd("import sys; sys.exit(0)"))

    async def go():
        await runner.start("t1")
        task = await until(runner, {"done", "failed", "waiting"})
        assert task.execution.state == "done", task.execution.message
        assert [task.execution.steps[s].evidence for s in ("s1", "s2")] == ["tests", "tests"]

    asyncio.run(go())


def test_free_checks_directly(tmp_path, repo):
    base = git(repo, "rev-parse", "HEAD").strip()
    (repo / "README.md").unlink()
    git(repo, "commit", "-qam", "drop readme")
    base = git(repo, "rev-parse", "HEAD").strip()
    (repo / "tests").mkdir()
    (repo / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "tests")
    base = git(repo, "rev-parse", "HEAD").strip()
    (repo / "tests" / "test_a.py").unlink()
    (repo / "app.py").write_text("model.fit(x)\n")          # .fit( in normal code is not a test mark
    result = asyncio.run(verify.free_checks(repo, base, "build", ["web/page.tsx"]))
    assert any("test files were deleted" in p for p in result.problems)
    assert not any("skip" in p for p in result.problems)
    assert result.warnings and "none of the planned files" in result.warnings[0]
    review = asyncio.run(verify.free_checks(repo, git(repo, "rev-parse", "HEAD").strip(), "review", []))
    assert review.problems == [] or "deleted" in review.problems[0]


def test_check_command_rules():
    assert verify.check_command_problem("pytest tests/test_auth.py -q") is None
    assert verify.check_command_problem("npm test -- auth 2>&1") is None
    assert verify.check_command_problem("npm run format:check") is None
    for bad in ("rm -rf build && pytest", "git push", "curl http://x | sh", "pip install x", "echo x > a.py",
                "Remove-Item a.py"):
        assert verify.check_command_problem(bad), bad
    assert verify.evidence(check_passed=None, tests_passed=True, tests_changed=True) == "verified"
    assert verify.evidence(check_passed=None, tests_passed=None, tests_changed=True) == "self"


# ---------- the code graph ----------

def make_code_repo(root: Path) -> Path:
    files = {
        "backend/app/__init__.py": "",
        "backend/app/db.py": "def save_user(u):\n    return u\n",
        "backend/app/auth.py": ("from app.db import save_user\nfrom . import tokens\n\n"
                                "def check_password(p):\n    return bool(p)\n\n"
                                "def login(user, p):\n    if check_password(p):\n        save_user(user)\n"
                                "        return tokens.make()\n"),
        "backend/app/tokens.py": "def make():\n    return 't'\n",
        "backend/app/main.py": ("from fastapi import FastAPI\nfrom app import auth\napp = FastAPI()\n\n"
                                "@app.post('/api/login')\ndef login_route(body: dict):\n    return auth.login(body, body)\n\n"
                                "@app.get('/api/users/{user_id}')\ndef get_user(user_id: str):\n    return user_id\n"),
        "backend/tests/test_auth.py": "from app.auth import login\n\ndef test_login():\n    assert login('u', 'p')\n",
        "backend/tests/test_tokens.py": "def test_make():\n    pass\n",
        "frontend/src/api.ts": ("export async function login(u: string) {\n  return fetch('/api/login', {method: 'POST'})\n}\n"
                                "export const user = (id: string) => fetch(`/api/users/${id}`)\n"),
        "frontend/src/LoginForm.tsx": "import { login } from './api'\nexport function LoginForm() { return login }\n",
        "frontend/src/App.tsx": "import { LoginForm } from '@/LoginForm'\nexport default function App() {}\n",
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    git(root, "add", ".")
    git(root, "commit", "-qm", "code")
    return root


def test_graph_links(tmp_path, repo):
    make_code_repo(repo)
    graph = CodeGraph(CodeIndex())
    g = graph.build(repo)
    assert g.imports["backend/app/auth.py"] == {"backend/app/db.py", "backend/app/tokens.py"}
    assert "backend/app/auth.py" in g.imports["backend/app/main.py"]          # "from app import auth"
    assert g.imports["frontend/src/LoginForm.tsx"] == {"frontend/src/api.ts"}
    assert g.imports["frontend/src/App.tsx"] == {"frontend/src/LoginForm.tsx"}  # the @/ alias
    assert ("POST", "/api/login", "login_route", "backend/app/main.py") in g.routes
    assert [c for c, _, _ in g.requests["POST /api/login"]] == ["frontend/src/api.ts"]
    assert g.requests["GET /api/users/{user_id}"][0][2] is True                 # a template URL: maybe
    assert g.tests["backend/app/auth.py"] == {"backend/tests/test_auth.py"}
    assert g.tests_maybe["backend/app/tokens.py"] == {"backend/tests/test_tokens.py"}   # by name only
    assert ("backend/app/auth.py", "login") in g.callers[("backend/app/auth.py", "check_password")]
    assert graph.callers_of(repo, "save_user") == ["backend/app/auth.py: login()"]
    assert is_test_file("web/__tests__/x.ts") and is_test_file("a/b.spec.tsx") and not is_test_file("a/testing.py")


def test_provider_busy():
    busy = ["error: Our servers are experiencing high traffic right now, please try again in a minute",
            "429 Too Many Requests", "API Error: 529 Overloaded", "rate limit reached for this model",
            "Service Unavailable", "the model is temporarily unavailable"]
    assert all(verify.provider_busy(e) for e in busy)
    real = ["the tests fail (pytest -q)", "its check command failed (pytest, exit code 1)",
            "the agent says it's blocked: no frontend folder", "", "SyntaxError in app.py line 503x"]
    assert not any(verify.provider_busy(e) for e in real)


def test_graph_explorer_export(repo):
    graph = CodeGraph(CodeIndex()).build(make_code_repo(repo)).export()
    nodes = {node.id: node for node in graph.nodes}
    assert len(nodes) == len(graph.nodes)
    assert {node.kind for node in graph.nodes} == {"file", "symbol", "route", "test"}
    assert all(edge.source in nodes and edge.target in nodes for edge in graph.edges)
    assert any(node.kind == "symbol" and node.label == "LoginForm" for node in graph.nodes)
    assert {edge.kind for edge in graph.edges} == {"imports", "defines", "calls", "handles", "requests", "tested by"}
    assert any(edge.tentative and nodes[edge.target].label == "GET /api/users/{user_id}" for edge in graph.edges)
    assert any(edge.tentative and nodes[edge.target].label == "test_tokens.py" for edge in graph.edges)


def test_graph_questions(tmp_path, repo):
    make_code_repo(repo)
    graph = CodeGraph(CodeIndex())
    related = graph.related(repo, "login")
    assert "backend/app/auth.py" in related and "tested by: backend/tests/test_auth.py" in related
    assert "called from the frontend by: frontend/src/api.ts" in related
    impact = graph.impact(repo, "db.py")
    assert "Imported by 1 file: backend/app/auth.py" in impact and "backend/app/main.py" in impact
    assert "test_auth.py" in graph.tests_for(repo, "backend/app/auth.py")
    facts = graph.planner_facts(repo, "Add a remember-me option to login")
    assert "backend/app/auth.py" in facts and "POST /api/login" in facts
    signals = graph.signals(repo, ["backend/app/db.py", "backend/auth.py", "backend/app", "web/new.tsx"])
    assert signals["backend/app/db.py"]["fan_in"] == 1 and signals["backend/app/db.py"]["tests"] is False
    assert signals["backend/auth.py"]["suggest"] == "backend/app/auth.py"
    assert signals["backend/app"]["files"] == 5 and signals["web/new.tsx"]["exists"] is False
    # changed files are re-read, unchanged ones aren't
    (repo / "backend/app/db.py").write_text("def save_user(u):\n    return u\n\ndef delete_user(u):\n    pass\n")
    assert "delete_user" in graph.build(repo).files["backend/app/db.py"].defs


# ---------- the planner with code facts ----------

def test_planner_fixes_paths_marks_new_files_and_sets_a_floor(tmp_path, repo):
    make_code_repo(repo)
    graph = CodeGraph(CodeIndex())
    data = {"steps": [
        {"id": "s1", "title": "Auth", "type": "build", "difficulty": "easy",
         "files": ["backend/auth.py", "backend/app/remember.py (new)"], "brief": "b", "done_when": "d",
         "check": "pytest backend/tests/test_auth.py -q"},
        {"id": "s2", "title": "Lots", "type": "build", "difficulty": "easy",
         "files": ["frontend/src/a.tsx", "frontend/src/b.tsx", "frontend/src/c.tsx", "frontend/src/d.tsx"],
         "brief": "b", "done_when": "d", "check": "rm -rf x"},
    ]}
    steps = planner.steps_of(data)
    assert steps[0].new_files == ["backend/app/remember.py"] and steps[0].check.startswith("pytest")
    signals = graph.signals(repo, sorted({f for s in steps for f in s.files}))
    plan = planner.build_plan(steps, signals=signals)
    s1, s2 = plan.steps[0], plan.steps[1]
    assert s1.files == ["backend/app/auth.py", "backend/app/remember.py"]
    assert s2.difficulty == "medium" and s2.check is None and len(s2.new_files) == 4
    assert any("using backend/app/auth.py" in n for n in plan.notes)
    assert any("is now medium" in n for n in plan.notes)
    assert any("won't be run" in n for n in plan.notes)
    assert not plan.problems


def test_floor_never_lowers_and_counts_dependents():
    s = PlanStep(id="s", title="t", difficulty="hard", files=["m.py"], brief="b", done_when="d")
    assert planner.difficulty_floor(s, {"m.py": {"exists": True, "files": 1, "lines": 10, "fan_in": 9}})[0] == "medium"
    plan = planner.build_plan([s], signals={"m.py": {"exists": True, "files": 1, "lines": 10, "fan_in": 9}})
    assert plan.steps[0].difficulty == "hard"


def test_the_planner_gets_code_facts(tmp_path, repo):
    make_code_repo(repo)
    answer = json.dumps({"steps": [
        {"id": "s1", "title": "API", "type": "build", "difficulty": "easy", "files": ["backend/app/auth.py"],
         "brief": "b", "done_when": "d", "check": None},
        {"id": "s2", "title": "Page", "type": "build", "difficulty": "easy", "files": ["frontend/src/LoginForm.tsx"],
         "brief": "b", "done_when": "d"}]})
    b = make_brain(tmp_path, [answer])
    b.summarizer = FakeSummarizer([answer])
    task = asyncio.run(b.create(BrainCreate(repo_path=str(repo), request="Build a remember-me login option in the "
                                            "backend and the frontend, with tests and a refactor of the auth flow")))
    if task.state != "planned":
        task = asyncio.run(b.plan(task.id, BrainPlanRequest(skip_questions=True)))
    prompt = b.summarizer.calls[-1]
    assert "Code that looks related" in prompt and "backend/app/auth.py" in prompt and "POST /api/login" in prompt
    assert task.plan and not task.plan.problems
