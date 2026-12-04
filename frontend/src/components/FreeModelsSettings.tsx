// Settings: free models. AI-Hub's small jobs (handoff summaries, the Brain's
// triage check and planner, app guides) try free models first, using YOUR OWN
// free-tier keys (Groq, OpenRouter...) or your own server (Ollama...). If every
// free model is resting or fails, AI-Hub falls back to the summary model / your
// own agent, so a job never gets stuck.

import { useEffect, useState } from "react";
import { api, errorText } from "../api/client";
import type { FreeChoice, FreeLimit, FreeProviderInfo, FreeSettings, FreeTest, FreeView } from "../api/types";
import { FreeModelPicker } from "./FreeModelPicker";

const MAX_MODELS = 8;

const JOBS: { id: string; title: string; text: string }[] = [
  { id: "handoff", title: "Handoff summaries", text: "The summary a new agent gets when you switch agents mid-run." },
  { id: "triage", title: "Brain triage", text: "The quick \"is this task small or big?\" check." },
  { id: "planning", title: "Brain planning", text: "Splitting a big task into steps. Needs a capable model (70B-class or better)." },
  { id: "guide", title: "App guides", text: "The beginner guide and command forms of connected apps." },
];

function limitText(limit: FreeLimit | undefined): { text: string; tone: string } | null {
  if (!limit) return null;
  const now = Date.now() / 1000;
  if (limit.cooldown_until && limit.cooldown_until > now) {
    return { text: `resting ${Math.ceil(limit.cooldown_until - now)}s · ${limit.last_error ?? "rate limit"}`, tone: "text-amber-300" };
  }
  if (limit.last_error) return { text: `last try failed: ${limit.last_error}`, tone: "text-red-300" };
  if (limit.remaining_requests !== null) return { text: `${limit.remaining_requests.toLocaleString()} requests left`, tone: "text-emerald-400" };
  if (limit.last_ok_at) return { text: "worked last time", tone: "text-emerald-400" };
  return null;
}

