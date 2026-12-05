"""Placing and cancelling orders."""

from datetime import datetime, timezone

from .pricing import order_total


class OrderError(Exception):
    pass


def _event(status):
    return {"status": status, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def place_order(store, user_id, items):
    """items: [(product_id, qty)]. Reduces stock and returns the stored order."""
    lines = []
    for product_id, qty in items:
        product = store.get_product(product_id)
        if product is None:
            raise OrderError(f"unknown product {product_id}")
        if qty <= 0:
            raise OrderError("quantity must be positive")
        if product["stock"] < qty:
            raise OrderError(f"out of stock: {product['name']}")
        lines.append({"product_id": product_id, "qty": qty, "price_cents": product["price_cents"]})

    for line in lines:
        product = store.get_product(line["product_id"])
        product["stock"] -= line["qty"]
        store.put_product(product)

    order = {"user_id": user_id, "lines": lines, "totals": order_total(lines), "status": "placed",
             "history": [_event("placed")]}
    order_id = store.add_order(order)
    return store.get_order(order_id)


def cancel_order(store, order_id):
    order = store.get_order(order_id)
    if order is None:
        raise OrderError("unknown order")
    if order["status"] != "placed":
        raise OrderError("only placed orders can be cancelled")
    order["status"] = "cancelled"
    order["history"] = order.get("history", []) + [_event("cancelled")]
    store.update_order(order)
    return order
