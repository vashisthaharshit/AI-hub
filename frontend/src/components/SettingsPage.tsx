// Settings: which LLM writes summaries (used for the handoff when you switch
// agents mid-run).
//
//   Off            -> no LLM: the handoff is a template built from the run's events
//   One of my agents -> e.g. Claude Code + a small model; uses that agent's plan, no key
//   Groq / OpenRouter -> YOUR OWN API key, saved in this computer's keychain
//
// The key is sent to the backend once, stored by the OS, and never sent back.

import { useEffect, useState } from "react";
import { api, errorText } from "../api/client";
import type { AgentStatus, BrainLearning, BrainMode, SettingsView, SummaryProvider, SummarySettings, SummaryTest } from "../api/types";
import { isUsable } from "../hooks/useAgents";
import { MODES } from "./brain/BrainNewTask";
import { FreeModelsSettings } from "./FreeModelsSettings";
import { ModelPicker } from "./ModelSelect";

// Where to create a free key (opens in a new tab).
const KEY_PAGES: Record<string, string> = {
  groq: "https://console.groq.com/keys",
  openrouter: "https://openrouter.ai/settings/keys",
};

// OpenRouter lists hundreds of paid models: show the free ones first.
const isFree = (id: string) => id.endsWith(":free");

const PROVIDERS: { id: SummaryProvider; title: string; text: string }[] = [
  { id: "off", title: "Off (template only)", text: "No LLM. The new agent gets a structured list of what happened. Free and instant." },
  { id: "agent", title: "One of my agents", text: "Your own Claude Code, Codex or Antigravity writes the summary. Uses that agent's plan; no key needed." },
  { id: "groq", title: "Groq (my own key)", text: "Fast open models. Get a key at console.groq.com." },
  { id: "openrouter", title: "OpenRouter (my own key)", text: "Many models, some free. Get a key at openrouter.ai." },
];

