// How one item of a run's activity looks: a message, a tool card, an
// approval request, the result, the checks...

import { useState } from "react";
import { api, errorText } from "../api/client";
import { agentColor } from "../lib/theme";
import { Rich } from "./brain/ExecutionPanel";
import {
  formatCost, formatDuration, formatTokens, summarizeToolInput,
  type ApprovalItem, type Item, type ToolItem, type UserItem,
} from "../lib/events";

interface Props {
  item: Item;
  runId: string;
  active: boolean; // is the run working right now? (approvals can only be answered then)
  agentNames: Record<string, string>; // agent id -> display name
  agentId?: string | null;             // the run's agent (colors its messages)
  isStep?: boolean;                    // a Brain step: the first message is the Brain's brief
}

export function ActivityItem({ item, runId, active, agentNames, agentId = null, isStep = false }: Props) {
  switch (item.type) {
    case "user":
      return <UserMessage item={item} agentNames={agentNames} isStep={isStep} />;
    case "session":
      return (
        <p className="feed-divider">
          <span>{agentNames[agentId ?? ""] ?? "Agent"} started{item.model ? ` · ${item.model}` : ""}</span>
        </p>
      );
    case "text":
      return (
        <div className="agent-msg" style={{ ["--dot" as string]: agentColor(agentId) }}>
          <Rich text={item.text} />
        </div>
      );
    case "tool":
      return <ToolCard tool={item} />;
    case "approval":
      return <ApprovalCard approval={item} runId={runId} active={active} />;
    case "result":
      return <ResultCard item={item} />;
    case "checks":
      return <ChecksCard item={item} />;
    case "error":
      return <p className="rounded-md bg-red-500/10 px-3 py-2 text-sm text-red-300">{item.message}</p>;
    case "auto_allowed":
      return <p className="text-[11px] text-zinc-500">✓ Allowed automatically (you trust this app): {item.toolName}</p>;
    case "outputs":
      return null; // app runs show their files in their own panel
    case "raw":
      return <Collapsible label="Other event" body={JSON.stringify(item.data, null, 2)} />;
  }
}

const LONG_MESSAGE = 700; // characters: longer messages (a Brain brief) start folded

function UserMessage({ item, agentNames, isStep }: { item: UserItem; agentNames: Record<string, string>; isStep: boolean }) {
  const [showHandoff, setShowHandoff] = useState(false);
  const long = item.text.length > LONG_MESSAGE || item.text.split("\n").length > 14;
  const [expanded, setExpanded] = useState(false);
  const name = (id: string | null) => (id ? agentNames[id] ?? id : "");
  const label = [
    item.switchedFrom ? `Switched to ${name(item.agentId)}` : item.followUp && "Follow-up",
    item.model && `model: ${item.model}`,
    item.effort && `effort: ${item.effort}`,
  ].filter(Boolean).join(" · ");

  return (
    <div className="space-y-2">
      {item.switchedFrom && (
        <div className="flex items-center gap-2 text-[11px] text-zinc-500">
          <span className="h-px flex-1 bg-zinc-800" />
          <span>
            {name(item.switchedFrom)} → {name(item.agentId)} · new session ·{" "}
            {item.handoffKind === "llm" ? "LLM summary" : "template"} handoff
          </span>
          <span className="h-px flex-1 bg-zinc-800" />
        </div>
      )}
      {long ? (
        <div className="brief-card" data-open={expanded}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm font-semibold text-zinc-100">
              {isStep && !item.followUp ? "What the Brain told the agent" : item.followUp ? "Follow-up" : "The task"}
            </p>
            {label && <span className="text-[11px] text-zinc-500">{label}</span>}
          </div>
          <div className="brief-text"><Rich text={item.text} /></div>
          <button className="text-link" onClick={() => setExpanded((x) => !x)}>
            {expanded ? "Show less" : "Show all of it"}
          </button>
        </div>
      ) : (
        <div className="user-msg">
          {label && <p className="mb-0.5 text-[11px] text-sky-300">{label}</p>}
          {item.text}
        </div>
      )}
      {item.handoff && (
        <div className="ml-auto max-w-[85%] text-xs text-zinc-500">
          {item.handoffNote && <p className={item.handoffKind === "llm" ? "" : "text-amber-300/80"}>{item.handoffNote}</p>}
          <button onClick={() => setShowHandoff(!showHandoff)} className="hover:text-zinc-300">
            {showHandoff ? "▾" : "▸"} What {name(item.agentId)} was told (handoff)
          </button>
          {showHandoff && <Pre text={item.handoff} />}
        </div>
      )}
    </div>
  );
}

