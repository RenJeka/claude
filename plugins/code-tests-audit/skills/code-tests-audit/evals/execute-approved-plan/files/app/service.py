import json

from app import ai_client, marketplace_client
from app.helpers import _is_fresh, _normalize_price
from app.messages import ERRORS
from app.models import Listing

CATEGORIES = {"electronics", "furniture", "clothes", "other"}


def parse_category(ai_text: str) -> str:
    text = ai_text.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise ValueError(ERRORS["ai_unparsable"])
    category = str(data.get("category", "")).lower()
    return category if category in CATEGORIES else "other"


def search_listings(query: str, max_price_uah: float) -> list[Listing]:
    if not query.strip():
        raise ValueError(ERRORS["empty_query"])
    if max_price_uah <= 0:
        raise ValueError(ERRORS["bad_price"])

    result = []
    for listing in marketplace_client.fetch_listings(query):
        price_uah = _normalize_price(listing.price, listing.currency)
        if price_uah > max_price_uah:
            continue
        listing.status = "fresh" if _is_fresh(listing.created_at) else "stale"
        if listing.is_promoted:
            listing.status = "promoted"
        listing.category = parse_category(ai_client.ask_model(f"Категорія для: {listing.title}"))
        result.append(listing)
    return result