export function FreeModelsSettings() {
  const [view, setView] = useState<FreeView | null>(null);
  const [form, setForm] = useState<FreeSettings | null>(null);
  const [dirty, setDirty] = useState(false);
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [test, setTest] = useState<FreeTest | null>(null);
  // The model picker: closed (null), all connected providers ("all") or one provider.
  const [picker, setPicker] = useState<string | null>(null);

  useEffect(() => {
    api.free().then((v) => {
      setView(v);
      setForm(v.settings);
    }).catch((e) => setError(errorText(e)));
  }, []);

  if (!view || !form) {
    return error ? <p className="text-sm text-red-300">{error}</p> : null;
  }

  const providers = Object.fromEntries(view.providers.map((p) => [p.id, p]));
  const modelName = (c: FreeChoice) =>
    providers[c.provider]?.models.find((m) => m.id === c.model)?.name ?? c.model;

  function update(patch: Partial<FreeSettings>) {
    setForm((f) => (f ? { ...f, ...patch } : f));
    setDirty(true);
    setSaved(false);
    setTest(null);
  }

  // Keys, model lists and the server address are saved right away; keep the
  // unsaved parts of the form (list order, jobs...) as they are.
  function applyView(v: FreeView, keepForm = true) {
    setView(v);
    if (!keepForm) setForm(v.settings);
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

  function move(i: number, by: number) {
    const ladder = [...form!.ladder];
    const j = i + by;
    if (j < 0 || j >= ladder.length) return;
    [ladder[i], ladder[j]] = [ladder[j], ladder[i]];
    update({ ladder });
  }

  const usableCount = form.ladder.filter((c) => {
    const p = providers[c.provider];
    return p && (p.id === "custom" ? Boolean(form.custom_base_url) : p.key_saved);
  }).length;

  return (
    <section className="mt-6 space-y-5 border-t border-zinc-800 pt-6">
      <div>
        <h3 className="text-base font-semibold">Free models</h3>
        <p className="mt-1 text-sm text-zinc-400">
          AI-Hub's small jobs try free models first, so they cost you nothing. You use your own free-tier keys (each
          provider gives them out free) or your own server. If every free model is busy or fails, AI-Hub uses the
          summary model above or your own agent, so nothing gets stuck.
        </p>
      </div>

      <label className="flex cursor-pointer items-center gap-3 rounded-md border border-zinc-800 px-3 py-2.5">
        <input type="checkbox" checked={form.enabled} onChange={(e) => update({ enabled: e.target.checked })}
          className="accent-sky-500" />
        <span>
          <span className="text-sm font-medium">Use free models first</span>
          <span className="block text-xs text-zinc-500">
            {form.enabled ? `${usableCount} of ${form.ladder.length} models in your list are ready` : "Off: small jobs use the summary model / your agent"}
          </span>
        </span>
      </label>

      {!view.keyring_available && (
        <p className="rounded bg-amber-500/10 px-2 py-1.5 text-xs text-amber-300">
          Saving keys needs the keyring package. In the backend folder run: pip install -e .
        </p>
      )}

      {/* 1. providers */}
      <div className="space-y-2">
        <h4 className="text-sm font-semibold">1. Connect providers</h4>
        {view.providers.map((p) => (
          <ProviderRow
            key={p.id}
            provider={p}
            busy={busy}
            keyValue={keys[p.id] ?? ""}
            onKeyChange={(v) => setKeys((k) => ({ ...k, [p.id]: v }))}
            baseUrl={form.custom_base_url ?? ""}
            onSaveKey={() => run(`key-${p.id}`, async () => {
              applyView(await api.saveFreeKey(p.id, (keys[p.id] ?? "").trim()));
              setKeys((k) => ({ ...k, [p.id]: "" }));
              const v = await api.refreshFreeModels(p.id);   // load its models straight away
              applyView(v);
              const loaded = v.providers.find((x) => x.id === p.id);
              if (loaded && loaded.models.length > 0 && form.ladder.length < MAX_MODELS) setPicker(p.id);
            })}
            onPick={() => setPicker(p.id)}
            onRemoveKey={() => run(`key-${p.id}`, async () => applyView(await api.deleteFreeKey(p.id)))}
            onRefresh={() => run(`models-${p.id}`, async () => applyView(await api.refreshFreeModels(p.id)))}
            onSaveUrl={(url) => run("url", async () => {
              const v = await api.saveFree({ ...form, custom_base_url: url.trim() || null });
              setForm(v.settings);
              setView(v);
              setDirty(false);
              if (url.trim()) applyView(await api.refreshFreeModels("custom"));
            })}
          />
        ))}
      </div>

      {/* 2. the list */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <h4 className="text-sm font-semibold">2. Your free models <span className="font-normal text-zinc-500">(tried top to bottom)</span></h4>
          <button onClick={() => setPicker("all")} disabled={form.ladder.length >= MAX_MODELS}
            className="rounded-md bg-zinc-700 px-3 py-1.5 text-sm hover:bg-zinc-600 disabled:opacity-40">
            + Add models
          </button>
        </div>
        {form.ladder.length === 0 ? (
          <p className="history-empty">
            No models yet. Connect a provider, then add models. Tip: put a big model first (e.g. a 70B Llama or
            gpt-oss-120b) and a small, fast one after it.
          </p>
        ) : (
          <ol className="space-y-1.5">
            {form.ladder.map((c, i) => {
              const p = providers[c.provider];
              const lim = limitText(view.limits[`${c.provider}/${c.model}`]);
              const ready = p && (p.id === "custom" ? Boolean(form.custom_base_url) : p.key_saved);
              return (
                <li key={`${c.provider}/${c.model}`} className="flex items-center gap-2 rounded-md border border-zinc-800 px-3 py-2">
                  <span className="w-5 text-center text-xs font-semibold text-zinc-500">{i + 1}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{modelName(c)}</span>
                    <span className="block truncate text-xs text-zinc-500">
                      {p?.label ?? c.provider} · <span className="font-mono">{c.model}</span>
                      {!ready && <span className="text-amber-300"> · {p?.id === "custom" ? "no server address" : "no key saved"}</span>}
                      {lim && <span className={lim.tone}> · {lim.text}</span>}
                    </span>
                  </span>
                  <button onClick={() => run(`try-${i}`, async () => setTest(await api.testFree(c)))} disabled={busy !== null}
                    className="rounded border border-zinc-700 px-2 py-0.5 text-xs hover:border-zinc-500 disabled:opacity-40">
                    {busy === `try-${i}` ? "..." : "Try"}
                  </button>
                  <button onClick={() => move(i, -1)} disabled={i === 0} aria-label="Move up"
                    className="px-1 text-zinc-400 hover:text-zinc-100 disabled:opacity-30">↑</button>
                  <button onClick={() => move(i, 1)} disabled={i === form.ladder.length - 1} aria-label="Move down"
                    className="px-1 text-zinc-400 hover:text-zinc-100 disabled:opacity-30">↓</button>
                  <button onClick={() => update({ ladder: form.ladder.filter((_, j) => j !== i) })} aria-label="Remove"
                    className="px-1 text-zinc-500 hover:text-red-300">✕</button>
                </li>
              );
            })}
          </ol>
        )}
      </div>

      {/* 3. jobs */}
      <div className="space-y-2">
        <h4 className="text-sm font-semibold">3. Use them for</h4>
        <div className="grid gap-2 sm:grid-cols-2">
          {JOBS.map((j) => (
            <label key={j.id} className="flex cursor-pointer items-start gap-2.5 rounded-md border border-zinc-800 px-3 py-2">
              <input type="checkbox" checked={form.jobs[j.id] ?? true} className="mt-1 accent-sky-500"
                onChange={(e) => update({ jobs: { ...form.jobs, [j.id]: e.target.checked } })} />
              <span>
                <span className="text-sm font-medium">{j.title}</span>
                <span className="block text-xs text-zinc-500">{j.text}</span>
              </span>
            </label>
          ))}
        </div>
        <label className="flex cursor-pointer items-start gap-2.5 px-1 pt-1">
          <input type="checkbox" checked={form.fallback} className="mt-1 accent-sky-500"
            onChange={(e) => update({ fallback: e.target.checked })} />
          <span className="text-sm">
            If every free model fails, use the summary model / my own agent
            <span className="block text-xs text-zinc-500">
              Off: the job uses only free models (a handoff then gets the plain template; triage falls back to its rules).
            </span>
          </span>
        </label>
      </div>

      {error && <p className="rounded bg-red-500/10 px-3 py-2 text-sm text-red-300">{error}</p>}

      {test && (
        <div className={`rounded-md border px-3 py-2.5 text-sm ${test.ok ? "border-emerald-500/30 bg-emerald-500/5" : "border-red-500/30 bg-red-500/5"}`}>
          <p className={`text-xs font-semibold ${test.ok ? "text-emerald-300" : "text-red-300"}`}>
            {test.ok ? `Works · ${test.used} · ${((test.duration_ms ?? 0) / 1000).toFixed(1)}s` : `Didn't work${test.used ? ` · ${test.used}` : ""}`}
          </p>
          <p className="mt-1 whitespace-pre-wrap text-zinc-300">{test.ok ? test.answer : test.error}</p>
          {test.tried.length > 0 && (
            <ul className="mt-1.5 list-disc pl-5 text-xs text-zinc-500">
              {test.tried.map((t) => <li key={t}>Skipped {t}</li>)}
            </ul>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <button
          onClick={() => run("save", async () => {
            const v = await api.saveFree(form);
            setView(v);
            setForm(v.settings);
            setDirty(false);
            setSaved(true);
          })}
          disabled={busy !== null}
          className="rounded-md bg-sky-600 px-4 py-2 text-sm font-medium hover:bg-sky-500 disabled:opacity-40"
        >
          Save free models
        </button>
        <button
          onClick={() => run("test", async () => {
            if (dirty) {
              const v = await api.saveFree(form);
              setView(v);
              setDirty(false);
            }
            setTest(await api.testFree({}));
            setView(await api.free());
          })}
          disabled={busy !== null || form.ladder.length === 0}
          className="rounded-md border border-zinc-700 px-4 py-2 text-sm hover:border-zinc-500 disabled:opacity-40"
        >
          {busy === "test" ? "Testing..." : "Test the list"}
        </button>
        {saved && !dirty && <span className="text-xs text-emerald-400">Saved</span>}
        {dirty && <span className="text-xs text-amber-300">Unsaved changes</span>}
      </div>

      {picker && (
        <FreeModelPicker
          providers={view.providers.filter((p) => (p.id === "custom" ? Boolean(form.custom_base_url) : p.key_saved))}
          only={picker === "all" ? null : picker}
          ladder={form.ladder}
          max={MAX_MODELS}
          onAdd={(c) => update({ ladder: [...form.ladder, c] })}
          onClose={() => setPicker(null)}
        />
      )}
    </section>
  );
}

interface RowProps {
  provider: FreeProviderInfo;
  busy: string | null;
  keyValue: string;
  onKeyChange: (v: string) => void;
  baseUrl: string;
  onSaveKey: () => void;
  onRemoveKey: () => void;
  onRefresh: () => void;
  onSaveUrl: (url: string) => void;
  onPick: () => void;
}

function ProviderRow({ provider: p, busy, keyValue, onKeyChange, baseUrl, onSaveKey, onRemoveKey, onRefresh, onSaveUrl, onPick }: RowProps) {
  const [open, setOpen] = useState(false);
  const [url, setUrl] = useState(baseUrl);
  useEffect(() => setUrl(baseUrl), [baseUrl]);
  const connected = p.id === "custom" ? Boolean(baseUrl) : p.key_saved;
  const status = connected
    ? p.fetched_at ? `${p.models.length} free models` : "connected"
    : p.id === "custom" ? "no address" : "no key";

  return (
    <div className="rounded-md border border-zinc-800">
      <div className="flex items-center gap-2 px-3 py-2 hover:bg-zinc-900/60">
        <button onClick={() => setOpen(!open)} aria-expanded={open}
          className="flex min-w-0 flex-1 items-center gap-3 text-left">
          <span className={`h-2 w-2 shrink-0 ${connected ? "bg-emerald-400" : "bg-zinc-600"}`} />
          <span className="flex-1 truncate text-sm font-medium">{p.label}</span>
          <span className={`text-xs ${connected ? "text-emerald-400" : "text-zinc-500"}`}>{status}</span>
        </button>
        {connected && p.models.length > 0 ? (
          <button onClick={onPick} className="rounded-md bg-sky-600 px-2.5 py-1 text-xs font-medium hover:bg-sky-500">
            Choose models
          </button>
        ) : p.id !== "custom" ? (
          <a href={p.signup_url} target="_blank" rel="noreferrer"
            onClick={() => setOpen(true)}
            title={`Opens ${p.label} in a new tab: create a key there, copy it, then paste it here`}
            className="rounded-md border border-sky-600 px-2.5 py-1 text-xs font-medium text-sky-300 hover:bg-sky-500/10">
            Get API key ↗
          </a>
        ) : null}
        <button onClick={() => setOpen(!open)} aria-label={open ? "Close" : "Open"}
          className={`px-1 text-zinc-500 transition ${open ? "rotate-180" : ""}`}>⌄</button>
      </div>
      {open && (
        <div className="space-y-2 border-t border-zinc-800 px-3 py-2.5">
          <p className="text-xs text-zinc-500">
            {p.note}{" "}
            <a href={p.signup_url} target="_blank" rel="noreferrer" className="text-sky-400 hover:text-sky-300">
              {p.id === "custom" ? "Get Ollama ↗" : p.key_saved ? "Manage keys ↗" : "Get a free key ↗"}
            </a>
          </p>
          {!p.key_saved && p.id !== "custom" && (
            <p className="text-xs text-zinc-400">
              1. Click <b>Get API key</b> (opens {p.label} in a new tab) · 2. sign in and create a key · 3. copy it, paste
              it below and click <b>Save key</b>. Then you pick from the models your key can use.
            </p>
          )}
          {p.id === "custom" && (
            <div className="flex gap-2">
              <input value={url} onChange={(e) => setUrl(e.target.value)} aria-label="Server address"
                placeholder="http://localhost:11434/v1"
                className="min-w-0 flex-1 rounded-md border border-zinc-700 bg-zinc-900 px-3 py-1.5 font-mono text-sm" />
              <button onClick={() => onSaveUrl(url)} disabled={busy !== null || url === baseUrl}
                className="rounded-md bg-zinc-700 px-3 text-sm hover:bg-zinc-600 disabled:opacity-40">
                Save address
              </button>
            </div>
          )}
          <div className="flex gap-2">
            <input type="password" autoComplete="off" aria-label={`${p.label} key`} value={keyValue}
              onChange={(e) => onKeyChange(e.target.value)}
              placeholder={p.key_saved ? "Saved. Enter a new key to replace it" : p.needs_key ? "Paste your key" : "Key (optional)"}
              className="min-w-0 flex-1 rounded-md border border-zinc-700 bg-zinc-900 px-3 py-1.5 font-mono text-sm" />
            <button onClick={onSaveKey} disabled={keyValue.trim().length < 8 || busy !== null}
              className="rounded-md bg-zinc-700 px-3 text-sm hover:bg-zinc-600 disabled:opacity-40">
              {busy === `key-${p.id}` ? "Saving..." : "Save key"}
            </button>
            {p.key_saved && (
              <button onClick={onRemoveKey} disabled={busy !== null}
                className="rounded-md border border-zinc-700 px-3 text-sm hover:border-red-500 hover:text-red-300">
                Remove
              </button>
            )}
          </div>
          <div className="flex items-center justify-between text-xs">
            <span className="text-zinc-500">
              {p.error ? <span className="text-red-300">{p.error}</span>
                : p.fetched_at ? `${p.models.length} free chat models found` : "Models not loaded yet"}
            </span>
            <button onClick={onRefresh} disabled={!connected || busy !== null}
              className="text-sky-400 hover:text-sky-300 disabled:opacity-40">
              {busy === `models-${p.id}` ? "Loading..." : p.fetched_at ? "Reload models" : "Load models"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
