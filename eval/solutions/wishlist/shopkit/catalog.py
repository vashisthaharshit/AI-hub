"""Product catalog helpers."""


def search(store, query):
    """Return products whose name contains the query."""
    return [p for p in store.list_products() if query in p["name"]]


def seed(store):
    """A few demo products."""
    for product in [
        {"id": "p1", "name": "USB-C Cable", "price_cents": 49900, "stock": 40, "tags": ["cables", "usb"]},
        {"id": "p2", "name": "Wireless Headphones", "price_cents": 349900, "stock": 12, "tags": ["audio"]},
        {"id": "p3", "name": "Laptop Stand", "price_cents": 129900, "stock": 8, "tags": ["desk"]},
        {"id": "p4", "name": "USB Hub", "price_cents": 99900, "stock": 15, "tags": ["usb", "desk"]},
    ]:
        store.put_product(product)


def update_price(store, product_id, new_price_cents):
    """Set a price. Returns the users (sorted) who wishlisted the product when the price went down."""
    product = store.get_product(product_id)
    if product is None:
        raise KeyError(product_id)
    dropped = new_price_cents < product["price_cents"]
    product["price_cents"] = new_price_cents
    store.put_product(product)
    return store.wishlist_users(product_id) if dropped else []
