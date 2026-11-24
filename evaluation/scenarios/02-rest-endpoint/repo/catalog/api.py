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


def handle(method: str, path: str, body: dict | None = None):
    for m, pattern, fn in ROUTES:
        match = pattern.match(path)
        if match and m == method:
            return fn(body or {}, **match.groupdict())
    return 404, {"error": "no route"}
