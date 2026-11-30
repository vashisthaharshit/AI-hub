import { useEffect, useMemo, useRef, useState } from "react";
import { api, errorText } from "../../api/client";
import type { KnowledgeEdgeKind, KnowledgeGraph, KnowledgeNode, KnowledgeNodeKind, Workspace } from "../../api/types";

const nodeTypes: Record<KnowledgeNodeKind, { label: string; color: string }> = {
  file: { label: "Files", color: "#8fb4ff" },
  test: { label: "Tests", color: "#5be0a0" },
  route: { label: "API routes", color: "#ffb370" },
  symbol: { label: "Functions and classes", color: "#c8bdff" },
};
const kinds = Object.keys(nodeTypes) as KnowledgeNodeKind[];
const relationships: KnowledgeEdgeKind[] = ["imports", "defines", "calls", "handles", "requests", "tested by"];
const relationshipLabels: Record<KnowledgeEdgeKind, string> = {
  imports: "Imports", defines: "Defines", calls: "Calls", handles: "Route handled by",
  requests: "Page calls route", "tested by": "Tested by",
};
const initialKinds: KnowledgeNodeKind[] = ["file", "test", "route"];
type Point = { x: number; y: number };
type Camera = Point & { scale: number };

// The code map: how the files, functions, API routes and tests of a workspace's
// repo connect (built by code in brain/graph.py, no AI call). Opened from the
// top bar in Manual and Brain.
export function KnowledgeGraphControl({ workspace }: { workspace: Workspace }) {
  const [graph, setGraph] = useState<KnowledgeGraph | null>(null);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  async function build() {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError("");
    try {
      const result = await api.knowledgeGraph(workspace.id, controller.signal);
      if (!controller.signal.aborted) setGraph(result);
    } catch (err) {
      if (!controller.signal.aborted) setError(errorText(err));
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  return (
    <>
      <button type="button" className="workspace-button" title="See how the files, functions, routes and tests connect"
        onClick={() => { setOpen(true); if (!graph && !loading) void build(); }}>
        <svg width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
          <circle cx="4.5" cy="5" r="2" /><circle cx="15.5" cy="5" r="2" /><circle cx="10" cy="15" r="2" />
          <path d="M6.3 6 8.8 13.3M13.7 6 11.2 13.3M6.5 5h7" strokeLinecap="round" />
        </svg>
        <span className="hide-md">Code map</span>
      </button>
      {open && (
        <GraphDialog graph={graph} workspace={workspace.name} loading={loading} error={error}
          onBuild={build} onClose={() => setOpen(false)} />
      )}
    </>
  );
}

function GraphDialog({ graph, workspace, loading, error, onBuild, onClose }: {
  graph: KnowledgeGraph | null; workspace: string; loading: boolean; error: string;
  onBuild: () => void; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);
  return (
    <dialog ref={dialog} className="knowledge-dialog" aria-labelledby="knowledge-title"
      onCancel={(event) => { event.preventDefault(); onClose(); }}>
      <header className="knowledge-header">
        <div>
          <h2 id="knowledge-title">Code map</h2>
          <p>
            {graph
              ? `${workspace}: ${graph.nodes.length.toLocaleString()} files, functions, routes and tests, with ${graph.edges.length.toLocaleString()} links between them`
              : `How the files, functions, routes and tests in ${workspace} connect`}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {graph && <button className="workspace-button" disabled={loading} onClick={onBuild}>{loading ? "Updating…" : "Update"}</button>}
          <button className="workspace-button" onClick={onClose} autoFocus>Close</button>
        </div>
      </header>
      {error && (
        <div className="knowledge-empty">
          <p className="knowledge-alert" role="alert">Couldn't build the code map: {error}</p>
          <button className="workspace-button mt-3" onClick={onBuild}>Try again</button>
        </div>
      )}
      {!graph && !error && <p className="knowledge-empty thinking">Reading the repo and linking imports, calls, routes and tests…</p>}
      {graph && graph.nodes.length === 0 && (
        <p className="knowledge-empty">No Python, JavaScript or TypeScript files were found in this workspace.</p>
      )}
      {graph && graph.nodes.length > 0 && <GraphExplorer graph={graph} />}
    </dialog>
  );
}

function GraphExplorer({ graph }: { graph: KnowledgeGraph }) {

  const viewport = useRef<SVGSVGElement>(null);
  const drag = useRef<{ point: Point; camera: Camera; moved: boolean } | null>(null);
  const sizeRef = useRef({ width: 800, height: 550 });
  const [size, setSize] = useState(sizeRef.current);
  const [enabled, setEnabled] = useState(initialKinds);
  const [links, setLinks] = useState(relationships);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [centerAfterFilter, setCenterAfterFilter] = useState<string | null>(null);
  const [camera, setCamera] = useState<Camera | null>(null);

  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      if (!width || !height) return;
      const previous = sizeRef.current;
      sizeRef.current = { width, height };
      setSize(sizeRef.current);
      setCamera((current) => current && ({
        ...current, x: current.x + (width - previous.width) / 2, y: current.y + (height - previous.height) / 2,
      }));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [graph.nodes.length > 0]);

  const byId = useMemo(() => new Map(graph.nodes.map((node) => [node.id, node])), [graph]);
  useEffect(() => {
    if (selected && !byId.has(selected)) setSelected(null);
  }, [byId, selected]);
  const matches = useMemo(() => {
    const value = query.trim().toLowerCase();
    return value ? graph.nodes.filter((node) => `${node.label} ${node.path}`.toLowerCase().includes(value)) : [];
  }, [graph, query]);

  const positions = useMemo(() => {
    const shown = graph.nodes.filter((node) => enabled.includes(node.kind));
    const folderOf = (path: string, depth: number) => {
      const parts = path.split("/");
      return parts.length > 1 ? parts.slice(0, Math.min(depth, parts.length - 1)).join("/") : "(repo root)";
    };
    // One box per top folder; a folder holding most of the repo is split one level deeper.
    const byTop = new Map<string, KnowledgeNode[]>();
    for (const node of shown) {
      const key = folderOf(node.path, 1);
      byTop.set(key, [...(byTop.get(key) ?? []), node]);
    }
    const folders = new Map<string, KnowledgeNode[]>();
    for (const [top, nodes] of byTop) {
      if (nodes.length > Math.max(40, shown.length * .4)) {
        for (const node of nodes) {
          const key = folderOf(node.path, 2);
          folders.set(key, [...(folders.get(key) ?? []), node]);
        }
      } else folders.set(top, nodes);
    }
    const order = (node: KnowledgeNode) => kinds.indexOf(node.kind);
    const cellW = 112, cellH = 54, pad = 40, gap = 48;
    const sorted = [...folders].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
    const rowWidth = Math.max(900, Math.sqrt(shown.length) * cellW * 1.6);
    const points = new Map<string, Point>();
    const groups: { key: string; x: number; y: number; width: number; height: number; count: number }[] = [];
    let x = 0, y = 0, rowHeight = 0, width = 0;
    for (const [key, nodes] of sorted) {
      nodes.sort((a, b) => order(a) - order(b) || a.path.localeCompare(b.path) || a.label.localeCompare(b.label));
      const columns = Math.max(1, Math.ceil(Math.sqrt(nodes.length / 1.4)));
      const w = columns * cellW + pad;
      const h = Math.ceil(nodes.length / columns) * cellH + pad + 18;
      if (x > 0 && x + w > rowWidth) { x = 0; y += rowHeight + gap; rowHeight = 0; }
      groups.push({ key, x, y, width: w, height: h, count: nodes.length });
      nodes.forEach((node, i) => points.set(node.id, {
        x: x + pad / 2 + cellW / 2 + (i % columns) * cellW,
        y: y + pad / 2 + 26 + Math.floor(i / columns) * cellH,
      }));
      x += w + gap;
      width = Math.max(width, x - gap);
      rowHeight = Math.max(rowHeight, h);
    }
    return { points, groups, width: Math.max(100, width), height: Math.max(100, y + rowHeight) };
  }, [enabled, graph]);

  const visibleEdges = useMemo(() => graph.edges.filter(({ source, target, kind }) =>
    positions.points.has(source) && positions.points.has(target) && links.includes(kind)), [graph, positions, links]);
  const inspected = selected ? byId.get(selected) : undefined;
  const incident = useMemo(() => graph.edges.filter((edge) => links.includes(edge.kind) &&
    (edge.source === selected || edge.target === selected)), [graph, links, selected]);
  const neighbors = new Set(incident.map((edge) => edge.source === selected ? edge.target : edge.source));
  const fit = Math.min(1.25, (size.width - 20) / positions.width, (size.height - 20) / positions.height);
  const scale = Math.max(.025, fit);
  const view = camera ?? { scale, x: (size.width - positions.width * scale) / 2, y: (size.height - positions.height * scale) / 2 };
  const onScreen = (point: Point) => {
    const x = view.x + point.x * view.scale;
    const y = view.y + point.y * view.scale;
    return x > -90 && x < size.width + 90 && y > -50 && y < size.height + 50;
  };

  useEffect(() => {
    const point = centerAfterFilter ? positions.points.get(centerAfterFilter) : undefined;
    if (!point) return;
    setCamera({ scale: 1, x: size.width / 2 - point.x, y: size.height / 2 - point.y });
    setCenterAfterFilter(null);
  }, [centerAfterFilter, positions, size]);

  function inspect(id: string, center = false) {
    const node = byId.get(id);
    if (!node) return;
    setSelected(id);
    const point = positions.points.get(id);
    if (!point) {
      setEnabled((current) => current.includes(node.kind) ? current : [...current, node.kind]);
      setCamera(null);
      if (center) setCenterAfterFilter(id);
    } else if (center) {
      const scale = Math.max(view.scale, 1);
      setCamera({ scale, x: size.width / 2 - point.x * scale, y: size.height / 2 - point.y * scale });
    }
  }

  function zoom(factor: number, x = size.width / 2, y = size.height / 2) {
    const scale = Math.min(4, Math.max(.025, view.scale * factor));
    const ratio = scale / view.scale;
    setCamera({ scale, x: x - (x - view.x) * ratio, y: y - (y - view.y) * ratio });
  }

  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    function onWheel(event: WheelEvent) {
      event.preventDefault();
      const box = element!.getBoundingClientRect();
      zoom(Math.exp(-event.deltaY * .002), event.clientX - box.left, event.clientY - box.top);
    }
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  });

  return (
        <div className="knowledge-grid">
          <aside className="knowledge-filters">
            <label className="field">Find a node
              <input type="search" className="field-input" placeholder="Name, route, or path" value={query}
                onChange={(event) => setQuery(event.target.value)} />
            </label>
            {query.trim() && (
              <div className="knowledge-results" aria-label="Search results">
                {matches.length ? matches.slice(0, 30).map((node) => (
                  <button key={node.id} onClick={() => inspect(node.id, true)} aria-pressed={selected === node.id}>
                    <span>{node.label}</span><small>{node.path}</small>
                  </button>
                )) : <p>No matching nodes.</p>}
                {matches.length > 30 && <p>Showing 30 of {matches.length} matches. Refine your search for more.</p>}
              </div>
            )}
            <fieldset>
              <legend>Node types</legend>
              {kinds.map((kind) => (
                <label key={kind}>
                  <input type="checkbox" checked={enabled.includes(kind)} onChange={() => {
                    setEnabled((current) => current.includes(kind) ? current.filter((item) => item !== kind) : [...current, kind]);
                    setCamera(null);
                  }} />
                  <i style={{ background: nodeTypes[kind].color }} /> {nodeTypes[kind].label}
                </label>
              ))}
            </fieldset>
            <fieldset>
              <legend>Relationships</legend>
              {relationships.map((kind) => (
                <label key={kind}>
                  <input type="checkbox" checked={links.includes(kind)} onChange={() =>
                    setLinks((current) => current.includes(kind) ? current.filter((item) => item !== kind) : [...current, kind])} />
                  <span>{relationshipLabels[kind]}</span>
                </label>
              ))}
            </fieldset>
          </aside>
          <div className="knowledge-stage">
            <svg ref={viewport} className="knowledge-canvas" role="group" tabIndex={0}
              aria-label="Code relationships. Use arrow keys to pan and plus or minus to zoom."
              onKeyDown={(event) => {
                const offsets: Record<string, Point> = {
                  ArrowUp: { x: 0, y: 40 }, ArrowDown: { x: 0, y: -40 },
                  ArrowLeft: { x: 40, y: 0 }, ArrowRight: { x: -40, y: 0 },
                };
                const offset = offsets[event.key];
                if (offset) {
                  event.preventDefault();
                  setCamera({ ...view, x: view.x + offset.x, y: view.y + offset.y });
                } else if (event.key === "+" || event.key === "-") {
                  event.preventDefault();
                  zoom(event.key === "+" ? 1.25 : .8);
                }
              }}
              onPointerDown={(event) => {
                if (event.button !== 0) return;
                drag.current = { point: { x: event.clientX, y: event.clientY }, camera: view, moved: false };
              }}
              onPointerMove={(event) => {
                const start = drag.current;
                if (!start) return;
                const dx = event.clientX - start.point.x;
                const dy = event.clientY - start.point.y;
                if (!start.moved && Math.hypot(dx, dy) < 5) return;
                if (!start.moved) event.currentTarget.setPointerCapture(event.pointerId);
                start.moved = true;
                setCamera({ ...start.camera, x: start.camera.x + dx, y: start.camera.y + dy });
              }}
              onPointerUp={() => { drag.current = null; }}
              onPointerLeave={() => { if (!drag.current?.moved) drag.current = null; }}
              onPointerCancel={() => { drag.current = null; }}>
              <g aria-hidden="true" transform={`translate(${view.x} ${view.y}) scale(${view.scale})`}>
                {positions.groups.map(({ key, x, y, width, height, count }) => (
                  <g key={key} className="knowledge-group">
                    <rect x={x} y={y} width={width} height={height} rx="14" />
                    {view.scale >= .22 && <text x={x + 14} y={y + 24}>{key}/ <tspan className="count">{count}</tspan></text>}
                  </g>
                ))}
                {visibleEdges.map((edge) => {
                  const from = positions.points.get(edge.source)!;
                  const to = positions.points.get(edge.target)!;
                  const active = edge.source === selected || edge.target === selected;
                  if (!active && !onScreen(from) && !onScreen(to)) return null;
                  return <line key={JSON.stringify([edge.source, edge.target, edge.kind])} x1={from.x} y1={from.y} x2={to.x} y2={to.y}
                    className="knowledge-edge" data-active={active} data-muted={Boolean(selected) && !active}
                    strokeDasharray={edge.tentative ? "4 4" : undefined} vectorEffect="non-scaling-stroke" />;
                })}
                {graph.nodes.map((node) => {
                  const point = positions.points.get(node.id);
                  if (!point || !onScreen(point)) return null;
                  const focused = node.id === selected;
                  const related = neighbors.has(node.id);
                  return (
                    <g key={node.id} transform={`translate(${point.x} ${point.y})`} className="knowledge-node"
                      data-selected={focused} data-muted={Boolean(selected) && !focused && !related}
                      onClick={() => inspect(node.id)} style={{ color: nodeTypes[node.kind].color }}>
                      <title>{node.label} · {node.path}</title>
                      <circle r={Math.max(8, (view.scale < .25 ? 2 : 4) / view.scale)} />
                      {(focused || view.scale >= .78) && (
                        <text y="25" textAnchor="middle">{node.label.length > 17 ? `${node.label.slice(0, 16)}…` : node.label}</text>
                      )}
                    </g>
                  );
                })}
              </g>
            </svg>
            {positions.points.size === 0 && <p className="knowledge-stage-empty">Choose a node type to show on the graph.</p>}
            <div className="knowledge-zoom" aria-label="Graph controls">
              <button className="workspace-button" aria-label="Zoom out" onClick={() => zoom(.8)}>−</button>
              <button className="workspace-button" onClick={() => setCamera(null)}>Fit</button>
              <button className="workspace-button" aria-label="Zoom in" onClick={() => zoom(1.25)}>+</button>
            </div>
          </div>
          <aside className="knowledge-details" aria-label="Node details">
            <h3>Node details</h3>
            {inspected ? (
              <>
                <p className="knowledge-node-name">{inspected.label}</p>
                <p className="break-all font-mono text-xs text-zinc-400">{inspected.path}</p>
                <h4>Relationships · {incident.length}</h4>
                {incident.length === 0 && <p className="text-sm text-zinc-400">No relationships match the filters.</p>}
                <div className="knowledge-results knowledge-related">
                  {incident.map((edge) => {
                    const outgoing = edge.source === selected;
                    const other = byId.get(outgoing ? edge.target : edge.source)!;
                    return <button key={JSON.stringify([edge.source, edge.target, edge.kind])} onClick={() => inspect(other.id, true)}>
                      <small>{outgoing ? "Outgoing" : "Incoming"} · {edge.kind}{edge.tentative ? " · inferred" : ""}</small>
                      <span>{other.label}</span><small>{other.path}</small>
                    </button>;
                  })}
                </div>
                <button className="text-link" onClick={() => setSelected(null)}>Clear selection</button>
              </>
            ) : <p className="text-sm text-zinc-400">Select a node or find it by name to inspect its relationships.</p>}
          </aside>
        </div>
  );
}
