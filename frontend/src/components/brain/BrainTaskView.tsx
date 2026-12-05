// One Brain task: what triage decided, the planner's questions, and the plan.
// The plan is editable; AI-Hub checks every edit again (parallel steps never
// share files, a review step at the end) and the router picks an agent, model
// and effort for each step (you can change any of them). Running a plan is
// the next build step.

import { useEffect, useState } from "react";
import { api, errorText } from "../../api/client";
import type { AgentStatus, BrainTask, Difficulty, PlanStep, RunInfo, StepAssignment, StepType, Workspace } from "../../api/types";
import { AcceptanceStatus, BudgetFields, TaskUsage } from "../TaskControls";
import { isUsable } from "../../hooks/useAgents";
import { runTitle, timeAgo } from "../../lib/events";
import { agentColor, tint } from "../../lib/theme";
import { previewWaves } from "../../lib/planPreview";
import { StatusBadge } from "../StatusBadge";
import { ModelPicker } from "../ModelSelect";
import { MODES } from "./BrainNewTask";
import { ExecutionPanel } from "./ExecutionPanel";

const TYPES: StepType[] = ["explore", "build", "test", "fix", "review"];
const DIFFICULTIES: Difficulty[] = ["easy", "medium", "hard"];
const HOW: Record<BrainTask["triage"]["how"], string> = { rules: "by simple rules", ai: "by a quick AI check", user: "by you" };

interface Props {
  taskId: string;
  workspace: Workspace;
  agents: AgentStatus[];
  onChanged: () => void;
  onDeleted: () => void;
  onOpenRun: (runId: string) => void; // opens the run inside Brain
}

