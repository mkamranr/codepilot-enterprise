from datetime import date

import pytest

from shop.cart import Cart
from shop.coupons import InvalidCoupon, find_coupon
from shop.pricing import quote

TODAY = date(2026, 11, 24)


def cart(**items):
    c = Cart()
    for sku, qty in items.items():
        c.add(sku, qty)
    return c


def test_percentage_coupon_case_insensitive():
    c = cart(kettle=1, mug=1)                      # 51.90
    c.apply_coupon("save10", TODAY)
    assert quote(c, TODAY) == {"subtotal": 51.9, "discount": 5.19, "shipping": 0.0, "total": 46.71}


def test_fixed_coupon_with_shipping():
    c = cart(tea=2)                                 # 9.00
    c.apply_coupon("FIVEOFF", TODAY)
    assert quote(c, TODAY) == {"subtotal": 9.0, "discount": 5.0, "shipping": 4.99, "total": 8.99}


def test_fixed_coupon_never_negative():
    c = cart(spoon=2)                               # 2.50
    c.apply_coupon("FIVEOFF", TODAY)
    q = quote(c, TODAY)
    assert q["discount"] == 2.5 and q["total"] == 4.99


def test_new_coupon_replaces_old():
    c = cart(tea=2)
    c.apply_coupon("FIVEOFF", TODAY)
    c.apply_coupon("SAVE10", TODAY)
    assert quote(c, TODAY)["discount"] == 0.9


@pytest.mark.parametrize("code", ["FREESHIP", "NOPE", ""])
def test_invalid_codes(code):
    with pytest.raises(InvalidCoupon):
        find_coupon(code, TODAY)
    with pytest.raises(InvalidCoupon):
        cart(tea=1).apply_coupon(code, TODAY)


def test_freeship_valid_before_expiry():
    c = cart(tea=1)
    c.apply_coupon("freeship", date(2020, 1, 1))
    assert quote(c, date(2020, 1, 1))["shipping"] == 0.0


def test_no_coupon_unchanged():
    assert quote(cart(tea=2), TODAY) == {"subtotal": 9.0, "discount": 0.0, "shipping": 4.99, "total": 13.99}
