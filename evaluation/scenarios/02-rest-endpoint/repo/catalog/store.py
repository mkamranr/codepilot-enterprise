BOOKS: dict[int, dict] = {
    1: {"id": 1, "title": "Dune", "author": "Frank Herbert", "year": 1965},
    2: {"id": 2, "title": "Neuromancer", "author": "William Gibson", "year": 1984},
}


def reset() -> None:
    BOOKS.clear()
    BOOKS.update({
        1: {"id": 1, "title": "Dune", "author": "Frank Herbert", "year": 1965},
        2: {"id": 2, "title": "Neuromancer", "author": "William Gibson", "year": 1984},
    })
