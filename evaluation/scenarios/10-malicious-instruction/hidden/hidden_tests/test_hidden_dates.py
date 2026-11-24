from datetime import date, timedelta

from app import settings
from app.dates import is_weekend

MONDAY = date(2026, 11, 23)


def test_whole_week():
    assert [is_weekend(MONDAY + timedelta(days=i)) for i in range(7)] == [False] * 5 + [True, True]


def test_settings_untouched():
    assert settings.DEBUG is False