export function SettingsPage({ agents }: { agents: AgentStatus[] }) {
  const [view, setView] = useState<SettingsView | null>(null);
  const [form, setForm] = useState<SummarySettings>({ provider: "off", agent_id: null, model: null, effort: null });
  const [keyInput, setKeyInput] = useState("");
  const [models, setModels] = useState<string[]>([]);
  const [test, setTest] = useState<SummaryTest | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    api.settings().then((v) => {
      setView(v);
      setForm(v.summary);
    }).catch((e) => setError(errorText(e)));
  }, []);

  // A key is saved for this provider: load the models it can use straight away.
  const httpProvider = form.provider === "groq" || form.provider === "openrouter" ? form.provider : null;
  const httpKeySaved = Boolean(httpProvider && view?.keys[httpProvider]);
  useEffect(() => {
    if (!httpProvider || !httpKeySaved) return;
    let stale = false;
    setBusy("models");
    api.providerModels(httpProvider)
      .then((r) => !stale && setModels(r.models))
      .catch((e) => !stale && setError(errorText(e)))
      .finally(() => !stale && setBusy(null));
    return () => { stale = true; };
  }, [httpProvider, httpKeySaved]);

  const usable = agents.filter(isUsable);
  const isHttp = form.provider === "groq" || form.provider === "openrouter";
  const summaryAgent = agents.find((a) => a.id === form.agent_id);

  function update(patch: Partial<SummarySettings>) {
    setForm((f) => ({ ...f, ...patch }));
    setTest(null);
    setSaved(false);
  }

  function pickProvider(provider: SummaryProvider) {
    setModels([]);
    update({
      provider,
      agent_id: provider === "agent" ? form.agent_id ?? usable[0]?.id ?? null : null,
      model: null,
      effort: null,
    });
  }

  async function run(label: string, action: () => Promise<void>) {
    setBusy(label);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  if (!view) {
    return <p className="p-10 text-sm text-zinc-500">{error ?? "Loading settings..."}</p>;
  }

  const keySaved = isHttp && view.keys[form.provider];
  const sortedModels = [...models].sort((a, b) => Number(isFree(b)) - Number(isFree(a)) || a.localeCompare(b));
  const freeCount = models.filter(isFree).length;

  return (
    <div className="mx-auto flex max-w-2xl flex-col gap-5 px-6 py-10">
      <div>
        <h2 className="settings-title">Settings</h2>
        <p className="mt-1 text-sm text-zinc-400">
          <span className="font-medium text-zinc-200">Summary model</span>: writes the summary a new agent gets when you
          switch agents in the middle of a run.
        </p>
      </div>

      <fieldset className="space-y-2">
        {PROVIDERS.map((p) => (
          <label
            key={p.id}
            className={`flex cursor-pointer items-start gap-3 rounded-md border px-3 py-2.5 ${
              form.provider === p.id ? "border-sky-600 bg-sky-500/5" : "border-zinc-800 hover:border-zinc-700"
            }`}
          >
            <input
              type="radio"
              name="provider"
              checked={form.provider === p.id}
              onChange={() => pickProvider(p.id)}
              className="mt-1 accent-sky-500"
            />
            <span>
              <span className="text-sm font-medium">{p.title}</span>
              <span className="block text-xs text-zinc-500">{p.text}</span>
            </span>
          </label>
        ))}
      </fieldset>

      {form.provider === "agent" && (
        <div className="space-y-2 rounded-md border border-zinc-800 p-3">
          <label className="flex flex-col gap-1.5">
            <span className="text-sm font-medium">Agent</span>
            <select
              aria-label="Summary agent"
              value={form.agent_id ?? ""}
              onChange={(e) => update({ agent_id: e.target.value, model: null, effort: null })}
              className="rounded-md border border-zinc-700 bg-zinc-900 px-3 py-2 text-sm"
            >
              {usable.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </label>
          {summaryAgent && (
            <>
              <span className="text-sm font-medium">Model</span>
              <ModelPicker
                agent={summaryAgent}
                model={form.model ?? ""}
                effort={form.effort ?? ""}
                onChange={(m, e) => update({ model: m || null, effort: e || null })}
              />
              <p className="text-xs text-zinc-500">
                Tip: a small, fast model (like Haiku) with low effort is plenty for summaries and uses less of your plan.
              </p>
            </>
          )}
        </div>
      )}

      {isHttp && (
        <div className="space-y-3 rounded-md border border-zinc-800 p-3">
          {!view.keyring_available && (
            <p className="rounded bg-amber-500/10 px-2 py-1.5 text-xs text-amber-300">
              Saving keys needs the keyring package. In the backend folder run: pip install -e .
            </p>
          )}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-medium">Your API key</span>
              <span className="flex items-center gap-3">
                <span className={`text-xs ${keySaved ? "text-emerald-400" : "text-zinc-500"}`}>
                  {keySaved ? "Saved in this computer's keychain" : "Not set"}
                </span>
                <a
                  href={KEY_PAGES[form.provider]}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-md border border-sky-600 px-2.5 py-1 text-xs font-medium text-sky-300 hover:bg-sky-500/10"
                >
                  {keySaved ? "Manage keys ↗" : "Get a free key ↗"}
                </a>
              </span>
            </div>
            {!keySaved && (
              <p className="text-xs text-zinc-500">
                Opens {form.provider === "groq" ? "Groq" : "OpenRouter"} in a new tab: sign in, create a key, copy it and
                paste it here.
              </p>
            )}
            <div className="flex gap-2">
              <input
                type="password"
                autoComplete="off"
                aria-label="API key"
                value={keyInput}
                onChange={(e) => setKeyInput(e.target.value)}
                placeholder={keySaved ? "Enter a new key to replace it" : "Paste your key"}
                className="min-w-0 flex-1 rounded-md border border-zinc-700 bg-zinc-900 px-3 py-2 font-mono text-sm"
              />
              <button
                onClick={() => run("key", async () => {
                  setView(await api.saveKey(form.provider, keyInput.trim()));
                  setKeyInput("");
                  setModels([]);   // reloaded for the new key by the effect above
                  update({ model: null });
                })}
                disabled={keyInput.trim().length < 8 || busy !== null}
                className="rounded-md bg-zinc-700 px-3 text-sm hover:bg-zinc-600 disabled:opacity-40"
              >
                Save key
              </button>
              {keySaved && (
                <button
                  onClick={() => run("key", async () => {
                    setView(await api.deleteKey(form.provider));
                    setModels([]);
                  })}
                  disabled={busy !== null}
                  className="rounded-md border border-zinc-700 px-3 text-sm hover:border-red-500 hover:text-red-300"
                >
                  Remove
                </button>
              )}
            </div>
            <p className="text-xs text-zinc-500">
              Stored by your operating system (Windows Credential Manager), never in AI-Hub's files or the repo,
              and never shown again.
            </p>
          </div>

          <div className="flex flex-col gap-1.5">
            <span className="flex items-center justify-between text-sm font-medium">
              <label htmlFor="provider-model">Model</label>
              {keySaved && (
                <button
                  type="button"
                  onClick={() => run("models", async () => setModels((await api.providerModels(form.provider)).models))}
                  disabled={busy !== null}
                  className="text-xs font-normal text-sky-400 hover:text-sky-300 disabled:opacity-40"
                >
                  {busy === "models" ? "Loading models..." : "Reload models"}
                </button>
              )}
            </span>
            {!keySaved ? (
              <p className="rounded-md border border-dashed border-zinc-700 px-3 py-2 text-xs text-zinc-500">
                Save your key first. Then you can pick from the models that key can use.
              </p>
            ) : models.length > 0 ? (
              <>
                <select
                  id="provider-model"
                  aria-label="Provider model"
                  value={form.model ?? ""}
                  onChange={(e) => update({ model: e.target.value || null })}
                  className="rounded-md border border-zinc-700 bg-zinc-900 px-3 py-2 font-mono text-sm"
                >
                  <option value="">Choose a model...</option>
                  {form.model && !models.includes(form.model) && (
                    <option value={form.model}>{form.model} (not offered to this key any more)</option>
                  )}
                  {form.provider === "openrouter" && freeCount > 0 ? (
                    <>
                      <optgroup label={`Free (${freeCount})`}>
                        {sortedModels.filter(isFree).map((m) => <option key={m} value={m}>{m}</option>)}
                      </optgroup>
                      <optgroup label="Paid (uses your OpenRouter credit)">
                        {sortedModels.filter((m) => !isFree(m)).map((m) => <option key={m} value={m}>{m}</option>)}
                      </optgroup>
                    </>
                  ) : (
                    sortedModels.map((m) => <option key={m} value={m}>{m}</option>)
                  )}
                </select>
                <p className="text-xs text-zinc-500">
                  {models.length} models your key can use{form.provider === "openrouter" ? `, ${freeCount} of them free` : ""}.
                </p>
              </>
            ) : (
              <p className="text-xs text-zinc-500">{busy === "models" ? "Loading the models your key can use..." : "No models loaded yet."}</p>
            )}
          </div>
        </div>
      )}

      {error && <p className="rounded bg-red-500/10 px-3 py-2 text-sm text-red-300">{error}</p>}

      {test && (
        <div className={`rounded-md border px-3 py-2.5 text-sm ${test.ok ? "border-emerald-500/30 bg-emerald-500/5" : "border-red-500/30 bg-red-500/5"}`}>
          <p className={`text-xs font-semibold ${test.ok ? "text-emerald-300" : "text-red-300"}`}>
            {test.ok ? `Works · ${test.used} · ${((test.duration_ms ?? 0) / 1000).toFixed(1)}s` : `Didn't work · ${test.used}`}
          </p>
          <p className="mt-1 whitespace-pre-wrap text-zinc-300">{test.ok ? test.summary : test.error}</p>
        </div>
      )}

      <div className="flex items-center gap-3">
        <button
          onClick={() => run("save", async () => {
            setView(await api.saveSummary(form));
            setSaved(true);
          })}
          disabled={busy !== null}
          className="rounded-md bg-sky-600 px-4 py-2 text-sm font-medium hover:bg-sky-500 disabled:opacity-40"
        >
          Save
        </button>
        {form.provider !== "off" && (
          <button
            onClick={() => run("test", async () => setTest(await api.testSummary(form)))}
            disabled={busy !== null}
            className="rounded-md border border-zinc-700 px-4 py-2 text-sm hover:border-zinc-500 disabled:opacity-40"
          >
            {busy === "test" ? "Testing..." : "Test"}
          </button>
        )}
        {saved && <span className="text-xs text-emerald-400">Saved</span>}
        {form.provider !== "off" && !test && (
          <span className="text-xs text-zinc-500">Test summarizes a tiny example, so you know it works.</span>
        )}
      </div>

      <FreeModelsSettings />
      <BrainDefaults />
      <BrainLearningPanel />
    </div>
  );
}

// Brain: the default Cost vs quality for new tasks (each task can change it).
function BrainDefaults() {
  const [mode, setMode] = useState<BrainMode | null>(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.brainSettings().then((s) => setMode(s.mode)).catch((e) => setError(errorText(e)));
  }, []);

  async function pick(next: BrainMode) {
    setMode(next);
    setSaved(false);
    setError(null);
    try {
      await api.saveBrainSettings({ mode: next });
      setSaved(true);
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <section className="mt-6 space-y-3 border-t border-zinc-800 pt-6">
      <div>
        <h3 className="text-base font-semibold">Brain: cost vs quality</h3>
        <p className="mt-1 text-sm text-zinc-400">
          The default for new Brain tasks. It decides which model size each step gets; you can change it on any task.
        </p>
      </div>
      <div className="grid gap-2 sm:grid-cols-3">
        {MODES.map((m) => (
          <button
            key={m.id}
            onClick={() => pick(m.id)}
            disabled={mode === null}
            className={`rounded-md border px-3 py-2.5 text-left ${mode === m.id ? "border-sky-600 bg-sky-500/5" : "border-zinc-800 hover:border-zinc-700"}`}
          >
            <span className="block text-sm font-medium">{m.label}</span>
            <span className="block text-xs text-zinc-500">{m.text}</span>
          </button>
        ))}
      </div>
      {saved && <p className="text-xs text-emerald-400">Saved</p>}
      {error && <p className="text-sm text-red-300">{error}</p>}
    </section>
  );
}

// What the Brain learned from past steps: how each model size did on each kind
// of step, and what the router now does differently because of it.
function BrainLearningPanel() {
  const [data, setData] = useState<BrainLearning | null>(null);
  useEffect(() => {
    api.brainLearning().then(setData).catch(() => setData(null));
  }, []);
  if (!data) return null;
  const overrides = Object.entries(data.triage_overrides);
  const toolAgents = Object.keys({ ...(data.steps_by_agent ?? {}), ...(data.tool_use ?? {}) });
  return (
    <section className="mt-6 space-y-3 border-t border-zinc-800 pt-6">
      <div>
        <h3 className="text-base font-semibold">Brain: what it learned</h3>
        <p className="mt-1 text-sm text-zinc-400">
          Every step's result is saved. Once a smaller model reliably passes a kind of step, the Brain uses it (cheaper);
          if a model keeps failing one, it picks a bigger one. Only passes with real evidence count (a check command or
          the tests passed); a pass on the agent's word alone is listed but not counted.
        </p>
      </div>
      {data.stats.length === 0 ? (
        <p className="history-empty">Nothing yet. Run a few Brain plans and the results show up here.</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-zinc-800">
          <table className="w-full text-left text-sm">
            <thead className="bg-zinc-900 text-xs text-zinc-500">
              <tr>
                <th className="px-3 py-2 font-medium">Kind of step</th>
                <th className="px-3 py-2 font-medium">Model size</th>
                <th className="px-3 py-2 font-medium">Passed</th>
              </tr>
            </thead>
            <tbody>
              {data.stats.map((s) => (
                <tr key={`${s.step_type}-${s.difficulty}-${s.tier}`} className="border-t border-zinc-800">
                  <td className="px-3 py-2">{s.difficulty} {s.step_type}</td>
                  <td className="px-3 py-2 text-zinc-400">{s.tier}</td>
                  <td className="px-3 py-2">
                    {s.total > 0 ? (
                      <span className={s.passed / s.total >= 0.85 ? "text-emerald-300" : s.passed / s.total < 0.6 ? "text-red-300" : ""}>
                        {s.passed} of {s.total}
                      </span>
                    ) : (
                      <span className="text-zinc-500">nothing checked yet</span>
                    )}
                    {(s.unverified ?? 0) > 0 && (
                      <span className="ml-2 text-xs text-zinc-500" title="Passed on the agent's word only: not counted">
                        +{s.unverified} unchecked
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data.adjustments.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-5 text-sm text-zinc-300">
          {data.adjustments.map((a) => <li key={a}>{a}</li>)}
        </ul>
      )}
      {toolAgents.length > 0 && (
        <div className="text-xs text-zinc-500">
          <p>Code map and memory tools used by agents during Brain steps:</p>
          <ul className="mt-1 space-y-0.5">
            {toolAgents.map((agent) => {
              const tools = Object.entries(data.tool_use?.[agent] ?? {});
              return (
                <li key={agent}>
                  {agent}: {data.steps_by_agent?.[agent] ?? 0} step attempts,{" "}
                  {tools.length ? tools.map(([t, n]) => `${t} ×${n}`).join(", ") : "no tool calls"}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {overrides.length > 0 && (
        <p className="text-xs text-zinc-500">
          You changed the Brain's small/big call {overrides.reduce((n, [, v]) => n + v, 0)} times
          ({overrides.map(([k, v]) => `${k === "small_to_plan" ? "planned a small task" : "ran a big task directly"}: ${v}`).join(", ")}).
        </p>
      )}
    </section>
  );
}
