import pytest

from textutils.slugify import slugify


def test_lower_case_and_hyphens():
    assert slugify("Hello World") == "hello-world"


def test_accents_removed():
    assert slugify("Crème Brûlée") == "creme-brulee"


def test_separators_collapse():
    assert slugify("  a -- b __ c!!") == "a-b-c"


def test_max_length_no_trailing_hyphen():
    assert slugify("abc def", max_length=4) == "abc"
    assert len(slugify("x" * 80)) == 50


@pytest.mark.parametrize("text", ["", "!!!", "   "])
def test_nothing_usable(text):
    with pytest.raises(ValueError):
        slugify(text)


def test_invalid_max_length():
    with pytest.raises(ValueError):
        slugify("abc", max_length=0)
