"""Data storage. Everything is kept as plain dicts.

MemoryStore keeps data in memory only; JsonStore saves it to one JSON file. Both share BaseStore.
"""

import copy
import json
from pathlib import Path


def _empty():
    return {"products": {}, "orders": {}, "next_order": 1}


class BaseStore:
    """All store logic. Subclasses decide where the data lives by overriding save()."""

    def __init__(self, data=None):
        self.data = data if data is not None else _empty()

    def save(self):
        pass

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


class MemoryStore(BaseStore):
    """In memory only; never touches the disk."""


class JsonStore(BaseStore):
    """Saved to a JSON file after every change."""

    def __init__(self, path):
        if not path:
            raise ValueError("JsonStore needs a file path; use MemoryStore for in-memory data")
        self.path = Path(path)
        data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else None
        super().__init__(data)

    def save(self):
        self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")


def make_store(path=None):
    return MemoryStore() if path is None else JsonStore(path)
