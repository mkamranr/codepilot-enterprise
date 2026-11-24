from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def _cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def line_total(unit_price: float, quantity: int) -> float:
    return float(_cents(Decimal(str(unit_price)) * quantity))


def invoice_total(lines: list[tuple[float, int]], tax_rate: float) -> float:
    """Sum of line totals plus tax, rounded half-up to cents."""
    net = sum((_cents(Decimal(str(price)) * qty) for price, qty in lines), Decimal("0"))
    return float(_cents(net * (1 + Decimal(str(tax_rate)))))
