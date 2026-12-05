# AI-Hub evaluation suite

Does AI-Hub's **Brain** do what it promises? This suite answers with numbers, on the same tasks for every
tool: Brain, Manual, an agent used alone (Claude Code, Codex, Antigravity), and Claude or ChatGPT used by hand.

## What it checks (AI-Hub's aims)

| Aim | Measured by |
|---|---|
| Gets real tasks done | **Fully solved %**: all hidden checks pass, the project's own tests still pass, no unrelated files changed |
| Better than one agent on big, multi-part work | Fully solved % and check score on the **hard** tasks |
| Fewer tokens / less money | **Cost per solved task** (failed attempts count too), tokens per solved task |
| Beginner friendly, hands-off | **Needed you %** (stopped for a question or a blocked step), broke tests %, off-scope edits % |
| Not much slower | Median minutes per task |

`report.py` turns these into **met / not met** verdicts for Brain vs the same agent alone.

## The tasks

Every run starts from the same small shop project (`fixture/`, Python backend + JavaScript frontend).
The agents never see `hidden/` (the checks) or `solutions/` (reference answers).

| Task | Level | Kind | Areas | Checks |
|---|---|---|---|---|
| bulk-discount | easy | bug fix | backend | 5 |
| cancel-stock | medium | diagnosis from support tickets | backend | 6 |
| coupons | medium | feature across 4 files | backend | 9 |
| validation | medium | cross-cutting | API + frontend | 8 |
| search | medium | feature from customer complaints | backend | 7 |
| order-history | hard | full-stack feature | backend + API + frontend | 8 |
| memory-store | hard | refactor | backend + tests | 8 |
| wishlist | hard | large multi-part feature | backend + API + CLI + frontend | 9 |

60 checks in total, so partial work earns partial credit ("check score").

## Step 1: check the suite itself (1 minute)

```
python eval/selftest.py
```

You should see `ALL GOOD`: on the starting project every task fails, and with the reference solution every check passes.

## Step 2: automatic runs (Brain vs Manual vs agent alone)

Use AI-Hub's own Python, from the AI-Hub folder:

```
backend\.venv\Scripts\python eval\run_eval.py --agent claude-code --mode brain --mode standalone
```

That is 16 trials (8 tasks × 2 modes) and takes roughly 30–90 minutes. Then go bigger:

```
backend\.venv\Scripts\python eval\run_eval.py --agent claude-code --repeat 3          # all 3 modes, 72 trials
backend\.venv\Scripts\python eval\run_eval.py --agent codex --agent antigravity --mode brain --mode standalone
backend\.venv\Scripts\python eval\run_eval.py --agent claude-code --task wishlist --task order-history   # just the hard ones
```

Useful options: `--model`, `--effort` (the same model for every mode makes it fair), `--timeout` (seconds per trial, default 900).

Notes:
- Results go to `eval/results/<agent>-<time>.jsonl`, one line per trial.
- Work happens in `~/aihub-eval` (outside any git repo, so Codex's sandbox can write there).
- **Free models:** by default Brain's small jobs (planning, triage) use the free models you set up in AI-Hub
  (Settings > Free models), exactly like the real app. The run copies your settings and reads your keys from the
  keychain, and stops with a message if free models aren't ready. Free answers cost nothing, so Brain makes one
  agent call fewer. The report shows them as **Brain + free models**, separate from plain Brain.
- For the baseline, where Brain pays its own agent for planning, add `--no-free-models`. Running both gives a fair
  comparison of what the free models save.
- Claude Code reports a cost in USD (what the API would charge) even on a subscription. Codex reports tokens. Antigravity reports neither.

## Step 3: the same tasks in Claude or ChatGPT, by hand

1. Make a fresh copy for one task. This also starts the clock:
   ```
   python eval/grade.py prepare --task wishlist --tool chatgpt
   ```
   It prints a folder, a prompt file, and a zip to upload.
2. In ChatGPT (or claude.ai, or any tool) paste the prompt as your first message and attach the zip.
3. Put the code it gives you into the folder **exactly as given**.
4. If tests fail or something is missing, you may tell the tool. **Each time you help counts as one fix**:
   pasting an error, pointing out a bug, or editing code yourself.
5. Grade it. This stops the clock:
   ```
   python eval/grade.py grade --folder "C:\Users\DELL\aihub-eval\manual\chatgpt-wishlist-1" --messages 3 --fixes 1
   ```
   Add `--cost-usd` or `--tokens` if the tool shows them, and `--minutes` if you took a break.

`python eval/grade.py tasks` lists the task names.

## Step 4: the report

```
python eval/report.py
```

This writes `eval/results/report.md` (paste into a README or post) and `eval/results/report.html` (open in a browser).
To include your older benchmark files: `python eval/report.py --extra backend/bench-claude.jsonl`.

## Reading the numbers honestly

- With few trials, rates jump around. The report shows a **95% range** for "fully solved". If two ranges overlap
  a lot, the difference may be luck. The verdicts say "early signal" below 16 trials per side.
- One small Python + JavaScript project can't speak for every codebase. Treat it as a fair, repeatable comparison,
  not a universal ranking.
- For the by-hand tools, minutes include your own copy-paste time. That is a real cost, but it is a different
  kind of time than an agent working alone.

## Adding a task

1. Add it to `tasks.json`: prompt, allowed paths, difficulty.
2. Add checks in `hidden/checks.py` with `@check("task", "name")`.
3. Add a reference answer in `solutions/<task>/` (only the files that change).
4. Run `python eval/selftest.py <task>` until it says OK.