function toolKind(name: string): "command" | "edit" | "memory" | "read" | "search" | "other" {
  const n = name.toLowerCase();
  if (n.includes("memory")) return "memory";
  if (n === "command" || n === "bash" || n === "powershell" || n.includes("run_command")) return "command";
  if (n.includes("edit") || n.includes("write") || n.includes("replace")) return "edit";
  if (n.includes("read") || n.includes("view") || n.includes("list")) return "read";
  if (n.includes("search") || n.includes("grep") || n.includes("glob") || n.includes("find")) return "search";
  return "other";
}

const TOOL_GLYPH: Record<ReturnType<typeof toolKind>, string> = {
  command: "›_", edit: "✎", memory: "◆", read: "▤", search: "⌕", other: "•",
};

function ToolCard({ tool }: { tool: ToolItem }) {
  const [open, setOpen] = useState(false);
  const summary = summarizeToolInput(tool.input);
  const running = !tool.result;
  const kind = toolKind(tool.name);
  return (
    <div className="tool-card" data-kind={kind} data-error={tool.result?.isError ?? false} data-open={open}>
      <button onClick={() => setOpen(!open)} className="tool-card-head" aria-expanded={open}>
        <span className="tool-glyph" aria-hidden="true">{TOOL_GLYPH[kind]}</span>
        <span className="tool-name">{tool.name}</span>
        <span className="min-w-0 flex-1 truncate font-mono text-xs text-zinc-400">{summary}</span>
        {running && <span className="step-icon spin tool-spin" aria-label="running" />}
        {tool.result?.isError && <span className="text-[11px] font-semibold text-red-400">failed</span>}
        <span className="chev" aria-hidden="true" />
      </button>
      {open && (
        <div className="space-y-2 border-t border-zinc-800 px-3 pb-3 pt-1">
          <Pre label="Input" text={JSON.stringify(tool.input, null, 2)} />
          {tool.result && <Pre label="Output" text={tool.result.output || "(empty)"} />}
        </div>
      )}
    </div>
  );
}

function ApprovalCard({ approval, runId, active }: { approval: ApprovalItem; runId: string; active: boolean }) {
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const waiting = !approval.decision && active;

  async function decide(allow: boolean) {
    setSending(true);
    setError(null);
    try {
      await api.decide(runId, approval.id, allow, allow ? undefined : "Denied by the user in AI-Hub.");
    } catch (e) {
      setError(errorText(e));
      setSending(false);
    }
    // On success the card updates itself when the approval_resolved event arrives.
  }

  const border = waiting
    ? "border-amber-500/50 bg-amber-500/5"
    : approval.decision?.behavior === "allow"
      ? "border-zinc-800 bg-zinc-900/60"
      : "border-red-500/30 bg-red-500/5";

  return (
    <div className={`rounded-md border px-3 py-2.5 ${border}`}>
      <div className="flex items-center gap-2">
        <span className="text-xs font-semibold text-amber-300">
          {waiting ? "Waiting for your approval" : "Approval"}
        </span>
        <span className="text-xs font-semibold text-sky-300">{approval.toolName}</span>
        <span className="min-w-0 flex-1 truncate font-mono text-xs text-zinc-400">
          {summarizeToolInput(approval.input)}
        </span>
        {approval.decision && (
          <span className={`text-[11px] font-medium ${approval.decision.behavior === "allow" ? "text-emerald-400" : "text-red-400"}`}>
            {approval.decision.behavior === "allow" ? "Allowed" : "Denied"}
          </span>
        )}
        {!approval.decision && !active && <span className="text-[11px] text-zinc-500">no decision</span>}
      </div>
      {waiting && approval.money && (
        <p className="mt-2 rounded bg-red-500/10 px-2 py-1.5 text-xs text-red-200">
          💸 This can use real money (an order or a payment). Check the details below before you allow it.
        </p>
      )}
      {waiting && (
        <>
          <Pre text={JSON.stringify(approval.input, null, 2)} />
          <div className="mt-2 flex gap-2">
            <button
              onClick={() => decide(true)}
              disabled={sending}
              className="rounded-md bg-emerald-600 px-3 py-1 text-xs font-medium hover:bg-emerald-500 disabled:opacity-50"
            >
              Allow
            </button>
            <button
              onClick={() => decide(false)}
              disabled={sending}
              className="rounded-md border border-zinc-600 px-3 py-1 text-xs font-medium hover:border-red-500 hover:text-red-300 disabled:opacity-50"
            >
              Deny
            </button>
          </div>
          {error && <p className="mt-1 text-xs text-red-300">{error}</p>}
        </>
      )}
    </div>
  );
}

