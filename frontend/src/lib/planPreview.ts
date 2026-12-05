// The order a plan's steps run in, worked out in the browser while the user edits
// the plan (so the route map updates at once). Same rules as the backend's
// planner (brain/planner.py check + _waves); the backend still checks the plan for
// real when it's saved.
//
//   - a step runs after the steps it waits for (depends_on)
//   - two steps that would run together but touch the same file/folder: the later one waits
//     (and, except in "Best" mode, so does a step whose files aren't listed yet)
//   - the review step comes last, after every work step

import type { PlanStep } from "../api/types";

function overlap(a: string[], b: string[]): boolean {
  return a.some((x) => b.some((y) => x === y || x.startsWith(`${y}/`) || y.startsWith(`${x}/`)));
}

function levels(ids: string[], deps: Map<string, Set<string>>): string[][] | null {
  const done = new Set<string>();
  const waves: string[][] = [];
  while (done.size < ids.length) {
    const wave = ids.filter((id) => !done.has(id) && [...(deps.get(id) ?? [])].every((d) => done.has(d)));
    if (wave.length === 0) return null; // steps wait for each other in a circle
    waves.push(wave);
    wave.forEach((id) => done.add(id));
  }
  return waves;
}

function needs(ids: string[], deps: Map<string, Set<string>>): Map<string, Set<string>> {
  const out = new Map<string, Set<string>>();
  const walk = (id: string, seen: Set<string>): Set<string> => {
    const all = new Set<string>();
    for (const d of deps.get(id) ?? []) {
      if (seen.has(d)) continue;
      all.add(d);
      walk(d, new Set([...seen, d])).forEach((x) => all.add(x));
    }
    return all;
  };
  ids.forEach((id) => out.set(id, walk(id, new Set([id]))));
  return out;
}

/** Waves (rounds) for the steps as they are now, or null if they wait for each other in a circle. */
export function previewWaves(steps: PlanStep[], proportional: boolean): string[][] | null {
  const work = steps.filter((s) => s.type !== "review");
  const review = steps.find((s) => s.type === "review");
  const ids = work.map((s) => s.id);
  const known = new Set(ids);
  const deps = new Map(work.map((s) => [s.id, new Set(s.depends_on.filter((d) => known.has(d) && d !== s.id))]));
  if (!levels(ids, deps)) return null;

  // parallel steps never share files: the later one waits for the earlier one
  for (let guard = 0; guard < work.length * work.length; guard += 1) {
    const all = needs(ids, deps);
    let clash: [string, string] | null = null;
    for (let i = 0; i < work.length && !clash; i += 1) {
      for (let j = i + 1; j < work.length && !clash; j += 1) {
        const a = work[i];
        const b = work[j];
        if (all.get(b.id)?.has(a.id) || all.get(a.id)?.has(b.id)) continue;
        if (overlap(a.files, b.files) || (proportional && (a.files.length === 0 || b.files.length === 0))) {
          clash = [a.id, b.id];
        }
      }
    }
    if (!clash) break;
    deps.get(clash[1])!.add(clash[0]);
  }

  const waves = levels(ids, deps);
  if (!waves) return null;
  return review ? [...waves, [review.id]] : waves;
}
