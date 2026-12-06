"""Brain step 2: the router picks an agent, model and effort for each step."""

from aihub.brain import planner, router
from aihub.models import (
    AccountInfo, AgentStatus, BrainPlan, ModelOption, PlanStep, StepAssignment, UsageWindow,
)

EFFORTS = ["low", "medium", "high", "xhigh"]


def test_router_prefers_lower_cost_per_verified_pass_with_equal_reliability():
    from aihub.brain import learning

    stats = {("build", "easy", "small"): (8, 9), ("build", "easy", "medium"): (9, 10)}
    costs = {("build", "easy", "small"): 0.12, ("build", "easy", "medium"): 0.06}
    tier, reason = learning.lower_verified_cost(0, "build", "easy", stats, costs)
    assert tier == 1 and "cost less per verified pass" in reason
    stats[("build", "easy", "medium")] = (7, 10)
    assert learning.lower_verified_cost(0, "build", "easy", stats, costs) == (0, None)


def claude(used=None, hidden=()):
    return AgentStatus(
        id="claude-code", name="Claude Code", state="ready", hidden_models=list(hidden),
        models=[ModelOption(id="haiku", label="Haiku", efforts=EFFORTS), ModelOption(id="sonnet", label="Sonnet", efforts=EFFORTS),
                ModelOption(id="opus", label="Opus", efforts=EFFORTS)],
        account=AccountInfo(usage=[UsageWindow(label="5-hour limit", used_percent=used)]) if used is not None else None,
    )


def codex(used=None, state="ready"):
    return AgentStatus(
        id="codex", name="Codex", state=state,
        models=[ModelOption(id="gpt-5.1-codex-mini", label="GPT-5.1-Codex-Mini", efforts=EFFORTS),
                ModelOption(id="gpt-5.1-codex", label="GPT-5.1-Codex", efforts=EFFORTS),
                ModelOption(id="gpt-5.1-codex-max", label="GPT-5.1-Codex-Max", efforts=EFFORTS)],
        account=AccountInfo(usage=[UsageWindow(label="Weekly limit", used_percent=used)]) if used is not None else None,
    )


def step(sid, difficulty="medium", files=(), deps=(), kind="build"):
    return PlanStep(id=sid, title=sid, type=kind, difficulty=difficulty, files=list(files), depends_on=list(deps),
                    brief="b", done_when="d")


def plan(*steps) -> BrainPlan:
    return planner.build_plan(list(steps))


def models(p: BrainPlan) -> dict[str, str]:
    return {s.id: s.assignment.model for s in p.steps}


def test_tiers_by_name():
    assert [router.tier_of(m) for m in claude().models] == ["small", "medium", "strong"]
    assert [router.tier_of(m) for m in codex().models] == ["small", "medium", "strong"]


def test_mode_table():
    def pick(mode):
        p = plan(step("e", "easy", ["a"]), step("m", "medium", ["b"]), step("h", "hard", ["c"]))
        router.route(p, [claude()], mode)
        return [models(p)[x] for x in ("e", "m", "h")]
    assert pick("cheapest") == ["haiku", "haiku", "sonnet"]
    assert pick("balanced") == ["haiku", "sonnet", "opus"]
    assert pick("best") == ["sonnet", "opus", "opus"]


def test_effort():
    p = plan(step("e", "easy", ["a"]), step("m", "medium", ["b"]), step("h", "hard", ["c"]))
    router.route(p, [claude()], "balanced")
    by = {s.id: s.assignment.effort for s in p.steps}
    assert (by["e"], by["m"], by["h"]) == ("low", "medium", "high")   # always explicit (Codex defaults to low)
    router.route(p, [claude()], "best")
    assert {s.id: s.assignment.effort for s in p.steps}["h"] == "xhigh"


def test_review_is_never_small():
    p = plan(step("e", "easy", ["a"]))
    router.route(p, [claude()], "cheapest")
    review = p.steps[-1]
    assert review.type == "review" and review.assignment.model == "sonnet"


