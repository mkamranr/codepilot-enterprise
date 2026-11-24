from store.customers import customers_in_city, search_customers
from store.db import connect


def test_search_plain():
    assert search_customers(connect(), "lee") == ["Ann Lee"]


def test_city():
    assert customers_in_city(connect(), "Oslo") == ["Ann Lee", "Carl Diaz"]
