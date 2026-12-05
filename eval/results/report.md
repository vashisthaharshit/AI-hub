# AI-Hub evaluation report

87 trials on 8 shopkit tasks · made 05 Dec 2026 22:13

> **31 trial(s) left out, so they do not count for or against anyone: 1 because graded by an early version of the callers_updated check that wrongly flagged a test asserting JsonStore() raises; the check was fixed and the trial re-run (memory-store / AI-Hub Brain · Claude Code) | 2 because the agent hung after finishing the work, so the run hit the time limit (validation / Claude Code alone; coupons / AI-Hub Brain + free models · Codex) | 28 because the agent ran out of usage during the trial (You've hit your 5-hour limit · resets 7:20pm (Asia/Kolkata)) (cancel-stock / AI-Hub Brain + free models · Claude Code; order-history / AI-Hub Brain + free models · Claude Code; memory-store / AI-Hub Brain + free models · Claude Code; validation / AI-Hub Brain + free models · Claude Code; and 24 more). Run them again.**

## Did AI-Hub's Brain meet its aim?

### Brain vs Claude Code alone (10 vs 21 trials) — early signal, run more trials

| Aim | Result | Numbers |
|---|---|---|
| Gets tasks done at least as often as the agent alone | ✅ met | Brain 100% (10/10) vs alone 100% (21/21); average check score 100% vs 100% |
| Does better on hard, multi-part tasks (its reason to exist) | ➖ tie | hard tasks: Brain 100% / score 100% vs alone 100% / score 100% |
| Costs less per finished task | ❌ not met | $0.3022 vs $0.2144 per success (1.41x) |
| Works hands-off and safely (beginner friendly) | ✅ met | needed you 0%, broke existing tests 0%, touched unrelated files 0% |
| Not much slower (median time) | ❌ not met | 1.9 vs 0.7 min (2.7x) |

### Brain + free models vs Claude Code alone (26 vs 21 trials)

| Aim | Result | Numbers |
|---|---|---|
| Free models really did the small jobs (planning, triage) | ✅ met | 28 answered by free models, 1 failed and fell back to your agent, over 26 trials |
| Gets tasks done at least as often as the agent alone | ❌ not met | Brain 96% (25/26) vs alone 100% (21/21); average check score 97% vs 100% |
| Does better on hard, multi-part tasks (its reason to exist) | ➖ tie | hard tasks: Brain 100% / score 100% vs alone 100% / score 100% |
| Costs less per finished task | — no data | Claude Code does not report cost or tokens |
| Works hands-off and safely (beginner friendly) | ✅ met | needed you 4%, broke existing tests 0%, touched unrelated files 0% |
| Not much slower (median time) | ❌ not met | 1.8 vs 0.7 min (2.5x) |

### Brain + free models vs Codex alone (14 vs 16 trials) — early signal, run more trials

| Aim | Result | Numbers |
|---|---|---|
| Free models really did the small jobs (planning, triage) | ✅ met | 14 answered by free models, 2 failed and fell back to your agent, over 14 trials |
| Gets tasks done at least as often as the agent alone | ✅ met | Brain 93% (13/14) vs alone 75% (12/16); average check score 93% vs 97% |
| Does better on hard, multi-part tasks (its reason to exist) | ✅ met | hard tasks: Brain 80% / score 80% vs alone 33% / score 92% |
| Costs less per finished task | — no data | Codex does not report cost or tokens |
| Works hands-off and safely (beginner friendly) | ✅ met | needed you 7%, broke existing tests 0%, touched unrelated files 0% |
| Not much slower (median time) | ❌ not met | 4.2 vs 1.4 min (3.1x) |

## Overall

| System | Trials | Fully solved (95% range) | Check score | Median min | Cost / success | Tokens / success | Agent calls | Free-model answers | Needed you | Broke tests | Off-scope edits |
|---|---|---|---|---|---|---|---|---|---|---|---|
| AI-Hub Brain + free models · Claude Code | 26 | 96% (81%–99%) | 97% | 1.8 | n/a | n/a | 2.2 | 28 ok / 1 failed | 4% | 0% | 0% |
| AI-Hub Brain + free models · Codex | 14 | 93% (69%–99%) | 93% | 4.2 | n/a | n/a | 2.3 | 14 ok / 2 failed | 7% | 0% | 0% |
| AI-Hub Brain · Claude Code | 10 | 100% (72%–100%) | 100% | 1.9 | $0.3022 | 414,423 | 3.1 | – | 0% | 0% | 0% |
| Claude Code alone | 21 | 100% (85%–100%) | 100% | 0.7 | $0.2144 | 269,948 | 1.0 | – | 0% | 0% | 0% |
| Codex alone | 16 | 75% (51%–90%) | 97% | 1.4 | n/a | 248,760 | 1.0 | – | 0% | 25% | 0% |

## Fully solved by difficulty

| System | easy | medium | hard |
|---|---|---|---|
| AI-Hub Brain + free models · Claude Code | 100% (4) | 92% (13) | 100% (9) |
| AI-Hub Brain + free models · Codex | 100% (2) | 100% (7) | 80% (5) |
| AI-Hub Brain · Claude Code | 100% (2) | 100% (5) | 100% (3) |
| Claude Code alone | 100% (3) | 100% (10) | 100% (8) |
| Codex alone | 100% (2) | 100% (8) | 33% (6) |

## Check score by task

| Task | Difficulty | AI-Hub Brain + free models · Claude Code | AI-Hub Brain + free models · Codex | AI-Hub Brain · Claude Code | Claude Code alone | Codex alone |
|---|---|---|---|---|---|---|
| bulk-discount | easy | 100% | 100% | 100% | 100% | 100% |
| cancel-stock | medium | 72% | 100% | 100% | 100% | 100% |
| coupons | medium | 100% | 100% | 100% | 100% | 100% |
| order-history | hard | 100% | 100% | 100% | 100% | 88% |
| memory-store | hard | 100% | 100% | 100% | 100% | 100% |
| validation | medium | 100% | 100% | 100% | 100% | 100% |
| wishlist | hard | 100% | 50% | 100% | 100% | 89% |
| search | medium | 100% | 100% | 100% | 100% | 100% |

## Average cost per task (USD, trials that reported a cost)

| Task | Difficulty | AI-Hub Brain + free models · Claude Code | AI-Hub Brain + free models · Codex | AI-Hub Brain · Claude Code | Claude Code alone | Codex alone |
|---|---|---|---|---|---|---|
| bulk-discount | easy | $0.122 (4) | — | $0.075 (2) | $0.150 (3) | — |
| cancel-stock | medium | $0.274 (2) | — | $0.067 (1) | $0.193 (3) | — |
| coupons | medium | $0.349 (3) | — | $0.430 (1) | $0.313 (2) | — |
| order-history | hard | $0.388 (3) | — | $0.479 (1) | $0.261 (2) | — |
| memory-store | hard | $0.250 (3) | — | $0.310 (1) | $0.174 (4) | — |
| validation | medium | $0.348 (3) | — | $0.410 (2) | $0.240 (2) | — |
| wishlist | hard | $0.535 (3) | — | $0.433 (1) | $0.306 (2) | — |
| search | medium | $0.237 (4) | — | $0.332 (1) | $0.180 (3) | — |

## How to read this

- **Fully solved**: every hidden check passes, the project's own tests still pass, and no file outside the task was changed.
- **Check score**: share of hidden checks passed (partial credit). 60 checks across 8 tasks.
- **95% range**: with few trials, rates are uncertain; overlapping ranges mean the difference may be luck.
- **Cost / success**: everything spent (failed trials too) divided by solved tasks. Only shown when every trial reported a cost.
- **Needed you**: the run stopped to ask a question or waited on a blocked step (for by-hand tools: you had to fix something).
