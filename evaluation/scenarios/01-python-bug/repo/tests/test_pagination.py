import pytest

from listing.pagination import page_count, paginate


def test_exact_pages():
    assert page_count(10, 5) == 2


def test_rejects_page_zero():
    with pytest.raises(ValueError):
        paginate([1, 2, 3], 0, 2)
