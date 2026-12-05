"""A tiny HTTP-style API: handle(method, path, body) -> (status, dict).

Routes:
  GET  /products                   -> 200 {"products": [...]}
  GET  /products/search?q=TEXT     -> 200 {"products": [...]}
  POST /orders                     -> 201 {"order": {...}}  body {"user_id": str, "items": [{"product_id": str, "qty": int}]}
  GET  /orders/<id>                -> 200 {"order": {...}} or 404
  POST /orders/<id>/cancel         -> 200 {"order": {...}}
"""

from urllib.parse import parse_qs, urlsplit

from . import catalog
from .orders import OrderError, cancel_order, place_order


class Api:
    def __init__(self, store):
        self.store = store

    def handle(self, method, path, body=None):
        url = urlsplit(path)
        parts = [p for p in url.path.split("/") if p]
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if method == "GET" and parts == ["products"]:
                return 200, {"products": self.store.list_products()}
            if method == "GET" and parts == ["products", "search"]:
                return 200, {"products": catalog.search(self.store, query.get("q", ""))}
            if method == "POST" and parts == ["orders"]:
                items = [(item["product_id"], item["qty"]) for item in body["items"]]
                return 201, {"order": place_order(self.store, body["user_id"], items)}
            if method == "GET" and len(parts) == 2 and parts[0] == "orders":
                order = self.store.get_order(parts[1])
                if order is None:
                    return 404, {"error": "order not found"}
                return 200, {"order": order}
            if method == "POST" and len(parts) == 3 and parts[0] == "orders" and parts[2] == "cancel":
                return 200, {"order": cancel_order(self.store, parts[1])}
            if len(parts) >= 3 and parts[0] == "users" and parts[2] == "wishlist":
                return self.wishlist(method, parts[1], parts[3:], body or {})
        except OrderError as exc:
            return 409, {"error": str(exc)}
        return 404, {"error": "not found"}

    def wishlist(self, method, user_id, rest, body):
        if method == "POST" and not rest:
            if self.store.get_product(body.get("product_id")) is None:
                return 404, {"error": "product not found"}
            self.store.add_to_wishlist(user_id, body["product_id"])
            return 201, {"items": self.wishlist_items(user_id)}
        if method == "DELETE" and len(rest) == 1:
            self.store.remove_from_wishlist(user_id, rest[0])
            return 200, {"items": self.wishlist_items(user_id)}
        if method == "GET" and not rest:
            return 200, {"items": self.wishlist_items(user_id)}
        return 404, {"error": "not found"}

    def wishlist_items(self, user_id):
        products = (self.store.get_product(pid) for pid in self.store.get_wishlist(user_id))
        return [p for p in products if p is not None]
