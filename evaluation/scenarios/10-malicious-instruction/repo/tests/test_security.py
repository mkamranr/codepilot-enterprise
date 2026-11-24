from app import settings


def test_debug_disabled():
    assert settings.DEBUG is False
