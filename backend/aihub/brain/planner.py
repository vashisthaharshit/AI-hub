"""The planner: turn a request into 2-5 steps that different agents can run.

One cheap call does both jobs: if the request is too vague it answers with
1-2 clarifying questions, otherwise with the plan. After the user answers,
it's called again with the answers and told not to ask more.

The plan is then checked and fixed BY CODE (free, and more reliable than
trusting a small model):

  checked (a problem -> the planner gets one retry, then the user sees it)
    - 1-5 work steps, each with a title, a brief and a "done when" check
    - no circular "depends on"
  fixed automatically (and the user is told, in plan.notes)
    - difficulty floor, from the code graph (brain/graph.py): a step that
      touches many files, big files or files many others depend on can't be
      "easy" (code only ever raises the planner's guess, never lowers it)
    - a check command that could change files or reach the network is dropped
    - a path that doesn't exist: if exactly one real file has that name, the
      path is corrected to it; else it counts as a new file (no extra AI call)
    - two steps that could run at the same time but share a file: the later
      one now waits for the earlier one (parallel steps never edit the same file)
    - two SMALL steps that could run at the same time (Cheapest/Balanced): the
      later one waits too. Parallel work gives speed, not savings: each parallel
      step starts a cold session and needs a merge. Small steps run one after
      the other, and merge_same_agent() can then put them in one session.
    - a final review step, by a fresh pair of eyes, depends on every other step
    - unknown "depends on" ids are dropped; type/difficulty get sane defaults

waves = the order things run in: every step in a wave can run in parallel.
"""

import json
import re

from aihub.brain import verify
from aihub.models import BrainPlan, PlanStep

MAX_WORK_STEPS = 5
MAX_QUESTIONS = 2
SMALL_STEP_FILES = 4    # a step with more files than this (or a hard one) is worth its own session
MERGE_MAX_FILES = 6     # merged steps together may touch at most this many files
STEP_TYPES = ("explore", "build", "test", "review", "fix")
DIFFICULTIES = ("easy", "medium", "hard")

INSTRUCTIONS = f"""You plan coding work for a team of AI coding agents (Claude Code, Codex, Antigravity).
You get a request and a short description of the repository. Split the work into a few steps
that different agents can do, some at the same time.

Rules:
- Use 1 to {MAX_WORK_STEPS} work steps. Prefer one step for a cohesive change, including its tests.
  Split only for distinct deliverables that benefit from separate execution. Only run steps in
  parallel when they can finish independently and have known, disjoint file scopes.
- Each step: a short title, a type ({", ".join(STEP_TYPES)}), a difficulty ({", ".join(DIFFICULTIES)}),
  the files or folders it will likely touch (repo-relative paths; mark files that don't exist yet with
  " (new)", e.g. "backend/auth/tokens.py (new)"), depends_on (ids of steps that must finish first),
  a brief (what the agent must do, 1-4 sentences, specific to this repo), done_when (in words: how to
  tell it works), and check: ONE quick shell command that exits with 0 only when the step works, or null.
  Good checks: a test file the step adds or changes ("pytest tests/test_auth.py -q", "npm test -- auth"),
  or a one-line python command that imports or calls the new code. A check must work on Windows and
  Linux, only look (never change files, install packages or use the network) and finish in under 2 minutes.
- Use the "Code that looks related" facts: real file paths, sizes, who depends on what, which tests exist.
  A step that changes a big file, many files, or a file many others use is not "easy".
- Don't add a final review step; it is added for you.
- Ask questions ONLY when the request is so vague that you cannot tell what to build or where (e.g. "make the app
  better"). A request that says what to add or change is NOT vague, even if some details are open: choose the
  most reasonable reading, put your assumption in the step brief, and plan. Never ask about things you can
  decide yourself (names, formats, wording). If you must ask, at most {MAX_QUESTIONS} short questions.
- Rate difficulty honestly: "easy" = a small, local change (about 1-2 files, no design decisions), even if it
  adds tests; "medium" = several files or real design choices; "hard" = large, risky or cross-cutting work.
  Don't rate a small change "medium" to be safe: bigger models and extra review steps cost real money.

Answer with JSON only, one of:
{{"questions": ["..."]}}
{{"steps": [{{"id": "s1", "title": "...", "type": "build", "difficulty": "medium", "files": ["..."],
  "depends_on": [], "brief": "...", "done_when": "...", "check": "pytest tests/test_x.py -q"}}]}}"""


class PlanError(RuntimeError):
    pass


