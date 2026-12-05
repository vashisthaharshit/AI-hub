"""Data storage. Everything is kept as plain dicts and saved to one JSON file."""

import copy
import json
from pathlib import Path


class JsonStore:
    """Stores products and orders. Pass a path to persist; without one, data stays in memory."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.data = {"products": {}, "orders": {}, "next_order": 1, "coupons": {}}
        if self.path and self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        self.data.setdefault("coupons", {})

    def save(self):
        if self.path:
            self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")

    # Products: {"id": str, "name": str, "price_cents": int, "stock": int, "tags": [str]}
    def get_product(self, product_id):
        product = self.data["products"].get(product_id)
        return copy.deepcopy(product) if product else None

    def list_products(self):
        return [copy.deepcopy(p) for p in self.data["products"].values()]

    def put_product(self, product):
        self.data["products"][product["id"]] = copy.deepcopy(product)
        self.save()

    # Orders: {"id": int, "user_id": str, "lines": [...], "totals": {...}, "status": str}
    def add_order(self, order):
        order_id = self.data["next_order"]
        self.data["next_order"] += 1
        stored = copy.deepcopy(order)
        stored["id"] = order_id
        self.data["orders"][str(order_id)] = stored
        self.save()
        return order_id

    def get_order(self, order_id):
        order = self.data["orders"].get(str(order_id))
        return copy.deepcopy(order) if order else None

    def list_orders(self, user_id=None):
        orders = [copy.deepcopy(o) for o in self.data["orders"].values()]
        return [o for o in orders if user_id is None or o["user_id"] == user_id]

    def update_order(self, order):
        self.data["orders"][str(order["id"])] = copy.deepcopy(order)
        self.save()

    # Coupons: {"code": str, "kind": "percent" | "fixed", "value": int, "min_subtotal_cents": int}
    def put_coupon(self, coupon):
        self.data["coupons"][coupon["code"]] = copy.deepcopy(coupon)
        self.save()

    def get_coupon(self, code):
        coupon = self.data["coupons"].get(code)
        return copy.deepcopy(coupon) if coupon else None
