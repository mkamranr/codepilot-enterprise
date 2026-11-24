from shop.catalog import PRICES
from shop.coupons import find_coupon


class Cart:
    def __init__(self) -> None:
        self.items: dict[str, int] = {}
        self.coupon = None

    def add(self, sku: str, quantity: int = 1) -> None:
        if sku not in PRICES:
            raise KeyError(sku)
        if quantity < 1:
            raise ValueError("quantity must be positive")
        self.items[sku] = self.items.get(sku, 0) + quantity

    def apply_coupon(self, code: str, today) -> None:
        self.coupon = find_coupon(code, today)

    def subtotal(self) -> float:
        return round(sum(PRICES[sku] * qty for sku, qty in self.items.items()), 2)