def test_parallel_steps_are_spread_across_agents():
    p = plan(step("a", files=["x"]), step("b", files=["y"]))
    router.route(p, [claude(), codex()], "balanced")
    a, b, review = p.steps
    assert {a.assignment.agent_id, b.assignment.agent_id} == {"claude-code", "codex"}
    assert "spread out" in b.assignment.reason


def test_review_by_a_different_agent():
    p = plan(step("a", files=["x"]), step("b", files=["x"]))   # b waits for a: one wave each
    router.route(p, [claude(), codex()], "balanced")
    a, b, review = p.steps
    assert a.assignment.agent_id == b.assignment.agent_id == "claude-code"
    assert review.assignment.agent_id == "codex" and "different agent" in review.assignment.reason


def test_agent_near_its_limit_is_avoided():
    p = plan(step("a", files=["x"]))
    router.route(p, [claude(used=95), codex(used=10)], "balanced")
    assert p.steps[0].assignment.agent_id == "codex"
    assert "near its usage limit" in p.steps[0].assignment.reason


def test_used_up_agent_only_when_nothing_else():
    p = plan(step("a", files=["x"]))
    router.route(p, [claude(used=100)], "balanced")
    assert p.steps[0].assignment.agent_id == "claude-code" and "nothing else fits" in p.steps[0].assignment.reason


def test_hidden_models_and_missing_agents():
    p = plan(step("h", "hard", ["x"]))
    router.route(p, [claude(hidden=["opus"]), codex(state="not_installed")], "balanced")
    h = p.steps[0].assignment
    assert h.agent_id == "claude-code" and h.model == "sonnet" and "closest one" in h.reason
    assert router.route(plan(step("a")), [codex(state="not_signed_in")], "balanced")  # a note: no agent


def test_user_choice_wins_while_usable():
    p = plan(step("a", "easy", ["x"]))
    p.steps[0].assignment = StepAssignment(agent_id="codex", agent_name="Codex", model="gpt-5.1-codex-max",
                                           model_label="Max", reason="mine", manual=True)
    assert router.route(p, [claude(), codex()], "cheapest") == []
    assert p.steps[0].assignment.model == "gpt-5.1-codex-max"
    notes = router.route(p, [claude()], "cheapest")               # Codex is gone now
    assert notes and p.steps[0].assignment.agent_id == "claude-code" and not p.steps[0].assignment.manual


def opt(id_, label, description=None):
    return ModelOption(id=id_, label=label, description=description, efforts=EFFORTS)


# What the agents really report (from scripts/probe_models.py): Codex's names don't
# say their size, the descriptions do; both lists include older generations.
REAL_CODEX = [opt("gpt-6.2-sol", "GPT-6.2-Sol", "Fast, go-to model for coding and everyday work."),
              opt("gpt-6.2-astra", "GPT-6.2-Astra", "Our most capable model for complex coding and professional work."),
              opt("gpt-6.1-terra", "GPT-6.1 Terra", "Efficient model that excels at visual understanding and computer use."),
              opt("gpt-6-astra", "GPT-6-Astra", "Previous generation model for complex coding and professional work."),
              opt("gpt-6-luna", "GPT-6-Luna", "Fast and affordable model for easier tasks."),
              opt("gpt-5.6-luna", "GPT-5.6-Luna", "Legacy fast model for simpler tasks.")]
REAL_CLAUDE = [opt("default", "Default (recommended)", "Opus 5.5 · Best for everyday, complex tasks"),
               opt("opus", "Opus 5.5", "For complex work and everyday tasks"),
               opt("sonnet", "Sonnet 5.5", "Most efficient for simpler tasks"),
               opt("fable", "Fable 5.2", "For your toughest challenges"),
               opt("haiku", "Haiku 5.5", "Fastest for quick answers"),
               opt("claude-haiku-4-5-20251001", "Haiku 4.5", "Fastest for quick answers"),
               opt("claude-opus-4-8", "Opus 4.8", "Best for everyday, complex tasks")]


def pick(models, mode, difficulty):
    agent = AgentStatus(id="a", name="A", state="ready", models=models)
    p = plan(step("s", difficulty, ["x"]))
    router.route(p, [agent], mode)
    return p.steps[0].assignment.model


