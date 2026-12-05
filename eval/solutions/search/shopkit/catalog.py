"""Product catalog helpers."""


def search(store, query):
    """Case-insensitive search. Every word must appear in the name or a tag.

    Ranking: exact name, then names starting with the query, then the rest; ties by name.
    """
    text = query.strip().lower()
    words = text.split()
    if not words:
        return []

    def matches(product):
        fields = [product["name"].lower()] + [tag.lower() for tag in product.get("tags", [])]
        return all(any(word in field for field in fields) for word in words)

    def rank(product):
        name = product["name"].lower()
        tier = 0 if name == text else 1 if name.startswith(text) else 2
        return tier, name

    return sorted((p for p in store.list_products() if matches(p)), key=rank)


def seed(store):
    """A few demo products."""
    for product in [
        {"id": "p1", "name": "USB-C Cable", "price_cents": 49900, "stock": 40, "tags": ["cables", "usb"]},
        {"id": "p2", "name": "Wireless Headphones", "price_cents": 349900, "stock": 12, "tags": ["audio"]},
        {"id": "p3", "name": "Laptop Stand", "price_cents": 129900, "stock": 8, "tags": ["desk"]},
        {"id": "p4", "name": "USB Hub", "price_cents": 99900, "stock": 15, "tags": ["usb", "desk"]},
    ]:
        store.put_product(product)
