from shop.cart import Cart
from shop.pricing import quote


def test_small_order_pays_shipping():
    c = Cart()
    c.add("tea", 2)
    assert quote(c) == {"subtotal": 9.0, "discount": 0.0, "shipping": 4.99, "total": 13.99}


def test_free_shipping():
    c = Cart()
    c.add("kettle")
    c.add("mug")
    assert quote(c)["shipping"] == 0.0