def test_real_codex_models_by_description():
    assert [pick(REAL_CODEX, "balanced", d) for d in ("easy", "medium", "hard")] == ["gpt-6-luna", "gpt-6.2-sol", "gpt-6.2-astra"]
    assert router.size_of(REAL_CODEX[3]) == 2 and router.is_old(REAL_CODEX[3])     # previous generation: never picked


def test_real_claude_models_newest_and_top_only_when_wanted():
    assert [pick(REAL_CLAUDE, "balanced", d) for d in ("easy", "medium", "hard")] == ["haiku", "sonnet", "opus"]
    assert pick(REAL_CLAUDE, "best", "hard") == "fable"                               # the top model: Best + hard only
    assert router.size_of(REAL_CLAUDE[0]) == 2                                        # "default" is Opus
    up = router.step_up(StepAssignment(agent_id="a", agent_name="A", model="sonnet", model_label="", reason="",
                                       manual=False), [AgentStatus(id="a", name="A", state="ready", models=REAL_CLAUDE)])
    assert up.model == "opus"


def test_gemini_sizes_from_antigravity_names():
    """Antigravity's Gemini names: Flash < Hydrogen < Argon < Carbon (the real ids from `agy models`)."""
    def size(model_id, label):
        return router.size_of(ModelOption(id=model_id, label=label))
    assert size("gemini-3.8-flash", "Gemini 3.8 Flash") == 0
    assert size("gemini-4-hydrogen", "Gemini 4 Hydrogen") == 1
    assert size("gemini-4-argon", "Gemini 4 Argon") == 2
    assert size("gemini-4-carbon", "Gemini 4 Carbon") == 3
    assert size("claude-opus-4-6-thinking", "Claude Opus 4.6 (Thinking)") == 2


# ---------- one session instead of two: keeping the previous step's model, and merging steps ----------

def routed(*steps, mode="balanced", agents=None):
    p = planner.build_plan(list(steps), proportional=mode != "best")
    router.route(p, agents or [claude()], mode)
    return p


def test_an_easy_follow_up_step_keeps_the_previous_model_so_its_session_continues():
    p = routed(step("s1", "medium", files=["a.py"]), step("s2", "easy", files=["b.py"], deps=["s1"]))
    assert models(p)["s1"] == "sonnet" and models(p)["s2"] == "sonnet"     # not Haiku: Haiku would be a cold start
    assert "session continues" in p.steps[1].assignment.reason or "no new start-up cost" in p.steps[1].assignment.reason


def test_the_model_is_kept_only_one_size_up_never_two():
    p = routed(step("s1", "hard", files=["a.py"]), step("s2", "easy", files=["b.py"], deps=["s1"]))
    assert models(p)["s1"] == "opus" and models(p)["s2"] == "haiku"        # Opus for an easy step would be wasteful


def test_a_harder_follow_up_step_is_never_given_a_smaller_model():
    p = routed(step("s1", "easy", files=["a.py"]), step("s2", "medium", files=["b.py"], deps=["s1"]))
    assert models(p) == {"s1": "haiku", "s2": "sonnet", "review": models(p)["review"]}


def test_best_mode_and_reviews_never_reuse_the_previous_model():
    p = routed(step("s1", "medium", files=["a.py"]), step("s2", "easy", files=["b.py"], deps=["s1"]), mode="best")
    assert models(p)["s2"] != "x" and "continues" not in p.steps[1].assignment.reason
    review = next(s for s in p.steps if s.type == "review")
    assert "start-up cost" not in review.assignment.reason


def test_an_agent_near_its_limit_is_not_kept_for_the_sake_of_a_session():
    p = routed(step("s1", "medium", files=["a.py"]), step("s2", "easy", files=["b.py"], deps=["s1"]),
               agents=[claude(used=95), codex()])
    assert p.steps[1].assignment.agent_id == "codex"