function ResultCard({ item }: { item: Extract<Item, { type: "result" }> }) {
  const r = item.result;
  const stats: [string, string | number][] = [
    ["Cost", formatCost(r.cost_usd)],
    ["Time", formatDuration(r.duration_ms)],
    ["Tokens in", formatTokens(r.input_tokens)],
    ["Tokens out", formatTokens(r.output_tokens)],
    ["Turns", r.num_turns ?? "-"],
  ];
  return (
    <div
      className={`rounded-xl border px-4 py-3.5 ${
        r.success ? "border-emerald-500/30 bg-emerald-500/5" : "border-red-500/30 bg-red-500/5"
      }`}
    >
      <p className={`text-sm font-semibold ${r.success ? "text-emerald-300" : "text-red-300"}`}>
        {r.success ? "Finished" : "Did not finish"}
      </p>
      {r.summary && <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-zinc-300"><Rich text={r.summary} /></p>}
      <Stats stats={stats} />
    </div>
  );
}

function ChecksCard({ item }: { item: Extract<Item, { type: "checks" }> }) {
  const m = item.metrics;
  const [open, setOpen] = useState(false);
  const tests =
    m.tests_passed === null || m.tests_passed === undefined
      ? { text: "No test command", className: "text-zinc-500" }
      : m.tests_passed
        ? { text: "Tests passed", className: "text-emerald-300" }
        : { text: `Tests failed (exit ${m.test_exit_code})`, className: "text-red-300" };
  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
        <span className="font-semibold text-zinc-400">Checks</span>
        <span>
          {m.files_changed} file{m.files_changed === 1 ? "" : "s"} changed
        </span>
        <span className="font-mono">
          <span className="text-emerald-400">+{m.lines_added}</span>{" "}
          <span className="text-red-400">-{m.lines_removed}</span>
        </span>
        <span className={tests.className}>{tests.text}</span>
        {m.test_duration_ms != null && <span className="text-zinc-500">{formatDuration(m.test_duration_ms)}</span>}
        {m.test_output && (
          <button onClick={() => setOpen(!open)} className="text-zinc-400 hover:text-zinc-100">
            {open ? "Hide output" : "Show output"}
          </button>
        )}
      </div>
      {open && m.test_output && <Pre label={m.test_command ?? "Output"} text={m.test_output} />}
    </div>
  );
}

function Stats({ stats }: { stats: [string, string | number][] }) {
  return (
    <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1">
      {stats.map(([label, value]) => (
        <div key={label}>
          <dt className="text-[11px] text-zinc-500">{label}</dt>
          <dd className="text-sm font-medium">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Collapsible({ label, body }: { label: string; body: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="text-xs text-zinc-500">
      <button onClick={() => setOpen(!open)} className="hover:text-zinc-300">
        {open ? "▾" : "▸"} {label}
      </button>
      {open && <Pre text={body} />}
    </div>
  );
}

function Pre({ label, text }: { label?: string; text: string }) {
  return (
    <div className="mt-2">
      {label && <p className="mb-1 text-[11px] font-semibold text-zinc-500">{label}</p>}
      <pre className="max-h-72 overflow-auto rounded-lg bg-zinc-950 p-2.5 font-mono text-xs leading-relaxed text-zinc-300">{text}</pre>
    </div>
  );
}
