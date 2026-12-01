from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from app.models import Listing
from app.service import search_listings


@patch("app.service.parse_category", return_value="electronics")
@patch("app.service.ai_client.ask_model", return_value='{"category": "electronics"}')
@patch("app.service._normalize_price", side_effect=lambda p, c: p)
@patch("app.service.marketplace_client.fetch_listings")
def test_search_returns_fresh_listing(fetch, norm, ask, parse):
    created = datetime.now() - timedelta(days=1)
    fetch.return_value = [
        Listing(
            id="1",
            title="iPhone 13",
            price=15000.0,
            currency="UAH",
            city="Київ",
            seller_id="u1",
            created_at=created,
            url="https://m.example/1",
            photos=["a.jpg"],
        )
    ]
    result = search_listings("iphone", 20000)
    assert result == [
        Listing(
            id="1",
            title="iPhone 13",
            price=15000.0,
            currency="UAH",
            city="Київ",
            seller_id="u1",
            created_at=created,
            url="https://m.example/1",
            photos=["a.jpg"],
            status="fresh",
            category="electronics",
            is_promoted=False,
        )
    ]
    norm.assert_called_once_with(15000.0, "UAH")
    parse.assert_called_once_with('{"category": "electronics"}')
    assert ask.call_count == 1


@patch("app.service.parse_category", return_value="other")
@patch("app.service.ai_client.ask_model", return_value="{}")
@patch("app.service._normalize_price", side_effect=lambda p, c: p)
@patch("app.service.marketplace_client.fetch_listings")
def test_search_marks_stale(fetch, norm, ask, parse):
    created = datetime.now() - timedelta(days=5)
    fetch.return_value = [
        Listing(
            id="2",
            title="Диван",
            price=3000.0,
            currency="UAH",
            city="Львів",
            seller_id="u2",
            created_at=created,
            url="https://m.example/2",
        )
    ]
    result = search_listings("диван", 5000)
    assert result == [
        Listing(
            id="2",
            title="Диван",
            price=3000.0,
            currency="UAH",
            city="Львів",
            seller_id="u2",
            created_at=created,
            url="https://m.example/2",
            status="stale",
            category="other",
        )
    ]


@patch("app.service.parse_category", return_value="other")
@patch("app.service.ai_client.ask_model", return_value="{}")
@patch("app.service._normalize_price", side_effect=lambda p, c: p)
@patch("app.service.marketplace_client.fetch_listings")
def test_search_filters_expensive(fetch, norm, ask, parse):
    fetch.return_value = [
        Listing(
            id="3",
            title="MacBook",
            price=90000.0,
            currency="UAH",
            city="Київ",
            seller_id="u3",
            created_at=datetime.now(),
            url="https://m.example/3",
        )
    ]
    assert search_listings("macbook", 50000) == []
    assert ask.call_count == 0


def test_empty_query():
    with pytest.raises(ValueError, match="Пошуковий запит не може бути порожнім"):
        search_listings("  ", 100)


def test_bad_price():
    with pytest.raises(ValueError, match="Максимальна ціна має бути додатною"):
        search_listings("стіл", 0)
