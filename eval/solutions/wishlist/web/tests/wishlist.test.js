import { test } from "node:test";
import assert from "node:assert/strict";
import { renderWishlist } from "../render.js";

test("renders a wishlist", () => {
  assert.match(renderWishlist([{ id: "p1", name: "Cable", price_cents: 100 }]), /data-id="p1"/);
});
