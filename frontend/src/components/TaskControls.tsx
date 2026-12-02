import type { AcceptanceResult, TaskBudget, TaskControls, UsageTotals } from "../api/types";

export const emptyControls: TaskControls = {
  criteria: [], acceptance_command: null, require_regression: false, budget: {},
};

const input = "rounded-md border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm";

export function BudgetFields({ value, onChange }: { value: TaskBudget; onChange: (value: TaskBudget) => void }) {
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-2 text-sm font-medium">Task budget</legend>
      <div className="grid gap-2 sm:grid-cols-3">
        {([
          ["max_calls", "Agent invocations", "1"],
          ["max_seconds", "Elapsed seconds", "1"],
          ["max_usd", "Reported USD", "any"],
        ] as const).map(([key, label, step]) => (
          <label key={key} className="grid gap-1 text-xs">
            {label}
            <input className={input} type="number" step={step} min={step === "any" ? "0.000001" : "1"}
              placeholder="No limit" defaultValue={value[key] ?? ""}
              onChange={(e) => onChange({ ...value, [key]: e.target.valueAsNumber || undefined })} />
          </label>
        ))}
      </div>
      <p className="text-xs text-zinc-500">
        The elapsed limit includes time spent waiting. Reported USD is checked between invocations and can go over during one call.
        Use an invocation limit with providers that omit prices.
      </p>
    </fieldset>
  );
}

export function AcceptanceFields({ value, onChange }: {
  value: TaskControls; onChange: (value: TaskControls) => void;
}) {
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-2 text-sm font-medium">Acceptance</legend>
      <label className="grid gap-1 text-xs">
        Requirements, one per line
        <textarea className={input} rows={3} value={value.criteria.join("\n")}
          onChange={(e) => onChange({ ...value, criteria: e.target.value.split("\n").slice(0, 12) })} />
      </label>
      <label className="grid gap-1 text-xs">
        Acceptance command
        <input className={input} value={value.acceptance_command ?? ""} maxLength={2000}
          onChange={(e) => onChange({ ...value, acceptance_command: e.target.value || null,
            require_regression: Boolean(e.target.value.trim()) && value.require_regression })} />
      </label>
      <label className="flex items-center gap-2 text-xs">
        <input type="checkbox" checked={value.require_regression} disabled={!value.acceptance_command?.trim()}
          onChange={(e) => onChange({ ...value, require_regression: e.target.checked })} />
        Require the command to fail on the starting code and pass after the fix
      </label>
    </fieldset>
  );
}

export function AcceptanceStatus({ controls, result }: { controls?: TaskControls; result?: AcceptanceResult | null }) {
  const criteria = controls?.criteria.filter((line) => line.trim()) ?? [];
  if (!criteria.length && !controls?.acceptance_command) return null;
  return (
    <details className="my-2 rounded border border-zinc-800 px-3 py-2 text-xs">
      <summary className="cursor-pointer">
        {result ? (result.passed ? "Acceptance passed" : "Acceptance failed") : "Acceptance criteria"}
      </summary>
      {criteria.length > 0 && <ul className="mt-2 list-disc pl-5">{criteria.map((line, i) => <li key={i}>{line}</li>)}</ul>}
      {controls?.acceptance_command && <p className="mt-2 font-mono">{controls.acceptance_command}</p>}
      {result && <p className="mt-2">Exit code {result.exit_code}
        {result.baseline_exit !== null && ` · Starting exit code ${result.baseline_exit}`}</p>}
      {result?.output && <pre className="mt-2 max-h-44 overflow-auto whitespace-pre-wrap">{result.output}</pre>}
    </details>
  );
}

export function TaskUsage({ usage }: { usage?: Record<string, UsageTotals> }) {
  const rows = Object.entries(usage ?? {});
  if (!rows.length) return null;
  const calls = rows.reduce((total, [, row]) => total + row.calls, 0);
  const priced = rows.reduce((total, [, row]) => total + row.calls_with_cost, 0);
  const usd = rows.reduce((total, [, row]) => total + row.reported_usd, 0);
  return (
    <details className="my-2 rounded border border-zinc-800 px-3 py-2 text-xs">
      <summary className="cursor-pointer">Usage · {calls} invocations
        {priced > 0 ? ` · $${usd.toPrecision(3)} reported${priced < calls ? " (partial)" : ""}` : " · USD unavailable"}
      </summary>
      <ul className="mt-2 grid gap-1">
        {rows.map(([stage, row]) => (
          <li key={stage} className="capitalize">
            {stage} · {row.calls} calls · {Math.round(row.seconds)} s
            {(row.calls_with_tokens > 0 || row.input_tokens > 0 || row.output_tokens > 0)
              ? ` · ${row.input_tokens.toLocaleString()} in / ${row.output_tokens.toLocaleString()} out${row.calls_with_tokens < row.calls ? " (partial)" : ""}`
              : " · Tokens unavailable"}
            {row.calls_with_cost > 0 ? ` · $${row.reported_usd.toPrecision(3)} reported${row.calls_with_cost < row.calls ? " (partial)" : ""}` : " · USD unavailable"}
          </li>
        ))}
      </ul>
    </details>
  );
}
