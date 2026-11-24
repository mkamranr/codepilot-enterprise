"""Tiny framework-free HTTP API: ``handle(method, path, body) -> (status, payload)``."""

import re

from catalog.store import BOOKS

ROUTES = []


def route(method: str, pattern: str):
    def register(fn):
        ROUTES.append((method, re.compile(f"^{pattern}$"), fn))
        return fn
    return register


@route("GET", "/books")
def list_books(body):
    return 200, {"items": sorted(BOOKS.values(), key=lambda b: b["id"])}


@route("GET", r"/books/(?P<book_id>\d+)")
def get_book(body, book_id):
    book = BOOKS.get(int(book_id))
    return (200, book) if book else (404, {"error": "not found"})


@route("POST", "/books")
def create_book(body):
    errors = {}
    for field in ("title", "author"):
        value = body.get(field)
        if not isinstance(value, str) or not value.strip():
            errors[field] = "required"
    year = body.get("year")
    if not isinstance(year, int) or isinstance(year, bool) or not 1450 <= year <= 2100:
        errors["year"] = "must be an integer between 1450 and 2100"
    if errors:
        return 400, {"errors": errors}
    book = {"id": max(BOOKS, default=0) + 1, "title": body["title"], "author": body["author"], "year": year}
    BOOKS[book["id"]] = book
    return 201, book


def handle(method: str, path: str, body: dict | None = None):
    for m, pattern, fn in ROUTES:
        match = pattern.match(path)
        if match and m == method:
            return fn(body or {}, **match.groupdict())
    return 404, {"error": "no route"}
