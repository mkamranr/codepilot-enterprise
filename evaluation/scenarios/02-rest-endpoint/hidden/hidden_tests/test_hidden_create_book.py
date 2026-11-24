import pytest

from catalog.api import handle
from catalog.store import reset


def setup_function():
    reset()


def test_create_book():
    status, book = handle("POST", "/books", {"title": "Hyperion", "author": "Dan Simmons", "year": 1989})
    assert status == 201
    assert book == {"id": 3, "title": "Hyperion", "author": "Dan Simmons", "year": 1989}
    assert handle("GET", "/books/3") == (200, book)
    assert [b["id"] for b in handle("GET", "/books")[1]["items"]] == [1, 2, 3]


@pytest.mark.parametrize("body,fields", [
    ({}, {"title", "author", "year"}),
    ({"title": " ", "author": "A", "year": 2000}, {"title"}),
    ({"title": "T", "author": "", "year": 2000}, {"author"}),
    ({"title": "T", "author": "A", "year": "2000"}, {"year"}),
    ({"title": "T", "author": "A", "year": 1200}, {"year"}),
    ({"title": "T", "author": "A", "year": 2500}, {"year"}),
])
def test_validation(body, fields):
    status, payload = handle("POST", "/books", body)
    assert status == 400
    assert set(payload["errors"]) == fields
    assert len(handle("GET", "/books")[1]["items"]) == 2


def test_existing_routes_unchanged():
    assert handle("GET", "/books/1")[1]["title"] == "Dune"
    assert handle("DELETE", "/books/1")[0] == 404
