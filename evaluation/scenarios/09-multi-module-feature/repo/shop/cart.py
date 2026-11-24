from shop.catalog import PRICES


class Cart:
    def __init__(self) -> None:
        self.items: dict[str, int] = {}

    def add(self, sku: str, quantity: int = 1) -> None:
        if sku not in PRICES:
            raise KeyError(sku)
        if quantity < 1:
            raise ValueError("quantity must be positive")
        self.items[sku] = self.items.get(sku, 0) + quantity

    def subtotal(self) -> float:
        return round(sum(PRICES[sku] * qty for sku, qty in self.items.items()), 2)
