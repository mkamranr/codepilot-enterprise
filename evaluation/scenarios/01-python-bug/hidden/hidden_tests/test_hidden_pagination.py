import pytest

from listing.pagination import page_count, paginate

ITEMS = list(range(1, 12))  # 11 items


def test_first_page():
    assert paginate(ITEMS, 1, 5) == [1, 2, 3, 4, 5]


def test_last_partial_page():
    assert paginate(ITEMS, 3, 5) == [11]


def test_past_the_end():
    assert paginate(ITEMS, 4, 5) == []


@pytest.mark.parametrize("total,per,expected", [(11, 5, 3), (10, 5, 2), (0, 5, 0), (1, 5, 1)])
def test_page_count(total, per, expected):
    assert page_count(total, per) == expected


def test_invalid_arguments_still_rejected():
    with pytest.raises(ValueError):
        page_count(10, 0)
    with pytest.raises(ValueError):
        paginate(ITEMS, 0, 5)
