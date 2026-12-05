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


class ValidationError(Exception):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field
        self.message = message


def validate_order_body(body):
    """Raise ValidationError for the first problem in a POST /orders body."""
    if not isinstance(body, dict) or not isinstance(body.get("user_id"), str) or not body["user_id"]:
        raise ValidationError("user_id", "user_id must be a non-empty string")
    items = body.get("items")
    if not isinstance(items, list) or not items:
        raise ValidationError("items", "items must be a non-empty list")
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValidationError(f"items[{i}]", "each item must be an object")
        if not isinstance(item.get("product_id"), str):
            raise ValidationError(f"items[{i}].product_id", "product_id must be a string")
        qty = item.get("qty")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
            raise ValidationError(f"items[{i}].qty", "qty must be a whole number of at least 1")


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
                validate_order_body(body)
                items = [(item["product_id"], item["qty"]) for item in body["items"]]
                return 201, {"order": place_order(self.store, body["user_id"], items)}
            if method == "GET" and len(parts) == 2 and parts[0] == "orders":
                order = self.store.get_order(parts[1])
                if order is None:
                    return 404, {"error": "order not found"}
                return 200, {"order": order}
            if method == "POST" and len(parts) == 3 and parts[0] == "orders" and parts[2] == "cancel":
                return 200, {"order": cancel_order(self.store, parts[1])}
        except ValidationError as exc:
            return 400, {"error": {"field": exc.field, "message": exc.message}}
        except OrderError as exc:
            return 409, {"error": str(exc)}
        return 404, {"error": "not found"}
