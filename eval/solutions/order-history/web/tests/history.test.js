import { test } from "node:test";
import assert from "node:assert/strict";
import { renderHistory } from "../render.js";

test("renders history", () => {
  const html = renderHistory([{ status: "placed", at: "2026-01-01T00:00:00+00:00" }]);
  assert.match(html, /data-status="placed"/);
});

test("renders empty history", () => {
  assert.match(renderHistory([]), /No history yet/);
});
