"""Command line: python -m shopkit.cli --db shop.json COMMAND ...

Commands:
  seed                      add demo products
  products                  list products
  search TEXT               search products
  order USER PID:QTY ...    place an order
  wish USER PID             add a product to a wishlist
  wishlist USER             list a wishlist
"""

import argparse
import sys

from . import catalog
from .orders import OrderError, place_order
from .storage import JsonStore


def rupees(cents):
    return f"Rs {cents / 100:,.2f}"


def main(argv=None, out=sys.stdout):
    parser = argparse.ArgumentParser(prog="shopkit")
    parser.add_argument("--db", default="shop.json")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed")
    sub.add_parser("products")
    find = sub.add_parser("search")
    find.add_argument("text")
    order = sub.add_parser("order")
    order.add_argument("user")
    order.add_argument("items", nargs="+")
    wish = sub.add_parser("wish")
    wish.add_argument("user")
    wish.add_argument("product")
    wishlist = sub.add_parser("wishlist")
    wishlist.add_argument("user")
    args = parser.parse_args(argv)
    store = JsonStore(args.db)

    if args.command == "seed":
        catalog.seed(store)
        print("seeded", file=out)
    elif args.command == "products":
        for p in store.list_products():
            print(f"{p['id']}  {p['name']}  {rupees(p['price_cents'])}  stock {p['stock']}", file=out)
    elif args.command == "search":
        for p in catalog.search(store, args.text):
            print(p["name"], file=out)
    elif args.command == "order":
        items = []
        for raw in args.items:
            pid, qty = raw.split(":")
            items.append((pid, int(qty)))
        try:
            placed = place_order(store, args.user, items)
        except OrderError as exc:
            print(f"error: {exc}", file=out)
            return 1
        print(f"order {placed['id']} total {rupees(placed['totals']['total'])}", file=out)
    elif args.command == "wish":
        if store.get_product(args.product) is None:
            print(f"error: unknown product {args.product}", file=out)
            return 1
        store.add_to_wishlist(args.user, args.product)
    elif args.command == "wishlist":
        for pid in store.get_wishlist(args.user):
            product = store.get_product(pid)
            if product:
                print(product["name"], file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
