from dataclasses import dataclass
from datetime import date


class InvalidCoupon(ValueError):
    pass


@dataclass(frozen=True)
class Coupon:
    code: str
    kind: str  # percent | fixed | shipping
    amount: float
    expires: date


COUPONS = {c.code: c for c in (
    Coupon("SAVE10", "percent", 10, date(2030, 12, 31)),
    Coupon("FIVEOFF", "fixed", 5.00, date(2030, 6, 30)),
    Coupon("FREESHIP", "shipping", 0, date(2020, 1, 31)),
)}


def find_coupon(code: str, today: date) -> Coupon:
    coupon = COUPONS.get((code or "").strip().upper())
    if coupon is None or today > coupon.expires:
        raise InvalidCoupon(code)
    return coupon
