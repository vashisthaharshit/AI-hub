import unittest

from shopkit.pricing import order_total


class PricingFixes(unittest.TestCase):
    def test_discount_at_exactly_ten(self):
        self.assertEqual(order_total([{"price_cents": 1000, "qty": 10}])["discount"], 1000)

    def test_tax_rounds_half_up(self):
        self.assertEqual(order_total([{"price_cents": 25, "qty": 1}])["tax"], 5)
