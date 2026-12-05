import { test } from "node:test";
import assert from "node:assert/strict";
import { escapeHtml, formatPrice, renderOrder, renderProduct } from "../render.js";

test("formats paise as rupees", () => {
  assert.equal(formatPrice(49900), "₹499.00");
});

test("escapes html", () => {
  assert.equal(escapeHtml("<b>&"), "&lt;b&gt;&amp;");
});

test("renders a product", () => {
  const html = renderProduct({ id: "p1", name: "Cable", price_cents: 100 });
  assert.match(html, /Cable/);
  assert.match(html, /₹1.00/);
});

test("renders an order", () => {
  const html = renderOrder({ id: 3, status: "placed", lines: [{ product_id: "p1", qty: 2 }], totals: { total: 500 } });
  assert.match(html, /Order #3/);
  assert.match(html, /p1 × 2/);
});
