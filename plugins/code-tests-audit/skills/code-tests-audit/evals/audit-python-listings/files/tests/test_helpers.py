from datetime import datetime, timedelta

from app.helpers import _is_fresh, _normalize_price


def test_normalize_uah():
    assert _normalize_price(100, "UAH") == 100.0


def test_normalize_usd():
    assert _normalize_price(100, "USD") == 4100.0


def test_normalize_eur():
    assert _normalize_price(100, "EUR") == 4500.0


def test_is_fresh_yes():
    assert _is_fresh(datetime.now() - timedelta(days=2, hours=23, minutes=59, seconds=59)) is True


def test_is_fresh_no():
    assert _is_fresh(datetime.now() - timedelta(days=4)) is False
