import io
import tempfile
import unittest
from pathlib import Path

from shopkit import catalog, cli
from shopkit.api import Api
from shopkit.orders import OrderError, place_order
from shopkit.pricing import order_total
from shopkit.storage import JsonStore


def shop():
    store = JsonStore()
    catalog.seed(store)
    return store


class PricingTests(unittest.TestCase):
    def test_small_order(self):
        totals = order_total([{"price_cents": 1000, "qty": 2}])
        self.assertEqual(totals, {"subtotal": 2000, "discount": 0, "coupon": 0, "tax": 360, "total": 2360})

    def test_big_order_gets_discount(self):
        totals = order_total([{"price_cents": 1000, "qty": 20}])
        self.assertEqual(totals["discount"], 2000)


class OrderTests(unittest.TestCase):
    def test_place_order_reduces_stock(self):
        store = shop()
        order = place_order(store, "u1", [("p1", 3)])
        self.assertEqual(order["status"], "placed")
        self.assertEqual(store.get_product("p1")["stock"], 37)

    def test_out_of_stock(self):
        store = shop()
        with self.assertRaises(OrderError):
            place_order(store, "u1", [("p3", 99)])


class ApiTests(unittest.TestCase):
    def test_products(self):
        status, body = Api(shop()).handle("GET", "/products")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["products"]), 4)

    def test_order_round_trip(self):
        api = Api(shop())
        status, body = api.handle("POST", "/orders", {"user_id": "u1", "items": [{"product_id": "p2", "qty": 1}]})
        self.assertEqual(status, 201)
        status, body = api.handle("GET", f"/orders/{body['order']['id']}")
        self.assertEqual(status, 200)

    def test_search(self):
        status, body = Api(shop()).handle("GET", "/products/search?q=Laptop")
        self.assertEqual([p["id"] for p in body["products"]], ["p3"])


class CliTests(unittest.TestCase):
    def test_seed_and_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "shop.json")
            cli.main(["--db", db, "seed"], out=io.StringIO())
            out = io.StringIO()
            self.assertEqual(cli.main(["--db", db, "order", "u1", "p1:1"], out=out), 0)
            self.assertIn("order 1", out.getvalue())


if __name__ == "__main__":
    unittest.main()
