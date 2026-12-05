import { test } from "node:test";
import assert from "node:assert/strict";
import { renderFieldError } from "../render.js";

test("renders a field error", () => {
  assert.match(renderFieldError({ field: "user_id", message: "required" }), /data-field="user_id"/);
});