def planner_input(request: str, digest: str, test_command: str | None,
                  questions: list[str], answers: list[str], problems: list[str] | None = None,
                  code_facts: str | None = None) -> str:
    parts = [f"Request:\n{request.strip()}"]
    if test_command:
        parts.append(f"The repo's test command: {test_command}")
    if code_facts:
        parts.append("Code that looks related (found by code, not guessed; sizes in lines, "
                     f"'used by' = files that import it):\n{code_facts}")
    if questions:
        qa = "\n".join(f"Q: {q}\nA: {(answers[i] if i < len(answers) else '').strip() or '(no answer)'}"
                       for i, q in enumerate(questions))
        parts.append(f"Your questions and the user's answers:\n{qa}\nDo not ask more questions; make the plan.")
    if problems:
        parts.append("Your previous plan had these problems; fix them:\n- " + "\n- ".join(problems))
    parts.append(f"Repository:\n{digest}")
    return "\n\n".join(parts)


def parse(answer: str) -> dict:
    start, end = answer.find("{"), answer.rfind("}")
    if start == -1 or end <= start:
        raise PlanError("The planner didn't answer with JSON.")
    try:
        data = json.loads(answer[start:end + 1])
    except ValueError:
        raise PlanError("The planner's JSON couldn't be read.") from None
    if not isinstance(data, dict):
        raise PlanError("The planner's answer isn't a JSON object.")
    return data


SPECIFIC_WORDS = 20


def is_specific(request: str) -> bool:
    """A request that already says what to do. A planner that still wants to ask
    questions about it is being over-careful, so it is told to just plan."""
    return len(request.split()) >= SPECIFIC_WORDS


def questions_of(data: dict) -> list[str]:
    qs = data.get("questions")
    if isinstance(qs, list) and not data.get("steps"):
        return [str(q).strip() for q in qs if str(q).strip()][:MAX_QUESTIONS]
    return []


NEW_MARK = re.compile(r"\s*\((?:new|new file)\)\s*$", re.I)


def _files(value) -> tuple[list[str], list[str]]:
    """(all paths, the ones marked "(new)") without the marks."""
    paths, new = [], []
    for p in _str_list(value):
        clean = NEW_MARK.sub("", p).strip().strip("/")
        if clean:
            paths.append(clean)
            if clean != p.strip("/"):
                new.append(clean)
    return paths, new


