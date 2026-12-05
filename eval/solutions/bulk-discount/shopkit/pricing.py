"""Order pricing. All amounts are integer paise (cents)."""

TAX_PERCENT = 18          # GST
BULK_QUANTITY = 10        # buying this many items or more gives a bulk discount
BULK_PERCENT = 10         # 10% off


def percent_of(amount, percent):
    """percent% of amount, rounded to whole paise with halves rounding up (integer maths, no float error)."""
    return (amount * percent * 2 + 100) // 200


def line_total(price_cents, qty):
    return price_cents * qty


def bulk_discount(subtotal_cents, total_qty):
    if total_qty >= BULK_QUANTITY:
        return percent_of(subtotal_cents, BULK_PERCENT)
    return 0


def order_total(lines):
    """lines: [{"price_cents": int, "qty": int}] -> {"subtotal", "discount", "tax", "total"}"""
    subtotal = sum(line_total(line["price_cents"], line["qty"]) for line in lines)
    total_qty = sum(line["qty"] for line in lines)
    discount = bulk_discount(subtotal, total_qty)
    taxable = subtotal - discount
    tax = percent_of(taxable, TAX_PERCENT)
    return {"subtotal": subtotal, "discount": discount, "tax": tax, "total": taxable + tax}
