// The model picker for free models: every free model your keys can use, grouped
// by family (Llama, Qwen, DeepSeek...) like a model store. A card can hold the
// same model from several providers; open it and add the one you want.

import { useEffect, useMemo, useState } from "react";
import type { FreeChoice, FreeModel, FreeProviderInfo } from "../api/types";

interface Props {
  providers: FreeProviderInfo[];   // only connected ones: their models are the ones your keys can use
  only: string | null;             // open on one provider's models
  ladder: FreeChoice[];
  max: number;
  onAdd: (choice: FreeChoice) => void;
  onClose: () => void;
}

interface Group {
  key: string;
  name: string;
  family: string;
  models: FreeModel[];
}

// "Meta: Llama 3.3 70B Instruct" and "llama-3.3-70b-instruct" land on the same card.
function groupKey(m: FreeModel) {
  const base = m.name.replace(/^[^:/]+:\s*/, "").replace(/:free$/i, "");
  return base.toLowerCase().replace(/[\s_.-]+/g, " ").trim();
}

function familyColor(family: string) {
  let h = 0;
  for (const c of family) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `hsl(${h} 70% 62%)`;
}

export function formatContext(n: number | null) {
  if (!n) return null;
  return n >= 1000 ? `${Math.round(n / 1000)}k` : String(n);
}

