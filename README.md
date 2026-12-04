<div align="center">

# 🧠 AI-Hub

### One home for your AI coding agents, with a brain on top.

Run **Claude Code**, **Codex** and **Antigravity** on your own products from one clean interface.
Chat with one agent yourself, or describe a bigger job and let the **Brain** plan it and pick the right agent and model for every step.

<p>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black">
  <img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-UI-3178C6?logo=typescript&logoColor=white">
  <img alt="Platforms" src="https://img.shields.io/badge/Windows%20%7C%20macOS%20%7C%20Linux-local-555">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-green">
</p>

<a href="#-quick-start"><b>Quick start</b></a> ·
<a href="#-features"><b>Features</b></a> ·
<a href="#-the-brain"><b>The Brain</b></a> ·
<a href="#-how-it-works"><b>How it works</b></a> ·
<a href="#-roadmap"><b>Roadmap</b></a>

<br>

<img src="docs/images/home.png" alt="AI-Hub home: pick a workspace; the Brain plans the work and Claude Code, Codex and Antigravity do it" width="900">

</div>

---

## ✨ Why AI-Hub?

You probably use more than one coding agent. Each is good at different things, and none of them tells you
**which one to use for a job, what it will cost, or whether its work actually passes your tests.**

AI-Hub runs the agents **you're already signed in to**, on **your** machine. It needs no API key and resells nothing.
On top of that sits the **Brain**: describe what you want, and it decides whether the job is small enough for one
agent or should be split into steps, then picks an agent, model and effort for each step, cheap where that's
enough and strong where it matters.

## 🚀 Features

<table>
<tr>
<td width="50%" valign="top">

### 🗂️ Workspaces
- One **workspace per product** (one repo folder); pick it on the home screen and everything inside works there
- All of a product's chats in one place, **Manual and Brain kept apart**
- Each workspace has its own color and **test command**
- **No Git needed:** for a plain folder AI-Hub keeps local save points itself and puts kept work straight into it

</td>
<td width="50%" valign="top">

### 🧠 The Brain
- **Triage first:** small jobs go straight to one agent, so no tokens are spent on planning
- Bigger jobs become a **plan of 2–5 steps**; steps that touch different files can run **at the same time**
- **Asks 1–2 questions** when a request is vague
- Picks an **agent, model and effort for every step** (Cheapest / Balanced / Best), with the reason shown
- **Free models first:** triage, planning, handoffs and app guides can run on free models (Groq, OpenRouter, Cerebras,
  Google AI Studio, NVIDIA, Mistral or your own Ollama), with your own free keys

</td>
</tr>
<tr>
<td valign="top">

### 🤖 Manual mode
- Chat with **Claude Code**, **Codex** or **Antigravity**, with your **real model list** and **effort levels**
- **Switch model or agent mid-task**; the new agent gets a **handoff** summary
- **Plan, usage limits and credits** for each agent

</td>
<td valign="top">

### 🧩 Apps
- Connect a **GitHub repo made for AI agents** (a job search helper, a trading assistant…) and use it through **buttons and simple forms**
- AI-Hub checks and installs the tools it needs, asks for its keys, and **always asks before money moves**
- **Update** an app with a backup first
- Run its commands with **any of your agents**: Antigravity uses Codex-style skills (`.agents/skills`) directly, other commands are passed along as instructions

</td>
</tr>
<tr>
<td valign="top">

### 🛡️ Safe by design
- Every run gets its **own git worktree and branch**; your folder and `main` are never touched
- **Ask me before each change** (supervised mode)
- **Keep** or **Discard** with one click
- The server only listens on `127.0.0.1`; your keys stay in the **OS keychain**

</td>
<td valign="top">