def test_small_steps_that_could_run_in_parallel_run_one_after_the_other():
    p = planner.build_plan([step("s1", "easy", files=["a.py"]), step("s2", "easy", files=["b.py"])], proportional=True)
    assert p.waves[:2] == [["s1"], ["s2"]]
    assert any("both are small" in note for note in p.notes)


def test_big_steps_still_run_in_parallel():
    p = planner.build_plan([step("s1", "hard", files=["a.py"]), step("s2", "easy", files=["b.py"])], proportional=True)
    assert p.waves[0] == ["s1", "s2"]
    many = [f"f{i}.py" for i in range(5)]
    p = planner.build_plan([step("s1", "easy", files=many), step("s2", "easy", files=["b.py"])], proportional=True)
    assert p.waves[0] == ["s1", "s2"]
    p = planner.build_plan([step("s1", "easy", files=["a.py"]), step("s2", "easy", files=["b.py"])])   # Best mode
    assert p.waves[0] == ["s1", "s2"]


def test_merging_steps_with_the_same_model_into_one_session():
    p = routed(step("s1", "medium", files=["a.py"]), step("s2", "medium", files=["b.py"], deps=["s1"]),
               step("s3", "easy", files=["c.py"], deps=["s2"]))
    notes = planner.merge_same_agent(p)
    work = [s for s in p.steps if s.type != "review"]
    assert len(work) == 1 and len(notes) == 2 and p.single
    merged = work[0]
    assert merged.title == "s1 + s2 + s3" and merged.files == ["a.py", "b.py", "c.py"]
    assert merged.brief.count("Then, in the same session") == 2 and merged.difficulty == "medium"
    review = next(s for s in p.steps if s.type == "review")
    assert review.depends_on == ["s1"] and review.files == ["a.py", "b.py", "c.py"]
    assert p.waves == [["s1"], ["review"]]


def test_steps_are_not_merged_when_it_would_hurt():
    # different models
    p = routed(step("s1", "hard", files=["a.py"]), step("s2", "easy", files=["b.py"], deps=["s1"]))
    assert planner.merge_same_agent(p) == []
    # a hard step keeps its own session, even for the same model
    p = routed(step("s1", "hard", files=["a.py"]), step("s2", "hard", files=["b.py"], deps=["s1"]))
    assert planner.merge_same_agent(p) == []
    # two check commands: each must keep its own step
    a, b = step("s1", "medium", files=["a.py"]), step("s2", "medium", files=["b.py"], deps=["s1"])
    a.check, b.check = "pytest a", "pytest b"
    assert planner.merge_same_agent(routed(a, b)) == []
    # too many files together
    p = routed(step("s1", "medium", files=["a1", "a2", "a3", "a4"]), step("s2", "medium", files=["b1", "b2", "b3"], deps=["s1"]))
    assert planner.merge_same_agent(p) == []
    # two steps wait for the first one: it is not a plain chain (parallel steps keep their own sessions)
    p = planner.build_plan([step("s1", "medium", files=["a.py"]), step("s2", "medium", files=["b.py"], deps=["s1"]),
                            step("s3", "medium", files=["c.py"], deps=["s1"])])
    router.route(p, [claude()], "balanced")
    assert p.waves[1] == ["s2", "s3"] and planner.merge_same_agent(p) == []
    assert len([s for s in p.steps if s.type != "review"]) == 3


def test_a_step_the_user_picked_an_agent_for_is_never_merged():
    a, b = step("s1", "medium", files=["a.py"]), step("s2", "medium", files=["b.py"], deps=["s1"])
    p = planner.build_plan([a, b], proportional=True)
    router.route(p, [claude()], "balanced")
    p.steps[1].assignment = p.steps[1].assignment.model_copy(update={"manual": True})
    assert planner.merge_same_agent(p) == []


def test_one_check_command_survives_a_merge():
    a, b = step("s1", "medium", files=["a.py"]), step("s2", "medium", files=["b.py"], deps=["s1"])
    b.check = "pytest b.py -q"
    p = routed(a, b)
    planner.merge_same_agent(p)
    assert p.steps[0].check == "pytest b.py -q"
