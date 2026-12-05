// Pure render functions: data in, HTML string out.

export function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

export function formatPrice(cents) {
  const rupees = (cents / 100).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return "₹" + rupees;
}

export function renderProduct(product) {
  return (
    `<div class="product" data-id="${escapeHtml(product.id)}">` +
    `<span class="name">${escapeHtml(product.name)}</span>` +
    `<span class="price">${formatPrice(product.price_cents)}</span>` +
    `</div>`
  );
}

export function renderOrder(order) {
  const lines = order.lines
    .map((line) => `<li>${escapeHtml(line.product_id)} × ${line.qty}</li>`)
    .join("");
  return (
    `<section class="order" data-status="${escapeHtml(order.status)}">` +
    `<h2>Order #${order.id}</h2><ul>${lines}</ul>` +
    `<p class="total">${formatPrice(order.totals.total)}</p>` +
    `</section>`
  );
}

export function renderWishlist(items) {
  if (!items.length) return `<p class="wishlist-empty">Your wishlist is empty</p>`;
  const rows = items
    .map((p) => `<li data-id="${escapeHtml(p.id)}">${escapeHtml(p.name)} <span class="price">${formatPrice(p.price_cents)}</span></li>`)
    .join("");
  return `<ul class="wishlist">${rows}</ul>`;
}
