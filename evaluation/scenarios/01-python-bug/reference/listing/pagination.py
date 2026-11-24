def page_count(total: int, per_page: int) -> int:
    """Number of pages needed to show ``total`` items."""
    if per_page <= 0:
        raise ValueError("per_page must be positive")
    return -(-total // per_page)


def paginate(items: list, page: int, per_page: int) -> list:
    """Items of the 1-based ``page``."""
    if page < 1:
        raise ValueError("page starts at 1")
    start = (page - 1) * per_page
    return items[start:start + per_page]