export function FreeModelPicker({ providers, only, ladder, max, onAdd, onClose }: Props) {
  const [provider, setProvider] = useState<string | null>(only);
  const [family, setFamily] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [toolsOnly, setToolsOnly] = useState(false);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const labels = useMemo(() => Object.fromEntries(providers.map((p) => [p.id, p.label])), [providers]);
  const all = useMemo(
    () => providers.filter((p) => !provider || p.id === provider).flatMap((p) => p.models),
    [providers, provider],
  );

  const groups = useMemo(() => {
    const byKey = new Map<string, Group>();
    for (const m of all) {
      const key = groupKey(m);
      const g = byKey.get(key) ?? { key, name: m.name.replace(/^[^:/]+:\s*/, ""), family: m.family, models: [] };
      g.models.push(m);
      byKey.set(key, g);
    }
    return [...byKey.values()].sort((a, b) => a.family.localeCompare(b.family) || a.name.localeCompare(b.name));
  }, [all]);

  const families = useMemo(() => {
    const counts = new Map<string, number>();
    groups.forEach((g) => counts.set(g.family, (counts.get(g.family) ?? 0) + 1));
    return [...counts.entries()].sort((a, b) => (a[0] === "Other" ? 1 : b[0] === "Other" ? -1 : a[0].localeCompare(b[0])));
  }, [groups]);

  const q = search.trim().toLowerCase();
  const shown = groups.filter((g) =>
    (!family || g.family === family)
    && (!toolsOnly || g.models.some((m) => m.tools))
    && (!q || g.name.toLowerCase().includes(q) || g.models.some((m) => m.id.toLowerCase().includes(q))));

  const inList = (m: FreeModel) => ladder.some((c) => c.provider === m.provider && c.model === m.id);
  const full = ladder.length >= max;

  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog flex max-h-[88vh] flex-col" style={{ width: "min(64rem, 100%)" }}
        role="dialog" aria-modal="true" aria-labelledby="free-picker-title">
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-4">
          <div>
            <h2 id="free-picker-title" className="font-display text-xl font-bold tracking-tight">Model selection</h2>
            <p className="text-xs text-zinc-500">
              {all.length} free models {provider ? `your ${labels[provider]} key can use` : "your keys can use"} · {ladder.length} of {max} in your list
            </p>
          </div>
          <button onClick={onClose} aria-label="Close" className="px-2 text-2xl leading-none text-zinc-500 hover:text-zinc-200">×</button>
        </div>

        <div className="space-y-3 border-b border-zinc-800 px-5 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search models..."
              aria-label="Search models"
              className="min-w-0 flex-1 rounded-md border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-sm"
            />
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-zinc-400"
              title="Only models the provider says can call tools (needed later for a free coding agent)">
              <input type="checkbox" checked={toolsOnly} onChange={(e) => setToolsOnly(e.target.checked)} className="accent-sky-500" />
              Can use tools
            </label>
          </div>
          {providers.length > 1 && (
            <div className="flex flex-wrap gap-1.5 text-xs">
              <span className="self-center text-zinc-500">Provider:</span>
              {[null, ...providers.map((p) => p.id)].map((id) => (
                <button key={id ?? "all"} onClick={() => { setProvider(id); setFamily(null); }}
                  className={`rounded-md border px-2.5 py-1 ${provider === id ? "border-sky-600 bg-sky-500/10" : "border-zinc-700 hover:border-zinc-500"}`}>
                  {id ? labels[id] : "All my providers"}
                </button>
              ))}
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            <button onClick={() => setFamily(null)}
              className={`rounded-md border px-3 py-1 text-sm ${!family ? "border-sky-600 bg-sky-500/10" : "border-zinc-700 hover:border-zinc-500"}`}>
              All
            </button>
            {families.map(([f, n]) => (
              <button key={f} onClick={() => setFamily(f === family ? null : f)}
                className={`flex items-center gap-1.5 rounded-md border px-3 py-1 text-sm ${f === family ? "border-sky-600 bg-sky-500/10" : "border-zinc-700 hover:border-zinc-500"}`}>
                <span className="inline-block h-2.5 w-2.5" style={{ background: familyColor(f) }} />
                {f} <span className="text-xs text-zinc-500">{n}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          {all.length === 0 ? (
            <p className="history-empty">No models yet. Save a provider key first; its models load by themselves.</p>
          ) : shown.length === 0 ? (
            <p className="history-empty">No models match.</p>
          ) : (
            <div className="grid items-start gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {shown.map((g) => {
                const isOpen = open === g.key;
                const added = g.models.some(inList);
                const ctx = formatContext(Math.max(...g.models.map((m) => m.context ?? 0)));
                return (
                  <div key={g.key} className={`rounded-md border ${added ? "border-emerald-600/60" : "border-zinc-800"}`}>
                    <button onClick={() => setOpen(isOpen ? null : g.key)} aria-expanded={isOpen}
                      className="flex w-full items-center gap-3 px-3 py-3 text-left hover:bg-zinc-900/60">
                      <span className="grid h-7 w-7 shrink-0 place-items-center text-xs font-bold text-black"
                        style={{ background: familyColor(g.family) }}>{g.family.slice(0, 2)}</span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-medium" title={g.name}>{g.name}</span>
                        <span className="block truncate text-xs text-zinc-500">
                          {[...new Set(g.models.map((m) => labels[m.provider]))].join(" · ")}
                          {ctx && ` · ${ctx} context`}
                          {added && " · in your list"}
                        </span>
                      </span>
                      <span className={`text-zinc-500 transition ${isOpen ? "rotate-180" : ""}`}>⌄</span>
                    </button>
                    {isOpen && (
                      <ul className="space-y-1.5 border-t border-zinc-800 px-3 py-2.5">
                        {g.models.map((m) => (
                          <li key={`${m.provider}/${m.id}`} className="flex items-center gap-2 text-xs">
                            <span className="min-w-0 flex-1">
                              <span className="block font-medium text-zinc-200">{labels[m.provider]}</span>
                              <span className="block truncate font-mono text-zinc-500" title={m.id}>{m.id}</span>
                              <span className="text-zinc-500">
                                {formatContext(m.context) ? `${formatContext(m.context)} context` : "context not listed"}
                                {m.tools === true && " · can use tools"}
                                {m.tools === false && " · no tools"}
                              </span>
                            </span>
                            {inList(m) ? (
                              <span className="text-emerald-400">Added ✓</span>
                            ) : (
                              <button onClick={() => onAdd({ provider: m.provider, model: m.id })} disabled={full}
                                title={full ? `Your list holds at most ${max} models` : "Add to your list"}
                                className="rounded-md bg-sky-600 px-2.5 py-1 font-medium hover:bg-sky-500 disabled:opacity-40">
                                Add
                              </button>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
