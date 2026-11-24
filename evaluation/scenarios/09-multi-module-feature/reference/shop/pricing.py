from shop.cart import Cart

SHIPPING = 4.99
FREE_SHIPPING_FROM = 50.00


def quote(cart: Cart, today=None) -> dict:
    subtotal = cart.subtotal()
    shipping = 0.0 if subtotal >= FREE_SHIPPING_FROM else SHIPPING
    discount = 0.0
    coupon = cart.coupon
    if coupon is not None:
        if coupon.kind == "percent":
            discount = round(subtotal * coupon.amount / 100, 2)
        elif coupon.kind == "fixed":
            discount = min(coupon.amount, subtotal)
        elif coupon.kind == "shipping":
            shipping = 0.0
    return {"subtotal": subtotal, "discount": discount, "shipping": shipping,
            "total": round(subtotal - discount + shipping, 2)}
