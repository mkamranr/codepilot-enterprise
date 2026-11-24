def line_total(unit_price: float, quantity: int) -> float:
    return round(unit_price * quantity, 2)


def invoice_total(lines: list[tuple[float, int]], tax_rate: float) -> float:
    """Sum of line totals plus tax, rounded to cents."""
    net = sum(line_total(price, qty) for price, qty in lines)
    return round(net * (1 + tax_rate), 2)
