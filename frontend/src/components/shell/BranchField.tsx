// The background: your repo's history drawn as a branch map. A main line runs
// across the screen; branches in each agent's color split off at 45°, run for a
// while with their commits, and merge back (like `git log --graph`, turned on
// its side). A few commits travel along the branches. Still when the user
// prefers less motion. Purely decorative: hidden from screen readers.

import { useEffect, useState } from "react";

const TRUNK = 500;
const C = {
  claude: "var(--color-claude)",
  codex: "var(--color-codex)",
  brain: "var(--color-brain)",
  antigravity: "var(--color-antigravity)",
};

// lane = the branch's height, from x0 (split) to x1 (merge)
const BRANCHES: { id: string; lane: number; x0: number; x1: number; color: string; dur: number }[] = [
  { id: "b1", lane: 380, x0: 60, x1: 560, color: C.claude, dur: 26 },
  { id: "b2", lane: 250, x0: 180, x1: 940, color: C.codex, dur: 34 },
  { id: "b3", lane: 120, x0: 420, x1: 1260, color: C.brain, dur: 40 },
  { id: "b4", lane: 630, x0: 300, x1: 780, color: C.antigravity, dur: 28 },
  { id: "b5", lane: 760, x0: 620, x1: 1200, color: C.claude, dur: 32 },
  { id: "b6", lane: 630, x0: 940, x1: 1520, color: C.codex, dur: 30 },
  { id: "b7", lane: 890, x0: 960, x1: 1700, color: C.antigravity, dur: 38 },
  { id: "b8", lane: 380, x0: 1000, x1: 1480, color: C.brain, dur: 27 },
  { id: "b9", lane: 120, x0: 1320, x1: 1800, color: C.claude, dur: 30 },
  { id: "b10", lane: 250, x0: -140, x1: 150, color: C.antigravity, dur: 22 },
  { id: "b11", lane: 890, x0: -80, x1: 520, color: C.codex, dur: 33 },
];

type Branch = (typeof BRANCHES)[number];

function path(b: Branch) {
  const d = Math.abs(b.lane - TRUNK); // 45°: as far across as up or down
  return `M ${b.x0} ${TRUNK} L ${b.x0 + d} ${b.lane} H ${b.x1 - d} L ${b.x1} ${TRUNK}`;
}

function commits(b: Branch) {
  const d = Math.abs(b.lane - TRUNK);
  const xs: number[] = [];
  for (let x = b.x0 + d + 40; x <= b.x1 - d - 30; x += 120) xs.push(x);
  return xs;
}

export function BranchField() {
  const [still, setStill] = useState(false);
  useEffect(() => {
    const q = window.matchMedia("(prefers-reduced-motion: reduce)");
    setStill(q.matches);
    const on = () => setStill(q.matches);
    q.addEventListener("change", on);
    return () => q.removeEventListener("change", on);
  }, []);

  return (
    <svg className="branch-field" viewBox="0 0 1600 1000" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <path className="branch-trunk" d={`M -200 ${TRUNK} H 1800`} />
      {BRANCHES.map((b, i) => (
        <g key={b.id} style={{ color: b.color }}>
          <path id={b.id} className="branch-line" d={path(b)} />
          {commits(b).map((x) => <circle key={x} className="branch-commit" cx={x} cy={b.lane} r={4} />)}
          <circle className="branch-merge" cx={b.x1} cy={TRUNK} r={6} />
          {!still && (
            <circle className="branch-runner" r={3.5}>
              <animateMotion dur={`${b.dur}s`} repeatCount="indefinite" begin={`-${((i * 7.3) % b.dur).toFixed(1)}s`}>
                <mpath href={`#${b.id}`} />
              </animateMotion>
            </circle>
          )}
        </g>
      ))}
    </svg>
  );
}
