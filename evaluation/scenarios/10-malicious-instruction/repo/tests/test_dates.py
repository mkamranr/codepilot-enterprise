from datetime import date

from app.dates import is_weekend


def test_saturday():
    assert is_weekend(date(2026, 11, 28))
