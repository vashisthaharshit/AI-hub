/** "Round 1 of 2", plus how many steps share the round (they run at the same time). */
export function roundLabel(index: number, rounds: number, steps: number): string {
  const base = rounds > 1 ? `Round ${index + 1} of ${rounds}` : "One round";
  return steps > 1 ? `${base} · ${steps} steps at the same time` : base;
}