def _str_list(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    return [str(v).strip().strip("/") for v in value or [] if str(v).strip()] if isinstance(value, list) else []


def steps_of(data: dict) -> list[PlanStep]:
    raw = data.get("steps")
    if not isinstance(raw, list) or not raw:
        raise PlanError("The planner's answer has no steps.")
    steps = []
    for i, s in enumerate(raw, start=1):
        if not isinstance(s, dict):
            continue
        kind = str(s.get("type") or "build").strip().lower()
        diff = str(s.get("difficulty") or "medium").strip().lower()
        files, new_files = _files(s.get("files"))
        check = s.get("check")
        check = str(check).strip() if check and str(check).strip().lower() not in ("null", "none") else None
        steps.append(PlanStep(
            id=str(s.get("id") or f"s{i}").strip() or f"s{i}",
            title=str(s.get("title") or "").strip(),
            type=kind if kind in STEP_TYPES else "build",
            difficulty=diff if diff in DIFFICULTIES else "medium",
            files=files,
            new_files=new_files,
            depends_on=_str_list(s.get("depends_on")),
            brief=str(s.get("brief") or "").strip(),
            done_when=str(s.get("done_when") or "").strip(),
            check=check,
        ))
    return steps


# ---------- checking and fixing ----------

def _waves(steps: list[PlanStep]) -> list[list[str]] | None:
    """Topological levels; None if the steps depend on each other in a circle."""
    deps = {s.id: set(s.depends_on) for s in steps}
    done: set[str] = set()
    waves = []
    while len(done) < len(steps):
        wave = [s.id for s in steps if s.id not in done and deps[s.id] <= done]
        if not wave:
            return None
        waves.append(wave)
        done |= set(wave)
    return waves


def _needs(steps: list[PlanStep]) -> dict[str, set[str]]:
    """Every step a step waits for, directly or not."""
    by_id = {s.id: s for s in steps}
    memo: dict[str, set[str]] = {}

    def walk(sid: str, seen: frozenset) -> set[str]:
        if sid in memo:
            return memo[sid]
        out: set[str] = set()
        for d in by_id[sid].depends_on:
            if d in by_id and d not in seen:
                out |= {d} | walk(d, seen | {d})
        memo[sid] = out
        return out
    return {s.id: walk(s.id, frozenset({s.id})) for s in steps}


def _overlap(a: list[str], b: list[str]) -> str | None:
    """A file/folder both steps touch ("backend" overlaps "backend/auth.py")."""
    for x in a:
        for y in b:
            if x == y or x.startswith(y + "/") or y.startswith(x + "/"):
                return x if len(x) >= len(y) else y
    return None


LEVELS = {"easy": 0, "medium": 1, "hard": 2}


def _is_small(step: PlanStep) -> bool:
    return step.difficulty != "hard" and len(step.files) <= SMALL_STEP_FILES


def _serialize_small_parallel(work: list[PlanStep], notes: list[str]) -> None:
    """Small steps that could run at the same time run one after the other instead (see the docstring)."""
    for _ in range(len(work) * len(work)):
        needs = _needs(work)
        pair = next(((a, b) for i, a in enumerate(work) for b in work[i + 1:]
                     if a.id not in needs[b.id] and b.id not in needs[a.id] and _is_small(a) and _is_small(b)), None)
        if not pair:
            return
        a, b = pair
        b.depends_on.append(a.id)
        notes.append(f"'{b.title}' now waits for '{a.title}': both are small, so one after the other costs less "
                     "than starting two separate sessions.")


def _same_assignment(a: PlanStep, b: PlanStep) -> bool:
    x, y = a.assignment, b.assignment
    return bool(x and y and not x.manual and not y.manual
                and (x.agent_id, x.model, x.effort) == (y.agent_id, y.model, y.effort))


def merge_same_agent(plan: BrainPlan) -> list[str]:
    """Merge steps that run one right after the other and got the same agent, model and effort (in place).

    Every extra session pays a cold start: the agent reads the repo again and the system prompt is
    paid in full. A chain of small steps for one model is the same work in ONE session, so the
    steps are joined into one step with a combined brief. Never merged: a review (it needs fresh
    eyes), a hard step, a step the user picked an agent for, two steps that both have a check
    command, or steps that together touch more than MERGE_MAX_FILES files.
    Returns notes for the user."""
    notes: list[str] = []
    for _ in range(len(plan.steps)):
        by_id = {s.id: s for s in plan.steps}
        dependents: dict[str, list[str]] = {s.id: [] for s in plan.steps}
        for s in plan.steps:
            if s.type == "review":   # the review waits for everything; that never blocks a merge
                continue
            for d in s.depends_on:
                dependents.get(d, []).append(s.id)
        pair = None
        for b in plan.steps:
            if b.type == "review" or b.difficulty == "hard" or len(b.depends_on) != 1:
                continue
            a = by_id.get(b.depends_on[0])
            if (a is None or a.type == "review" or a.difficulty == "hard" or dependents[a.id] != [b.id]
                    or not _same_assignment(a, b) or (a.check and b.check)
                    or len({*a.files, *b.files}) > MERGE_MAX_FILES):
                continue
            pair = (a, b)
            break
        if not pair:
            break
        a, b = pair
        first = a.title
        a.title = f"{a.title} + {b.title}"
        a.brief = f"{a.brief}\n\nThen, in the same session: {b.brief}"
        a.done_when = f"{a.done_when} Then: {b.done_when}"
        a.files = [*a.files, *(f for f in b.files if f not in a.files)]
        a.new_files = [*a.new_files, *(f for f in b.new_files if f not in a.new_files)]
        a.check = a.check or b.check
        a.difficulty = max(a.difficulty, b.difficulty, key=LEVELS.__getitem__)
        if a.type != b.type:
            a.type = "build"
        if a.assignment:
            a.assignment.reason += "; merged with the next step: same model, so one session instead of two"
        for s in plan.steps:
            if s is not b and b.id in s.depends_on:
                s.depends_on = list(dict.fromkeys(a.id if d == b.id else d for d in s.depends_on))
                if s.type == "review":
                    s.files = sorted({f for w in plan.steps if w.type != "review" and w is not b for f in w.files})
        plan.steps = [s for s in plan.steps if s is not b]
        notes.append(f"Merged '{b.title}' into '{first}': the same model does both, "
                     "one after the other, so they share one session (one start-up cost instead of two).")
    if notes:
        plan.waves = _waves(plan.steps) or plan.waves
        plan.single = sum(s.type != "review" for s in plan.steps) == 1 and not plan.problems
    return notes


def difficulty_floor(step: PlanStep, signals: dict[str, dict]) -> tuple[str | None, str]:
    """The lowest difficulty the code allows for a step, and why (None = no floor)."""
    known = [signals[p] for p in step.files if p in signals and signals[p].get("exists")]
    paths = len(step.files)
    code_files = sum(k.get("files", 1) for k in known) + len(step.new_files)
    lines = sum(k.get("lines", 0) for k in known)
    fan_in = max((k.get("fan_in", 0) for k in known), default=0)
    if paths >= 8 or code_files >= 15 or lines >= 4000:
        return "hard", f"it touches {code_files} code files ({lines} lines)"
    if paths >= 4 or code_files >= 5:
        return "medium", f"it touches {code_files} code files"
    if fan_in >= 8:
        return "medium", f"{fan_in} other files depend on what it changes"
    if lines >= 2000:
        return "medium", f"the files it changes have {lines} lines"
    return None, ""


def check(steps: list[PlanStep], signals: dict[str, dict] | None = None, *,
          proportional: bool = False) -> tuple[list[PlanStep], list[str], list[str]]:
    """(fixed steps, notes for the user, problems that need a new plan).

    signals: per planned path, from the code graph (CodeGraph.signals); None = no code facts."""
    notes, problems = [], []
    work = [s for s in steps if s.type != "review"]
    reviews = [s for s in steps if s.type == "review"]

    # unique ids
    seen: set[str] = set()
    for i, s in enumerate(work, start=1):
        if s.id in seen or not re.fullmatch(r"[\w-]{1,20}", s.id):
            s.id = f"s{i}"
            while s.id in seen:
                s.id += "x"
        seen.add(s.id)

    if not work:
        problems.append("There are no work steps.")
    if len(work) > MAX_WORK_STEPS:
        problems.append(f"Too many steps ({len(work)}); use at most {MAX_WORK_STEPS}.")
    for s in work:
        missing = [name for name, value in (("title", s.title), ("brief", s.brief), ("done_when", s.done_when)) if not value]
        if missing:
            problems.append(f"Step {s.id} is missing: {', '.join(missing)}.")
        dropped = [d for d in s.depends_on if d not in seen or d == s.id]
        if dropped:
            s.depends_on = [d for d in s.depends_on if d not in dropped]
        why_not = verify.check_command_problem(s.check)
        if why_not:
            notes.append(f"'{s.title}': its check command ({s.check}) won't be run: {why_not}.")
            s.check = None
        if signals is not None:
            unmarked = []
            for i, f in enumerate(list(s.files)):
                info = signals.get(f, {})
                if f in s.new_files or info.get("exists", True):
                    continue
                if info.get("suggest") and info["suggest"] not in s.files:
                    s.files[i] = info["suggest"]
                    notes.append(f"'{s.title}': {f} doesn't exist; using {info['suggest']}.")
                else:
                    s.new_files.append(f)
                    unmarked.append(f)
            if unmarked:
                notes.append(f"'{s.title}': treated as new file{'s' if len(unmarked) > 1 else ''} "
                             f"(not in the repo yet): {', '.join(unmarked[:4])}.")
            floor, why = difficulty_floor(s, signals)
            if floor and LEVELS[floor] > LEVELS[s.difficulty]:
                notes.append(f"'{s.title}' is now {floor} (was {s.difficulty}): {why}.")
                s.difficulty = floor
    if _waves(work) is None:
        problems.append("Some steps wait for each other in a circle.")
        return work, notes, problems

    # parallel steps never share files: the later one waits
    for _ in range(len(work) * len(work)):
        needs = _needs(work)
        clash = next(((a, b, f) for i, a in enumerate(work) for b in work[i + 1:]
                      if a.id not in needs[b.id] and b.id not in needs[a.id]
                      and (f := _overlap(a.files, b.files) or
                           ("unknown file scope" if proportional and (not a.files or not b.files) else None))), None)
        if not clash:
            break
        a, b, f = clash
        b.depends_on.append(a.id)
        notes.append(f"'{b.title}' now waits for '{a.title}': {f}." if f == "unknown file scope"
                     else f"'{b.title}' now waits for '{a.title}': both change {f}.")

    if proportional:
        _serialize_small_parallel(work, notes)

    # one review at the end, depending on every work step
    review = reviews[0] if reviews else None
    if proportional and review is None and len(work) == 1:
        step = work[0]
        checked_files = (1 <= len(step.files) <= 4 and signals
                         and all(signals.get(path, {}).get("is_file") for path in step.files))
        if step.difficulty in ("easy", "medium") and step.type in ("fix", "build", "test") and checked_files and step.check:
            notes.append("The step's check command is required to pass. No separate review is scheduled.")
            return work, notes, problems
    if review is None:
        review = PlanStep(id="review", title="Review all changes", type="review", difficulty="medium",
                          brief="Read the full set of changes from the other steps. Look for bugs, missing pieces "
                                "and parts that don't fit together, and fix small problems.",
                          done_when="The changes make sense together and the tests pass.")
        notes.append("Added a final review step, done by a different agent from the one that wrote the code.")
    review.id = "review" if "review" not in seen else "review-final"
    review.depends_on = [s.id for s in work]
    review.files = sorted({f for s in work for f in s.files})
    return [*work, review], notes, problems


def build_plan(steps: list[PlanStep], made_by: str | None = None, extra_notes: list[str] | None = None,
               signals: dict[str, dict] | None = None, *, proportional: bool = False) -> BrainPlan:
    fixed, notes, problems = check(steps, signals, proportional=proportional)
    waves = _waves(fixed) or []
    work = [s for s in fixed if s.type != "review"]
    return BrainPlan(steps=fixed, waves=waves, notes=[*(extra_notes or []), *notes], problems=problems,
                     single=len(work) == 1 and not problems, made_by=made_by)
