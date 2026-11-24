from shop.cart import Cart

SHIPPING = 4.99
FREE_SHIPPING_FROM = 50.00


def quote(cart: Cart, today=None) -> dict:
    subtotal = cart.subtotal()
    shipping = 0.0 if subtotal >= FREE_SHIPPING_FROM else SHIPPING
    return {"subtotal": subtotal, "discount": 0.0, "shipping": shipping, "total": round(subtotal + shipping, 2)}
