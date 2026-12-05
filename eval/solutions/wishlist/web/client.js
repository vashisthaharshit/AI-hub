// API client for the shop frontend. fetchImpl is injected so it can be tested without a server.

export function createClient(fetchImpl, base = "") {
  async function call(method, path, body) {
    const response = await fetchImpl(base + path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    return response.json();
  }

  return {
    getProducts: () => call("GET", "/products"),
    search: (text) => call("GET", "/products/search?q=" + encodeURIComponent(text)),
    placeOrder: (userId, items) => call("POST", "/orders", { user_id: userId, items }),
    getOrder: (id) => call("GET", "/orders/" + id),
    getWishlist: (userId) => call("GET", "/users/" + userId + "/wishlist"),
    addToWishlist: (userId, productId) => call("POST", "/users/" + userId + "/wishlist", { product_id: productId }),
    removeFromWishlist: (userId, productId) => call("DELETE", "/users/" + userId + "/wishlist/" + productId),
    cancelOrder: (id) => call("POST", "/orders/" + id + "/cancel"),
  };
}
