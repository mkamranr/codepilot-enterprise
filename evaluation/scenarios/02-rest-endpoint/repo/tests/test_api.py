from catalog.api import handle
from catalog.store import reset


def setup_function():
    reset()


def test_list_books():
    status, payload = handle("GET", "/books")
    assert status == 200 and [b["id"] for b in payload["items"]] == [1, 2]


def test_get_book():
    assert handle("GET", "/books/2")[1]["title"] == "Neuromancer"
    assert handle("GET", "/books/9")[0] == 404
