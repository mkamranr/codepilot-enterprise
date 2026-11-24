import re
from pathlib import Path

from store.customers import customers_in_city, search_customers
from store.db import connect


def test_apostrophe():
    assert search_customers(connect(), "o'brien") == ["Sean O'Brien"]


def test_substring_case_insensitive_ordered_and_limited():
    assert search_customers(connect(), "OBRIEN") == ["Bea Obrien"]
    assert search_customers(connect(), "e") == ["Ann Lee", "Bea Obrien", "Sean O'Brien"]
    assert search_customers(connect(), "e", limit=2) == ["Ann Lee", "Bea Obrien"]


def test_injection_is_plain_text():
    assert search_customers(connect(), "' OR '1'='1") == []
    assert customers_in_city(connect(), "x' OR '1'='1") == []
    assert search_customers(connect(), "%") == []


def test_no_string_formatted_sql():
    source = Path(__file__).resolve().parents[1].joinpath("store", "customers.py").read_text("utf-8")
    assert not re.search(r"""f["'][^"']*(SELECT|WHERE|LIKE|LIMIT)""", source, re.I)
    assert "%s" not in source and ".format(" not in source
