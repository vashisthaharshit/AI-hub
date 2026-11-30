import { useEffect, useId, useState } from "react";
import { api, errorText } from "../../api/client";
import type { AgentStatus, BrainTask, PlanStep, RunInfo } from "../../api/types";
import antigravityLogo from "../../assets/providers/antigravity.svg";
import claudeLogo from "../../assets/providers/claude.svg";
import codexLogo from "../../assets/providers/codex.svg";
import { agentColor, tint } from "../../lib/theme";

const providers: Record<string, { agent: string; provider: string; logo: string }> = {
  "claude-code": { agent: "Claude Code", provider: "Anthropic", logo: claudeLogo },
  codex: { agent: "Codex", provider: "OpenAI", logo: codexLogo },
  antigravity: { agent: "Antigravity", provider: "Google", logo: antigravityLogo },
};

type Status = "Queued" | "Running" | "Completed" | "Failed" | "Skipped" | "Stopped";

function AgentRow({ agentId, agents, model, task, phase, status }: {
  agentId?: string | null; agents: AgentStatus[]; model?: string | null;
  task: string; phase: string; status: Status;
}) {
  const provider = providers[agentId ?? ""];
  const agent = agents.find((item) => item.id === agentId);
  const modelLabel = agent?.models.find((item) => item.id === model)?.label ?? model;
  return (
    <li className="activity-agent" data-status={status} style={tint(agentColor(agentId))}>
      <div className="activity-agent-heading">
        <span className="provider-mark" aria-hidden="true">
          {provider ? <img src={provider.logo} alt="" /> : "·"}
        </span>
        <div>
          <strong>{agent?.name ?? provider?.agent ?? agentId ?? "Unassigned"}</strong>
          {provider && <span>{provider.provider}</span>}
        </div>
        <span className="activity-status"><i />{status}</span>
      </div>
      <p>{task}</p>
      <div className="activity-phase" aria-live="polite">{phase}{modelLabel && <span title={modelLabel}>{modelLabel}</span>}</div>
    </li>
  );
}

export function AgentActivityPanel({ task, agents }: { task: BrainTask; agents: AgentStatus[] }) {
  const [open, setOpen] = useState(false);
  const [runs, setRuns] = useState<RunInfo[]>([]);
  const [error, setError] = useState("");
  const panelId = useId();
  const execution = task.execution!;
  const plan = task.plan!;
  const advancing = execution.state === "running" || execution.state === "waiting";

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const data = await api.brainAgentRuns(task.id, controller.signal);
        if (!controller.signal.aborted) {
          setRuns(data);
          setError("");
        }
      } catch (err) {
        if (!controller.signal.aborted) setError(errorText(err));
      } finally {
        if (advancing && !controller.signal.aborted) timer = setTimeout(load, 1500);
      }
    }
    void load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [open, task.id, advancing]);

  const byId = new Map(runs.map((run) => [run.id, run]));
  const fixups = execution.fixup_runs.map((id) => byId.get(id)).filter((run): run is RunInfo => Boolean(run));
  const steps = new Map(plan.steps.map((step) => [step.id, step]));

  function stepRow(step: PlanStep) {
    const progress = execution.steps[step.id];
    const run = progress?.run_id ? byId.get(progress.run_id) : undefined;
    const missing = step.depends_on.filter((id) => {
      const state = execution.steps[id]?.state;
      return state !== "passed" && state !== "skipped";
    });
    let status: Status = "Queued";
    let phase = missing.length ? `Waiting for ${missing.map((id) => steps.get(id)?.title ?? id).join(", ")}` : "Waiting to start";
    if (execution.waiting_for === "approve" && execution.waiting_steps.includes(step.id)) phase = "Waiting for approval";
    if (progress?.state === "running") {
      status = advancing ? "Running" : "Stopped";
      phase = advancing
        ? run?.state === "succeeded" ? "Checking results" : progress.attempts > 1 ? `Running attempt ${progress.attempts}` : "Executing step"
        : "Plan execution paused";
    }
    if (progress?.state === "passed") {
      status = "Completed";
      phase = progress.branch ? progress.merged ? "Merged into plan" : "Step passed · awaiting merge" : "Step passed";
    }
    if (progress?.state === "failed") {
      status = "Failed";
      phase = execution.waiting_steps.includes(step.id) ? "Waiting for your decision" : "Step did not pass";
    }
    if (progress?.state === "skipped") {
      status = "Skipped";
      phase = "Step skipped";
    }
    return <AgentRow key={step.id} agents={agents} agentId={run?.agent_id ?? progress?.agent_id ?? step.assignment?.agent_id}
      model={run?.model ?? progress?.model ?? step.assignment?.model} task={step.title} status={status} phase={phase} />;
  }

  return (
    <div className="agent-activity">
      <button type="button" className="workspace-button activity-toggle" aria-expanded={open}
        aria-controls={panelId} onClick={() => setOpen((value) => !value)}>
        <span aria-hidden="true">⌁</span>{open ? "Hide agent activity" : "Show agent activity"}
      </button>
      {open && (
        <section className="activity-panel" id={panelId} aria-label="Agent activity">
          <div className="activity-panel-heading">
            <h3>Agent activity</h3>
            <span>{advancing ? "Updating live" : "Run history"}</span>
          </div>
          {error && <p role="status" className="knowledge-alert">Run details unavailable. Showing plan state. {error}</p>}
          {plan.waves.map((wave, index) => (
            <div key={wave.join(",")} className="activity-wave" data-parallel={wave.length > 1}>
              <h4>Wave {index + 1}{wave.length > 1 && <span>Parallel · {wave.length} steps</span>}</h4>
              <ul>{wave.map((id) => {
                const step = steps.get(id);
                return step ? stepRow(step) : null;
              })}</ul>
            </div>
          ))}
          {fixups.length > 0 && (
            <div className="activity-wave">
              <h4>Fix-up runs</h4>
              <ul>{fixups.map((run) => {
                const status = { pending: "Queued", running: "Running", succeeded: "Completed", failed: "Failed", cancelled: "Stopped" } as const;
                return <AgentRow key={run.id} agents={agents} agentId={run.agent_id} model={run.model}
                  task={run.label ?? "Plan fix-up"} status={status[run.state]} phase="Plan fix-up" />;
              })}</ul>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