### 📊 Every run, measured
- Live activity: messages, tool calls, results
- **Cost, time and tokens** per turn
- After each turn AI-Hub runs **your test command** and counts **lines changed**
- Side-by-side **diff viewer** (VS Code's Monaco)

</td>
</tr>
</table>

<div align="center">
<img src="docs/images/brain-plan.png" alt="A Brain plan: steps that run together, each with its agent, model and reason" width="49%">
<img src="docs/images/new-task.png" alt="Manual mode: pick an agent and describe the job" width="49%">
</div>

## ⚡ Quick start

### 1. What you need

| | |
|---|---|
| 🐍 **Python 3.10+** | `python --version` |
| 🟢 **Node.js 20+** | `node --version` |
| 🌿 **git** | `git --version` |
| 🤖 **At least one agent, signed in** | [Claude Code](https://code.claude.com/docs) (`claude auth login`) and/or [Codex CLI](https://github.com/openai/codex) (`codex login`) and/or [Antigravity CLI](https://antigravity.google/product/antigravity-cli) (run `agy` once to sign in) |

### 2. Install (once)

```bash
git clone https://github.com/vashisthaharshit/AI-hub.git
cd AI-hub

# Backend
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows (PowerShell: .\.venv\Scripts\Activate.ps1)
# source .venv/bin/activate     # macOS / Linux
pip install -e .

# UI
cd ../frontend
npm install
npm run build
```

### 3. Run

```bash
cd backend
aihub
```

Your browser opens at **http://127.0.0.1:8000**. 🎉

### 4. Your first task

1. **Create a workspace:** click **New workspace** and choose your product's folder. It doesn't need to use Git:
   AI-Hub can set up **local save points** for you (a hidden `.git` folder; nothing is uploaded), and then **Keep**
   puts an agent's changes straight into your folder.
2. **Ask for something:**
   - **Manual:** pick an agent, describe the change, click **Start chat**.
   - **Brain:** describe the job. Small jobs run with one agent; bigger ones get a plan you can review and edit.
3. **Review and keep:** agents work on a copy. Check the changes and test results, then click **Keep** or **Discard**.

> [!TIP]
> Want to try it safely? Make a throwaway folder with a file in it and use it as your first workspace
> (tick **Set it up for me**). Your agents' status is in the top bar: click it to test the connection or re-check usage.

Options: `aihub --port 8100` · `aihub --no-browser`

## 🧠 The Brain

```mermaid
flowchart LR
    R["📝 Your request"] --> T{"Triage<br/>small or big?"}
    T -- small --> D["One agent<br/>(small model for small jobs)"]
    T -- vague --> Q["1–2 questions"] --> P
    T -- big --> P["📋 Plan<br/>2–5 steps"]
    P --> RT["🧭 Router<br/>agent + model + effort per step"]
    RT --> RUN["▶️ Run<br/>steps, parallel where safe"]
    RUN --> CK{"✅ Check"}
    CK -- fails --> UP["Retry with the failure details<br/>and escalate if warranted"] --> CK
    CK -- passes --> MG["🔀 Merge + tests<br/>+ review"]
    MG --> K["👀 You: Keep or Discard"]
```

- **Triage** uses simple rules first (free and instant), including focused fixes that ask for a regression test. Only when the rules aren't sure does it ask the cheapest
  model available. When still unsure it runs the job directly: you can always click **Plan it instead**.
- **The planner** is a cheap model that reads a short summary of your repo made by code, not the whole repo,
  plus facts from the **code graph** about the code your request touches (real paths, sizes, who depends on
  what, which tests exist). AI-Hub then checks the plan itself: steps that run at the same time never touch the
  same files, a wrong file path is corrected, a step that touches many or widely used files can't stay "easy",
  and every step says how to check it worked (often with a **check command** AI-Hub runs). A focused, small
  step with a required check can run on its own in Balanced or Cheapest mode. Other plans get a final **review**.
- **The router** chooses for each step, with the reason shown:

  | | Easy step | Medium step | Hard step |
  |---|---|---|---|
  | **Cheapest** | small model | small model | medium model |
  | **Balanced** (default) | small model | medium model | strong model |
  | **Best** | medium model | strong model | strongest model, high effort |

  It avoids agents that are close to their usage limit, spreads parallel steps across your agents, and
  gives the review to a different agent from the one that wrote the code. You can change any choice.

**Running a plan.** Everything happens on a copy (branch `aihub/brain-<task>`); your folder isn't touched.
Steps that run at the same time each get their own copy and are merged afterwards; if two changed the same lines,
an agent combines them. A step is checked when it finishes: no error, not blocked, the tests pass (if they passed
before the plan), something actually changed, the code compiles, no tests were deleted or skipped, and its check
command (if it has one) passes. Each passed step shows how it was checked: **verified** (its check passed, or the
tests passed with new tests), **tests passed**, or **agent's word only**. A specific check failure gets one focused retry in the same session.
Other first failures can get a stronger model. After that the Brain asks whether to try again,
skip, or stop. With **Approve each step** it pauses before every step so you can change the brief.
When everything is done you see all the changes and the test result, then **Keep** (the branch stays; merge it with
`git merge aihub/brain-<task>`) or **Discard**.

**Project memory.** Agents leave short notes (decisions, gotchas, where things are). Later steps get the relevant
notes in their brief, and can call tools instead of exploring the repo again: **related** (the files, routes,
frontend callers and tests connected to a feature, from the code graph), **impact** (what depends on a file),
**tests for** a file, **find code** (where a function is defined, used and called) and **search notes**. The code
graph is built by code, not AI (imports, calls, API routes, frontend → backend requests, tests) and re-reads only
changed files. Notes from kept tasks stay for future tasks, marked
"maybe outdated" when their files change. See and delete them in **Workspace settings**.

**Learning.** Every step's result is saved. When a smaller model reliably passes a kind of step, the router uses
it (cheaper); when a model keeps failing one, it picks a bigger one. Only passes with real evidence count (a check
command or the tests passed), so it doesn't learn from steps nobody checked. See it in **Settings → Brain: what it learned**.

**Acceptance and budgets.** In Brain and Manual, add a list of requirements and an optional acceptance command.
A configured command must pass before you can keep the work. For a regression check, supply a command that
returns exit code 1 on the starting commit and 0 after the fix. The task view records both results. Both
let you cap invocations, total elapsed time from the first invocation or plan start, and reported USD. The USD
limit is checked between invocations, so an individual call can go over it. If prices are missing, set an
invocation limit. Stop a plan before editing its budget. Usage is shown by phase where the provider reports it.

**Repeatable benchmarks.** Run `backend/scripts/benchmark_workflows.py` from Python 3.11+ with
`--agent claude-code --model haiku --repeat 3`. Trial repos go to a temp folder by default; if you pass `--scratch`,
keep it outside any git repo (Codex's sandbox may not write inside one). Each trial has 300 seconds by default
(`--timeout`); a row with `timed_out_after_work` did the work but needs a longer limit, and `no_changes` plus the
per-call `trace` show why an agent changed nothing. Repeated runs vary order
using the same seed. The JSONL summary includes cost per successful task when every trial reports a cost.
Use `--repo <local-repo> --manifest <cases.json>` to benchmark your own committed project. The manifest contains
`test_command` and `tasks`. Each named task defines `prompt`, `allowed_paths`, and `checks` as a list of argv arrays.
For example, one check is `["python", "-m", "pytest", "tests/test_cart.py", "-q"]`. Paths ending in `/` allow
changes under that directory. Each trial clones the same starting commit into a temporary folder.

Runs started by a Brain task stay in Brain; **Move to Manual** brings one over to keep chatting with it there.

**Agent activity.** On a running task, **Show agent activity** lists each wave and which agent and model is on each
step right now (running, checking, waiting for you, merged), plus any fix-up runs.

**Code map.** The **Code map** button in the top bar draws the code graph of the workspace: files, functions,
API routes and tests, grouped by folder, with their links (imports, calls, route handlers, pages that call a route,
tests). Search for anything, click a node to see what it's connected to. It's the same graph the planner and the
agents' memory tools use, built by code with no AI call.

## 🔍 How it works

```mermaid
flowchart LR
    UI["🖥️ React UI<br/>(your browser)"] <-- "HTTP + WebSocket<br/>127.0.0.1 only" --> API["⚙️ AI-Hub backend<br/>(FastAPI)"]
    API --> BR["🧠 Brain<br/>triage, planner, router"]
    API --> RM["Run manager"]
    BR --> RM
    RM --> AD["Agent adapters"]
    AD --> CC["Claude Code<br/>claude -p --output-format stream-json"]
    AD --> CX["Codex<br/>codex exec --json"]
    AD --> AG["Antigravity<br/>agy -p --output-format stream-json"]
    RM --> WT["🌿 git worktree<br/>per run"]
    RM --> DB[("🗄️ SQLite<br/>workspaces, runs, every event")]
    RM --> CK["✅ Checks<br/>tests, lines changed"]
```

1. **You start a task** in a workspace. AI-Hub creates a branch `aihub/run-<id>` in a separate worktree.
2. **The agent runs headless** inside it. Each agent's output is turned into one shared event format.
3. **Every event is saved** and **streamed live** to the UI.
4. **After each turn**, AI-Hub measures the result itself: files and lines changed, and your test command.
5. **You decide:** follow up, switch model or agent, keep the work, or discard it.

<details>
<summary><b>🔁 What happens when you switch agents?</b></summary>

<br>

A Claude session can't be opened by Codex, so AI-Hub carries over what can be carried:

- **The files**: the new agent works in the same worktree, so every change is already there.
- **The context**: a *handoff* built from AI-Hub's event log: the original task, what each turn did,
  tools used, files touched, test results, the current changes, and then your new message.

The handoff is written by a plain **template** (free, instant) or by a **summary model** you choose in Settings.
If the summary model fails, the template is used, so a switch never gets stuck.

</details>

<details>
<summary><b>💸 Does the Brain cost a lot of tokens?</b></summary>

<br>

No. Small jobs skip planning entirely. A plan is one call to the cheapest model you have (about 2–5k tokens),
and the triage check, when needed, is about 200. Turn on **free models** in Settings and planning doesn't use your
Claude or Codex limits at all.

</details>

<details>
<summary><b>🆓 How do free models work?</b></summary>

<br>

AI-Hub's small jobs (handoff summaries, the Brain's triage check and planner, app guides) don't need Claude or Codex.
In **Settings → Free models** you connect free providers with **your own free-tier keys** (Groq, OpenRouter,
Cerebras, Google AI Studio, NVIDIA NIM, Mistral) or **your own server** (Ollama, LM Studio, any OpenAI-compatible URL),
pick models in the model picker and put them in order. For every small job AI-Hub then:

1. tries your free models **top to bottom**,
2. **skips** one that is resting after a rate limit, can't fit the text, or answers in the wrong shape
   (it reads each provider's rate-limit headers, so it knows when a model is free again),
3. and if they all fail, uses the **summary model / your own agent**, so a job never gets stuck.

Each job can be switched off, and so can the fallback. Free tiers have daily limits and some providers may use
free-tier prompts for training (Settings says which), so keep sensitive code on your own server or a paid model.

</details>

<details>
<summary><b>🔐 Where do my API keys go?</b></summary>

<br>

Keys (your free-model keys like Groq or OpenRouter, or an app's keys) are stored in your **operating system's keychain**
(Windows Credential Manager, macOS Keychain, Linux Secret Service) via [`keyring`](https://pypi.org/project/keyring/),
never in AI-Hub's database, files or this repo, and the UI never shows them again. Each user uses **their own** key.

</details>

<details>
<summary><b>🖼️ More screenshots</b></summary>

<br>

**A run:** live activity, cost and tokens, test checks, follow-ups

<img src="docs/images/run.png" alt="A run in AI-Hub" width="800">

**Apps:** a GitHub repo used through buttons

<img src="docs/images/apps.png" alt="An app in AI-Hub with its commands as buttons" width="800">

**Switching agents** mid-run, with a handoff

<img src="docs/images/switch-agent.png" alt="Switching from Claude Code to Codex mid-run" width="800">

</details>

## 🤖 Supported agents

| Agent | Run | Follow-ups | Model + effort | Ask before changes | Usage shown |
|---|:-:|:-:|:-:|:-:|---|
| **Claude Code** | ✅ | ✅ | ✅ | ✅ | Plan, 5-hour and weekly windows |
| **Codex CLI** | ✅ | ✅ | ✅ | runs in its sandbox | Plan, usage %, credits |
| **Antigravity CLI** | ✅ | ✅ | ✅ | auto-approves inside its worktree, `--sandbox` | Not reported (agy shows quota only in its own `/usage` screen) |

Adding an agent = one adapter file in [`backend/aihub/agents/`](backend/aihub/agents). See [CONTRIBUTING.md](CONTRIBUTING.md).

## 🗺️ Roadmap

- [x] **Manual mode.** Run, watch, review, follow up, switch models and agents, ask before changes, checks
- [x] **Apps.** GitHub repos made for agents, used through buttons, with setup, money safety and updates
- [x] **Workspaces and a new interface.** One workspace per product
- [x] **Brain: plan.** Triage, clarifying questions, a checked and editable plan
- [x] **Brain: router.** Agent, model and effort per step (Cheapest / Balanced / Best)
- [x] **Brain: run the plan.** Steps one after another, with briefs, checks and "approve each step"
- [x] **Brain: parallel steps.** Separate worktrees, merge (conflicts fixed by an agent), a review step, then Keep or Discard
- [x] **Brain: retry by failure type.** A targeted check failure stays in the same session. Other failures can step up, then you decide
- [x] **Project memory.** Agents look things up (notes, where code lives) instead of re-exploring the repo
- [x] **Learning from history.** The router learns which model sizes pass which kinds of steps
- [x] **Antigravity CLI.** A third agent, in Manual and in the Brain (router sizes, project memory)
- [x] **Evidence and the code graph.** Steps checked by commands, not only the agent's word; a code graph for
  agents and the planner
- [x] **Free models.** Small jobs try free models first (your own keys or server), with limits and a fallback
- [ ] **A free coding agent.** OpenCode with free models for small steps, stepping up to a paid agent when checks fail
- [ ] **More agents.** OpenCode and other CLI agents
- [ ] **One-click installer.** No cloning or terminal needed

## 🧑‍💻 Development

```bash
cd backend && pip install -e ".[dev]" && pytest      # backend tests (no tokens used)
cd frontend && npm test && npm run typecheck          # UI tests and type check
cd frontend && npm run dev                            # UI with hot reload on :5173 (run `aihub --no-browser` too)
```

Project structure, design rules and how to add an agent: **[CONTRIBUTING.md](CONTRIBUTING.md)**.

## 🙏 Acknowledgements

Inspired by [T3 Code](https://github.com/pingdotgg/t3code). AI-Hub builds on the same idea (run the agents you
already have) and adds measurement, apps and a brain on top.

## 📄 License

[MIT](LICENSE) © Harshit Vashistha
