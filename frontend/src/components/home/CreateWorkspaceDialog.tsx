// Create a workspace: pick the product's repo folder, name it, pick a color.

import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../../api/client";
import type { FolderCheck, Workspace, WorkspaceColor } from "../../api/types";
import { WORKSPACE_COLORS, tint } from "../../lib/theme";

interface Props {
  onClose: () => void;
  onCreated: (ws: Workspace) => void;
}

// Git answers "D:/x", the user types "D:\\x\\": compare them as the same kind of path.
const samePath = (a: string, b: string) =>
  a.trim().replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase() === b.trim().replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();

const folderName = (path: string) => path.replace(/[\\/]+$/, "").split(/[\\/]/).pop() ?? "";

export function CreateWorkspaceDialog({ onClose, onCreated }: Props) {
  const [repoPath, setRepoPath] = useState("");
  const [name, setName] = useState("");
  const [nameTouched, setNameTouched] = useState(false);
  const [testCommand, setTestCommand] = useState("");
  const [color, setColor] = useState<WorkspaceColor | null>(null);
  const [busy, setBusy] = useState(false);
  const [check, setCheck] = useState<FolderCheck | null>(null);
  const [setupGit, setSetupGit] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const first = useRef<HTMLInputElement>(null);

  useEffect(() => {
    first.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // Check the folder as it's typed or picked: is it a Git repo, or should AI-Hub set one up?
  useEffect(() => {
    const path = repoPath.trim();
    setCheck(null);
    if (!path) return;
    let stale = false;
    const timer = setTimeout(() => {
      api.checkFolder(path).then((c) => !stale && setCheck(c)).catch(() => {});
    }, 350);
    return () => { stale = true; clearTimeout(timer); };
  }, [repoPath]);

  const needsSetup = check?.state === "no_git" || check?.state === "no_commits";
  const blocked = check?.state === "git_missing" || check?.state === "missing" || check?.state === "broken";

  function setFolder(path: string) {
    setRepoPath(path);
    if (!nameTouched) setName(folderName(path));
  }

  async function browse() {
    try {
      const { path } = await api.pickFolder(repoPath, "Choose your product's repository folder");
      if (path) setFolder(path);
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function create(e?: React.FormEvent) {
    e?.preventDefault();
    if (!repoPath.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      onCreated(await api.createWorkspace({
        repo_path: repoPath.trim(), name: name.trim() || null, test_command: testCommand.trim() || null, color,
        setup_git: needsSetup && setupGit,
      }));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const input = "w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2.5 text-sm transition focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/20";

  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <form className="dialog" onSubmit={create} role="dialog" aria-modal="true" aria-labelledby="new-ws-title">
        <div className="space-y-1.5 px-6 pt-6">
          <h2 id="new-ws-title" className="font-display text-2xl font-bold tracking-tight">New workspace</h2>
          <p className="text-sm leading-relaxed text-zinc-400">
            A workspace is one product. Point it at the product's Git folder; every chat you start inside it works there.
          </p>
        </div>

        <div className="space-y-4 px-6 py-5">
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">Repository folder</span>
            <div className="flex gap-2">
              <input ref={first} value={repoPath} onChange={(e) => setFolder(e.target.value)}
                placeholder="D:\projects\my-shop" className={`${input} font-mono`} />
              <button type="button" onClick={browse} className="workspace-button shrink-0">Browse…</button>
            </div>
            {!check && (
              <span className="block text-xs text-zinc-500">Any project folder. It doesn't need to use Git.</span>
            )}
            {check?.state === "ready" && (
              <span className="block text-xs text-emerald-400">
                {check.managed ? "Ready. AI-Hub keeps local save points here." : "Ready: a Git project."}
                {check.root && samePath(check.root, repoPath) === false && (
                  <span className="block text-zinc-400">This folder is inside the Git project <span className="font-mono">{check.root}</span>; the workspace uses that folder.</span>
                )}
              </span>
            )}
            {check?.state === "missing" && <span className="block text-xs text-red-300">That folder doesn't exist.</span>}
            {check?.state === "broken" && <span className="block text-xs text-red-300">Git can't read this folder's repository: {check.error}</span>}
            {check?.state === "git_missing" && (
              <span className="block text-xs text-amber-300">
                AI-Hub needs Git, and it isn't installed. Install it with <code className="font-mono">winget install --id Git.Git -e</code>{" "}
                or from <a href="https://git-scm.com/downloads" target="_blank" rel="noreferrer" className="underline">git-scm.com</a>, then restart AI-Hub.
              </span>
            )}
            {needsSetup && (
              <label className="mt-1 flex cursor-pointer items-start gap-2.5 rounded-lg border border-sky-600/50 bg-sky-500/5 px-3 py-2.5">
                <input type="checkbox" checked={setupGit} onChange={(e) => setSetupGit(e.target.checked)} className="mt-0.5 accent-sky-500" />
                <span className="text-xs text-zinc-300">
                  <span className="block text-sm font-medium text-zinc-100">
                    {check?.state === "no_git" ? "Set it up for me (recommended)" : "Make the first save point for me"}
                  </span>
                  {check?.state === "no_git"
                    ? "This folder doesn't use Git yet. AI-Hub keeps local save points in a hidden .git folder, so every run works on a safe copy and Keep puts the changes straight into your folder. Your files aren't changed, and nothing is uploaded anywhere."
                    : "This Git repo has no commits yet. AI-Hub saves the current files as the starting point."}
                </span>
              </label>
            )}
          </label>

          <label className="block space-y-1.5">
            <span className="text-sm font-medium">Name</span>
            <input value={name} onChange={(e) => { setName(e.target.value); setNameTouched(true); }}
              placeholder="My shop" className={input} />
          </label>

          <label className="block space-y-1.5">
            <span className="text-sm font-medium">Test command <span className="font-normal text-zinc-500">(optional)</span></span>
            <input value={testCommand} onChange={(e) => setTestCommand(e.target.value)}
              placeholder="pytest -q   or   npm test" className={`${input} font-mono`} />
            <span className="block text-xs text-zinc-500">AI-Hub runs it to check the agents' work.</span>
          </label>

          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">Color</legend>
            <div className="flex flex-wrap gap-2">
              {(Object.keys(WORKSPACE_COLORS) as WorkspaceColor[]).map((c) => (
                <button key={c} type="button" onClick={() => setColor(c)} aria-label={c} aria-pressed={color === c}
                  style={tint(WORKSPACE_COLORS[c])}
                  className={`h-8 w-8 rounded-lg border-2 transition ${color === c ? "scale-110 border-white" : "border-transparent hover:scale-105"}`}>
                  <span className="block h-full w-full rounded-md" style={{ background: WORKSPACE_COLORS[c], boxShadow: `0 0 14px -2px ${WORKSPACE_COLORS[c]}` }} />
                </button>
              ))}
            </div>
          </fieldset>

          {error && <p role="alert" className="whitespace-pre-wrap rounded-lg bg-red-500/10 px-3 py-2 text-sm text-red-300">{error}</p>}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-zinc-800 px-6 py-4">
          <button type="button" onClick={onClose} className="ghost-button border-transparent">Cancel</button>
          <button type="submit" disabled={!repoPath.trim() || busy || blocked || (needsSetup && !setupGit)} className="run-button">
            {busy ? (needsSetup && setupGit ? "Setting up..." : "Creating...") : needsSetup && setupGit ? "Set up and create" : "Create workspace"}
          </button>
        </div>
      </form>
    </div>
  );
}