export function BrainTaskView({ taskId, workspace, agents, onChanged, onDeleted, onOpenRun }: Props) {
  const [task, setTask] = useState<BrainTask | null>(null);
  const [steps, setSteps] = useState<PlanStep[]>([]);
  const [dirty, setDirty] = useState(false);
  const [answers, setAnswers] = useState<string[]>([]);
  const [direct, setDirect] = useState<StepAssignment | null>(null); // who runs a small task (yours or AI-Hub's pick)
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [runs, setRuns] = useState<RunInfo[]>([]);
  const [runsVersion, setRunsVersion] = useState(0);
  const [openSteps, setOpenSteps] = useState<Record<string, boolean>>({});
  const [budgetDraft, setBudgetDraft] = useState<NonNullable<BrainTask["controls"]>["budget"] | null>(null);
  useEffect(() => setBudgetDraft(null), [taskId]);

  // Runs this task started. They stay here (not in Manual) unless moved.
  useEffect(() => {
    let active = true;
    const load = () => api.runs({ brainTaskId: taskId }).then((r) => active && setRuns(r)).catch(() => {});
    void load();
    const timer = setInterval(load, 5000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [taskId, runsVersion]);

  function show(t: BrainTask) {
    setTask(t);
    setSteps(t.plan?.steps.map((s) => ({ ...s, files: [...s.files], depends_on: [...s.depends_on] })) ?? []);
    setDirty(false);
    setAnswers(t.questions.map((_, i) => t.answers[i] ?? ""));
    setDirect(t.direct);
  }

  // While the plan runs, follow it (step states, what it needs from you).
  const execState = task?.execution?.state;
  useEffect(() => {
    if (execState !== "running" && execState !== "waiting") return;
    const timer = setInterval(() => {
      api.brainTask(taskId).then((t) => setTask(t)).catch(() => {});
    }, 2000);
    return () => clearInterval(timer);
  }, [taskId, execState]);

  useEffect(() => {
    api.brainTask(taskId).then(show).catch((e) => setError(errorText(e)));
  }, [taskId]);

  async function act(label: string, fn: () => Promise<BrainTask | void>) {
    setBusy(label);
    setError(null);
    try {
      const t = await fn();
      if (t) {
        show(t);
        onChanged();
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  if (!task) return <p className="p-10 text-sm text-zinc-500">{error ?? "Loading task..."}</p>;
  const plan = task.plan;
  // A plan that has started (and wasn't discarded) is shown live instead of editable.
  const executing = Boolean(task.execution && task.execution.state !== "discarded");

  function change(id: string, patch: Partial<PlanStep>) {
    setSteps((all) => all.map((s) => (s.id === id ? { ...s, ...patch } : s)));
    setDirty(true);
  }

  // The route map follows the plan as you edit it (the backend re-checks it on save).
  const liveWaves = dirty ? previewWaves(steps, task?.mode !== "best") : null;

  function addStep() {
    let n = steps.length + 1;
    while (steps.some((s) => s.id === `s${n}`)) n += 1;
    const step: PlanStep = { id: `s${n}`, title: "New step", type: "build", difficulty: "medium", files: [], depends_on: [], brief: "", done_when: "", check: null, assignment: null };
    const review = steps.findIndex((s) => s.type === "review");
    setSteps((all) => (review === -1 ? [...all, step] : [...all.slice(0, review), step, ...all.slice(review)]));
    setDirty(true);
  }

  function removeStep(id: string) {
    setSteps((all) => all.filter((s) => s.id !== id).map((s) => ({ ...s, depends_on: s.depends_on.filter((d) => d !== id) })));
    setDirty(true);
  }

  async function runDirectly() {
    // The router's pick (e.g. a small model for a small task), or the user's own.
    // Tasks made before the router existed have no pick yet: ask for one.
    const pick = direct ?? task!.direct ?? (await api.brainDirect(task!.id)).direct;
    if (!pick) throw new Error("No usable agent found. Install and sign in to Claude Code, Codex or Antigravity.");
    const run = await api.createRun({
      agent_id: pick.agent_id, repo_path: task!.repo_path, prompt: task!.request, test_command: task!.test_command,
      supervised: false, model: pick.model, effort: pick.effort,
      workspace_id: workspace.id, brain_task_id: task!.id,   // listed under this Brain task, not in Manual
    });
    setRunsVersion((v) => v + 1);
    onOpenRun(run.id);
  }

  const usableCount = agents.filter(isUsable).length;
  const runBlocked = dirty || plan?.problems.length || steps.some((s) => !s.assignment);
  const runHint = dirty
    ? "Save your changes first."
    : plan && plan.problems.length > 0
      ? "Fix the problems above first."
      : steps.some((s) => !s.assignment)
        ? "Some steps have no agent yet. Click Pick agents again."
        : task.approval === "each"
          ? "It pauses before every step so you can check it."
          : "Steps run on a copy of your repo. You review everything before keeping it.";

  function openStep(id: string) {
    setOpenSteps((o) => ({ ...o, [id]: true }));
    requestAnimationFrame(() => document.getElementById(`step-${id}`)?.scrollIntoView({ behavior: "smooth", block: "center" }));
  }

  return (
    <div className="bt-page">
      <header className="bt-head">
        <div className="bt-meta">
          <span className="repo-pill" title={task.repo_path}>
            <FolderIcon />
            <span className="truncate">{task.repo_path}</span>
          </span>
          <span className="size-pill" data-size={task.triage.size}>
            {task.triage.size === "small" ? "Small task" : "Bigger task"}
            <span className="text-zinc-500"> · decided {HOW[task.triage.how]}</span>
          </span>
          {task.state !== "direct" && !executing && (
            <button onClick={() => act("direct", () => api.brainDirect(task.id))} disabled={busy !== null} className="text-link">
              Just do it with one agent instead
            </button>
          )}
        </div>
        <h2 className="bt-title" title={task.request}>{headline(task.request)}</h2>
        {headline(task.request) !== task.request.trim() && (
          <details className="bt-request">
            <summary>Full request</summary>
            <p>{task.request.trim()}</p>
          </details>
        )}
        {task.triage.reasons.length > 0 && <p className="bt-reasons">{task.triage.reasons.join(". ")}</p>}
        <AcceptanceStatus controls={task.controls} result={task.execution?.acceptance} />
        <TaskUsage usage={task.usage} />
        {task.plan && !task.execution && task.controls?.budget.max_calls != null &&
          task.plan.steps.length + Object.values(task.usage ?? {}).reduce((total, row) => total + row.calls, 0)
            > task.controls.budget.max_calls && (
            <p className="my-2 text-xs text-amber-300">This plan needs more invocations than remain in the task budget.</p>
          )}
        {task.execution?.state !== "running" && task.execution?.state !== "waiting" && (
          <details className="my-2 rounded border border-zinc-800 p-3 text-xs" key={task.id}>
            <summary className="cursor-pointer">Edit budget</summary>
            <form className="mt-3 grid gap-2" onSubmit={(e) => {
              e.preventDefault();
              if (budgetDraft) void act("budget", () => api.editBrainTask(task.id, { budget: budgetDraft }));
            }}>
              <BudgetFields value={budgetDraft ?? task.controls?.budget ?? {}} onChange={setBudgetDraft} />
              <button type="submit" className="workspace-button justify-self-start" disabled={!budgetDraft || dirty || busy !== null}>Save budget</button>
            </form>
          </details>
        )}

        {!executing && (
          <div className="bt-controls">
            <Segmented
              label="Cost vs quality"
              value={task.mode}
              options={MODES.map((m) => ({ id: m.id, label: m.label, title: m.text }))}
              disabled={busy !== null}
              onChange={(v) => act("mode", () => api.editBrainTask(task.id, { mode: v as BrainTask["mode"] }))}
            />
            <Segmented
              label="When it runs"
              value={task.approval}
              options={[
                { id: "all", label: "Run all steps", title: "Stops only if something fails that it can't fix" },
                { id: "each", label: "Approve each step", title: "Pauses before every step so you can check or change it" },
              ]}
              disabled={busy !== null}
              onChange={(v) => act("approval", () => api.editBrainTask(task.id, { approval: v as "all" | "each" }))}
            />
          </div>
        )}
      </header>

      {/* a small task: one agent */}
      {task.state === "direct" && (
        <section className="exec-card" style={{ ["--accent" as string]: agentColor(direct?.agent_id) }}>
          <div>
            <h3 className="font-display text-xl font-bold tracking-tight">One agent can do this</h3>
            <p className="mt-1 text-sm text-zinc-400">Small enough to skip planning. Change who does it if you like.</p>
          </div>
          <AssignmentRow assignment={direct} agents={agents} onChange={(a) => setDirect(a ?? task.direct)} />
          <div className="flex flex-wrap items-center gap-2">
            <button onClick={() => act("direct-run", runDirectly)} disabled={busy !== null} className="run-button">
              {busy === "direct-run" ? "Starting..." : "Run it with one agent"}
            </button>
            <button onClick={() => act("plan", () => api.planBrainTask(task.id, {}))} disabled={busy !== null} className="workspace-button">
              {busy === "plan" ? <span className="thinking">Planning...</span> : "Plan it instead"}
            </button>
          </div>
        </section>
      )}

      {/* clarifying questions */}
      {task.state === "asking" && (
        <section className="exec-card">
          <div>
            <h3 className="font-display text-xl font-bold tracking-tight">A couple of questions first</h3>
            <p className="mt-1 text-sm text-zinc-400">Answers make a better plan. You can also skip them.</p>
          </div>
          {task.questions.map((q, i) => (
            <label key={i} className="field">
              <span>{q}</span>
              <input
                value={answers[i] ?? ""}
                onChange={(e) => setAnswers((a) => a.map((v, j) => (j === i ? e.target.value : v)))}
                className="field-input"
              />
            </label>
          ))}
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => act("plan", () => api.planBrainTask(task.id, { answers }))}
              disabled={busy !== null || answers.every((a) => !a.trim())}
              className="run-button"
            >
              {busy === "plan" ? "Planning..." : "Plan with these answers"}
            </button>
            <button onClick={() => act("plan", () => api.planBrainTask(task.id, { skip_questions: true }))} disabled={busy !== null} className="workspace-button">
              Skip, just plan it
            </button>
          </div>
        </section>
      )}

      {/* the plan, running or done */}
      {task.state === "planned" && plan && executing && (
        <ExecutionPanel
          task={task}
          agents={agents}
          onUpdate={(t) => {
            show(t);
            onChanged();
          }}
          onOpenRun={onOpenRun}
        />
      )}

      {/* the plan, before it runs: editable */}
      {task.state === "planned" && plan && !executing && (
        <section className="space-y-5">
          <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-1">
            <h3 className="bt-section-title">The plan</h3>
            <span className="text-xs text-zinc-500">
              {steps.length} step{steps.length === 1 ? "" : "s"}
              {plan.made_by && <> · written by {plan.made_by}</>}
            </span>
          </div>

          <ol className="guide" aria-label="How to use this plan">
            <li><span className="g-num">1</span><span><b>Check the steps</b>Click any step to change what the agent is told, or which agent and model does it.</span></li>
            <li><span className="g-num">2</span><span><b>Run the plan</b>Agents work on a copy of your repo. Your own folder isn't touched.</span></li>
            <li><span className="g-num">3</span><span><b>Keep or discard</b>At the end you see every change and the test result, then decide.</span></li>
          </ol>

          {plan.problems.length > 0 && <Notice tone="bad" items={plan.problems} />}
          {plan.single && <Notice tone="warn" items={["This plan has only one real step, so running it with one agent is cheaper."]} />}
          {plan.routing_notes.length > 0 && <Notice tone="warn" items={plan.routing_notes} />}
          {plan.notes.length > 0 && <Notice tone="info" items={plan.notes} />}

          {/* the route map: columns run left to right, cards in one column run at the same time */}
          {plan.waves.length > 0 && (
            <RouteMap
              waves={liveWaves ?? plan.waves}
              steps={steps}
              stale={dirty && !liveWaves}
              preview={dirty && Boolean(liveWaves)}
              onOpen={openStep}
            />
          )}
          {dirty && !liveWaves && (
            <p className="-mt-2 text-xs text-amber-300">Some steps wait for each other in a circle. Fix "Waits for" in the steps.</p>
          )}

          <p className="route-col-label">Step details · click a step to open and edit it</p>
          <div className="step-list">
            {steps.map((s, i) => (
              <StepCard
                key={s.id}
                number={i + 1}
                step={s}
                agents={agents}
                open={Boolean(openSteps[s.id])}
                onToggle={() => setOpenSteps((o) => ({ ...o, [s.id]: !o[s.id] }))}
                others={steps.filter((o) => o.id !== s.id && o.type !== "review")}
                onChange={(patch) => change(s.id, patch)}
                onRemove={s.type === "review" ? undefined : () => removeStep(s.id)}
              />
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button onClick={addStep} className="workspace-button">+ Add a step</button>
            <span className="mx-1 h-5 w-px bg-zinc-800" aria-hidden="true" />
            <button
              onClick={() => act("reroute", () => api.editBrainTask(task.id, { reroute: true }))}
              disabled={busy !== null || dirty || usableCount === 0}
              className="workspace-button"
              title="Let AI-Hub pick the agent and model for every step again (drops your own picks)"
            >
              {busy === "reroute" ? "Picking..." : "Pick agents again"}
            </button>
            <button onClick={() => act("plan", () => api.planBrainTask(task.id, {}))} disabled={busy !== null} className="workspace-button">
              {busy === "plan" ? <span className="thinking">Planning...</span> : "Write a new plan"}
            </button>
          </div>

          {task.execution?.state === "discarded" && task.execution.message && (
            <p className="text-xs text-zinc-500">{task.execution.message}</p>
          )}

          {/* always in reach: save or run */}
          <div className="run-bar" data-dirty={dirty}>
            <span className="min-w-0 flex-1 text-sm text-zinc-400">{runHint}</span>
            {dirty && (
              <>
                <button onClick={() => show(task)} className="text-link">Undo changes</button>
                <button
                  onClick={() => act("save", () => api.editBrainTask(task.id, { steps }))}
                  disabled={busy !== null}
                  className="run-button"
                >
                  {busy === "save" ? "Checking..." : "Save changes"}
                </button>
              </>
            )}
            {!dirty && (
              <button onClick={() => act("run", () => api.runBrainTask(task.id))} disabled={busy !== null || Boolean(runBlocked)} className="run-button">
                {busy === "run" ? "Starting..." : task.execution?.state === "discarded" ? "Run the plan again" : "Run the plan"}
              </button>
            )}
          </div>
        </section>
      )}

      {runs.length > 0 && (
        <section className="space-y-3">
          <div>
            <h3 className="bt-section-title">Runs from this task</h3>
            <p className="mt-1 text-xs text-zinc-500">They stay in Brain. Move one to Manual to keep chatting with it there.</p>
          </div>
          <ul className="run-rows">
            {runs.map((r) => (
              <li key={r.id} className="run-row" style={tint(agentColor(r.agent_id))}>
                <button className="min-w-0 flex-1 text-left" onClick={() => onOpenRun(r.id)}>
                  <span className="block truncate text-sm font-medium text-zinc-100">{runTitle(r)}</span>
                  <span className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-zinc-500">
                    <StatusBadge state={r.state} />
                    <span className="agent-chip" style={{ ["--dot" as string]: agentColor(r.agent_id) }}>
                      {agents.find((a) => a.id === r.agent_id)?.name ?? r.agent_id}
                    </span>
                    <span>{r.model ?? "default model"}</span>
                    <span>{timeAgo(r.created_at)}</span>
                    {r.origin === "manual" && <span className="text-emerald-300">also in Manual</span>}
                  </span>
                </button>
                {r.origin === "brain" && (
                  <button
                    onClick={() => act("move", async () => {
                      await api.moveToManual(r.id);
                      setRunsVersion((v) => v + 1);
                      onChanged();
                    })}
                    disabled={busy !== null}
                    className="text-link shrink-0"
                    title="Show this run in Manual too, to keep chatting with it there"
                  >
                    Move to Manual
                  </button>
                )}
                <button onClick={() => onOpenRun(r.id)} className="workspace-button shrink-0">Open</button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <footer className="flex justify-end border-t border-zinc-800/70 pt-4">
        <button
          onClick={() => act("delete", async () => {
            await api.deleteBrainTask(task.id);
            onDeleted();
          })}
          disabled={busy !== null}
          className="text-link danger"
        >
          Delete this task
        </button>
      </footer>
      {error && <p role="alert" className="notice" data-tone="bad">{error}</p>}
    </div>
  );
}

function FolderIcon() {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true">
      <path d="M1.8 4.2c0-.7.5-1.2 1.2-1.2h3l1.4 1.5h5.6c.7 0 1.2.5 1.2 1.2v6.1c0 .7-.5 1.2-1.2 1.2H3c-.7 0-1.2-.5-1.2-1.2z" />
    </svg>
  );
}

function Notice({ tone, items }: { tone: "bad" | "warn" | "info"; items: string[] }) {
  return (
    <div className="notice" data-tone={tone}>
      {items.length === 1 ? <p>{items[0]}</p> : (
        <ul className="list-disc space-y-0.5 pl-4">{items.map((n, i) => <li key={i}>{n}</li>)}</ul>
      )}
    </div>
  );
}

/** A row of choices that look like one control (replaces a <select>). */
function Segmented({ label, value, options, disabled, onChange }: {
  label: string;
  value: string;
  options: { id: string; label: string; title?: string }[];
  disabled?: boolean;
  onChange: (value: string) => void;
}) {
  return (
    <div className="seg-group" role="radiogroup" aria-label={label}>
      <span className="seg-label">{label}</span>
      <span className="seg">
        {options.map((o) => (
          <button
            key={o.id}
            type="button"
            role="radio"
            aria-checked={value === o.id}
            title={o.title}
            disabled={disabled}
            onClick={() => value !== o.id && onChange(o.id)}
          >
            {o.label}
          </button>
        ))}
      </span>
    </div>
  );
}

interface StepProps {
  number: number;
  step: PlanStep;
  agents: AgentStatus[];
  open: boolean;
  onToggle: () => void;
  others: PlanStep[];
  onChange: (patch: Partial<PlanStep>) => void;
  onRemove?: () => void;
}

// One step: a single line until you open it to edit.
function StepCard({ number, step: s, agents, open, onToggle, others, onChange, onRemove }: StepProps) {
  const review = s.type === "review";
  const a = s.assignment;
  return (
    <div id={`step-${s.id}`} className="step-card" data-open={open} style={tint(agentColor(a?.agent_id))}>
      <button type="button" className="step-card-head" onClick={onToggle} aria-expanded={open}>
        <span className="step-num">{number}</span>
        <span className="min-w-0 flex-1">
          <span className="block truncate font-semibold text-zinc-100">{s.title || "Untitled step"}</span>
          <span className="mt-0.5 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-zinc-500">
            <span className="type-tag" data-type={s.type}>{s.type}</span>
            {!review && <span>{s.difficulty}</span>}
            {a ? (
              <>
                <span className="agent-chip" style={{ ["--dot" as string]: agentColor(a.agent_id) }}>{a.agent_name}</span>
                <span className="truncate">{a.model_label}{a.effort ? ` · ${a.effort} effort` : ""}</span>
              </>
            ) : (
              <span>No agent yet</span>
            )}
          </span>
        </span>
        <span className="chev" aria-hidden="true" />
      </button>

      {open && (
        <div className="step-card-body rise">
          <div className="step-grid">
            <label className="field sm:col-span-2">
              <span>Title</span>
              <input value={s.title} onChange={(e) => onChange({ title: e.target.value })} className="field-input font-semibold" />
            </label>
            {!review && (
              <>
                <label className="field">
                  <span>Kind of step</span>
                  <select value={s.type} onChange={(e) => onChange({ type: e.target.value as StepType })} className="field-input">
                    {TYPES.filter((t) => t !== "review").map((t) => <option key={t}>{t}</option>)}
                  </select>
                </label>
                <label className="field">
                  <span>Difficulty</span>
                  <select value={s.difficulty} onChange={(e) => onChange({ difficulty: e.target.value as Difficulty })} className="field-input">
                    {DIFFICULTIES.map((d) => <option key={d}>{d}</option>)}
                  </select>
                </label>
              </>
            )}
          </div>
          {review && <p className="text-xs text-zinc-500">Always last, by a different agent from the one that wrote the code.</p>}

          <AssignmentRow assignment={a} agents={agents} onChange={(assignment) => onChange({ assignment })} />

          <label className="field">
            <span>What the agent is told</span>
            <textarea value={s.brief} onChange={(e) => onChange({ brief: e.target.value })} rows={3} className="field-input" />
          </label>
          <label className="field">
            <span>Done when</span>
            <input value={s.done_when} onChange={(e) => onChange({ done_when: e.target.value })} className="field-input" />
          </label>
          {!review && (
            <>
              <label className="field">
                <span>
                  Check command <span className="text-zinc-600">(AI-Hub runs it after the step; it must exit with 0. Empty = none)</span>
                </span>
                <input
                  value={s.check ?? ""}
                  onChange={(e) => onChange({ check: e.target.value.trim() ? e.target.value : null })}
                  placeholder="e.g. pytest tests/test_auth.py -q"
                  className="field-input font-mono text-[13px]"
                />
              </label>
              <label className="field">
                <span>Files it changes <span className="text-zinc-600">(comma-separated)</span></span>
                <input
                  value={s.files.join(", ")}
                  onChange={(e) => onChange({ files: e.target.value.split(",").map((f) => f.trim()).filter(Boolean) })}
                  className="field-input font-mono text-[13px]"
                />
                {(s.new_files?.length ?? 0) > 0 && (
                  <span className="text-xs text-zinc-500">New (not in the repo yet): {s.new_files!.join(", ")}</span>
                )}
              </label>
              {others.length > 0 && (
                <div className="field">
                  <span>Waits for</span>
                  <div className="flex flex-wrap gap-1.5">
                    {others.map((o) => {
                      const on = s.depends_on.includes(o.id);
                      return (
                        <button
                          key={o.id}
                          type="button"
                          className="toggle-chip"
                          aria-pressed={on}
                          onClick={() => onChange({ depends_on: on ? s.depends_on.filter((d) => d !== o.id) : [...s.depends_on, o.id] })}
                        >
                          {o.title || o.id}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </>
          )}
          {onRemove && (
            <div className="flex justify-end">
              <button type="button" onClick={onRemove} className="text-link danger">Remove this step</button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// Who does the step: AI-Hub's pick with its reason, or the user's own.
function AssignmentRow({ assignment: a, agents, onChange }: {
  assignment: StepAssignment | null;
  agents: AgentStatus[];
  onChange: (a: StepAssignment | null) => void;
}) {
  const [editing, setEditing] = useState(false);
  const usable = agents.filter(isUsable);
  const agent = usable.find((x) => x.id === a?.agent_id) ?? usable[0];

  function pick(agentId: string, model: string, effort: string) {
    const chosen = usable.find((x) => x.id === agentId);
    if (!chosen) return;
    const option = chosen.models.find((m) => m.id === model);
    onChange({
      agent_id: chosen.id,
      agent_name: chosen.name,
      model: model || null,
      model_label: option?.label ?? chosen.default_label ?? "Default model",
      effort: effort || null,
      reason: "Your choice",
      manual: true,
    });
  }

  return (
    <div className="assign-box">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {a ? (
          <span className="min-w-0">
            <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
              <span className="agent-chip" style={{ ["--dot" as string]: agentColor(a.agent_id) }}>{a.agent_name}</span>
              <span className="text-zinc-300">{a.model_label}</span>
              {a.effort && <span className="text-zinc-500">{a.effort} effort</span>}
            </span>
            <span className="mt-0.5 block text-zinc-500">{a.manual ? "Your choice" : a.reason}</span>
          </span>
        ) : (
          <span className="text-zinc-500">AI-Hub picks the agent when you save.</span>
        )}
        <span className="flex gap-2">
          {usable.length > 0 && (
            <button type="button" onClick={() => setEditing((e) => !e)} className="text-link">
              {editing ? "Done" : "Change"}
            </button>
          )}
          {a?.manual && (
            <button type="button" onClick={() => { onChange(null); setEditing(false); }} className="text-link muted">
              Let AI-Hub pick
            </button>
          )}
        </span>
      </div>
      {editing && agent && (
        <div className="mt-2 flex flex-col gap-2">
          <select
            value={agent.id}
            onChange={(e) => pick(e.target.value, "", "")}
            className="field-input"
          >
            {usable.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
          <ModelPicker
            agent={agent}
            model={a?.agent_id === agent.id ? a.model ?? "" : ""}
            effort={a?.agent_id === agent.id ? a.effort ?? "" : ""}
            onChange={(m, e) => pick(agent.id, m, e)}
            compact
          />
        </div>
      )}
    </div>
  );
}


// The page heading: the request's first line, cut short. The full text is one click away.
function headline(request: string): string {
  const first = request.trim().split(/\r?\n/).find((line) => line.trim())?.trim() ?? "";
  if (first.length <= 110) return first;
  const cut = first.slice(0, 110);
  return `${cut.slice(0, cut.lastIndexOf(" ") > 60 ? cut.lastIndexOf(" ") : 110).trimEnd()}…`;
}


// ---------- the route map: how the plan runs, start to finish ----------
//
//   START ─▶ [round 1: steps side by side run at the same time] ─▶ [round 2] ─▶ ... ─▶ KEEP
//
// Each card is one step, colored by the agent that does it.

const LEVELS: Record<Difficulty, number> = { easy: 1, medium: 2, hard: 3 };

function RouteMap({ waves, steps, stale, preview, onOpen }: {
  waves: string[][];
  steps: PlanStep[];
  stale: boolean;
  preview: boolean;   // unsaved edits: AI-Hub picks agents for new steps when you save
  onOpen: (id: string) => void;
}) {
  const byId = new Map(steps.map((s, i) => [s.id, { step: s, number: i + 1 }]));
  const agents = new Map<string, string>();
  steps.forEach((s) => s.assignment && agents.set(s.assignment.agent_id, s.assignment.agent_name));
  const together = waves.filter((w) => w.length > 1).reduce((n, w) => n + w.length, 0);

  return (
    <div className="rmap rise" aria-label="The order the steps run in" data-stale={stale}>
      <div className="rmap-head">
        <span className="rmap-title">The route</span>
        {preview && <span className="rmap-preview">Unsaved changes · save to check the plan and pick agents</span>}
        <span className="rmap-stats">
          <b>{steps.length}</b> steps · <b>{waves.length}</b> round{waves.length === 1 ? "" : "s"}
          {together > 0 && <> · <b>{together}</b> run side by side</>}
        </span>
        <span className="rmap-legend">
          {[...agents].map(([id, name]) => (
            <span key={id} className="rmap-agent" style={tint(agentColor(id))}>{name}</span>
          ))}
        </span>
      </div>

      <div className="rmap-track">
        <div className="rmap-end" data-kind="start" title="Your request">
          <span className="rmap-end-icon">▶</span>
          <span className="rmap-end-text">Start</span>
        </div>

        {waves.map((wave, i) => (
          <div key={i} className="rmap-leg">
            <span className="rmap-link" aria-hidden="true" />
            <div className="rmap-round" data-together={wave.length > 1}>
              <div className="rmap-round-head">
                <span className="rmap-round-no">{String(i + 1).padStart(2, "0")}</span>
                <span className="rmap-round-tag">
                  {wave.length > 1 ? `⇉ ${wave.length} at once` : "1 step"}
                </span>
              </div>
              <div className="rmap-round-body">
                {wave.map((id) => {
                  const found = byId.get(id);
                  if (!found) return null;
                  const { step: st, number } = found;
                  const a = st.assignment;
                  return (
                    <button
                      key={id}
                      type="button"
                      className="rnode"
                      data-unassigned={!a}
                      style={tint(agentColor(a?.agent_id))}
                      onClick={() => onOpen(id)}
                      title="Open and edit this step"
                    >
                      <span className="rnode-bar">
                        <span className="rnode-num">{number}</span>
                        <span className="rnode-agent">{a ? a.agent_name : "No agent yet"}</span>
                      </span>
                      <span className="rnode-meta">
                        <span className="rnode-type" data-type={st.type}>{st.type}</span>
                        <span className="rnode-level" data-level={st.difficulty} title={`${st.difficulty} step`}>
                          {[1, 2, 3].map((n) => <i key={n} data-on={n <= LEVELS[st.difficulty]} />)}
                          <em>{st.difficulty}</em>
                        </span>
                      </span>
                      <span className="rnode-title">{st.title || id}</span>
                      <span className="rnode-foot">
                        <span className="rnode-model">
                          {a ? <>{a.model_label}{a.effort ? <i> · {a.effort}</i> : null}</> : "Pick one in the step"}
                        </span>
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        ))}

        <span className="rmap-link" aria-hidden="true" />
        <div className="rmap-end" data-kind="finish" title="You see every change and the tests, then keep or discard">
          <span className="rmap-end-icon rmap-flag" />
          <span className="rmap-end-text">Keep</span>
        </div>
      </div>
    </div>
  );
}
