"""Placing and cancelling orders."""

from .pricing import order_total


class OrderError(Exception):
    pass


def place_order(store, user_id, items):
    """items: [(product_id, qty)]. Reduces stock and returns the stored order."""
    lines = []
    wanted = {}
    for product_id, qty in items:
        product = store.get_product(product_id)
        if product is None:
            raise OrderError(f"unknown product {product_id}")
        if qty <= 0:
            raise OrderError("quantity must be positive")
        wanted[product_id] = wanted.get(product_id, 0) + qty
        if product["stock"] < wanted[product_id]:
            raise OrderError(f"out of stock: {product['name']}")
        lines.append({"product_id": product_id, "qty": qty, "price_cents": product["price_cents"]})

    for product_id, qty in wanted.items():
        product = store.get_product(product_id)
        product["stock"] -= qty
        store.put_product(product)

    order = {"user_id": user_id, "lines": lines, "totals": order_total(lines), "status": "placed"}
    order_id = store.add_order(order)
    return store.get_order(order_id)


def cancel_order(store, order_id):
    order = store.get_order(order_id)
    if order is None:
        raise OrderError("unknown order")
    if order["status"] != "placed":
        raise OrderError("only placed orders can be cancelled")
    for line in order["lines"]:
        product = store.get_product(line["product_id"])
        if product is not None:
            product["stock"] += line["qty"]
            store.put_product(product)
    order["status"] = "cancelled"
    store.update_order(order)
    return order
