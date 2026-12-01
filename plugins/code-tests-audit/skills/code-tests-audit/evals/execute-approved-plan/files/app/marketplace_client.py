import json
import urllib.request
from datetime import datetime

from app.models import Listing

BASE_URL = "https://api.marketplace.example/v2/offers"


def fetch_listings(query: str) -> list[Listing]:
    with urllib.request.urlopen(f"{BASE_URL}?q={query}", timeout=10) as resp:
        raw = json.loads(resp.read())
    return [
        Listing(
            id=item["id"],
            title=item["title"],
            price=float(item["price"]["value"]),
            currency=item["price"]["currency"],
            city=item["location"]["city"],
            seller_id=item["user"]["id"],
            created_at=datetime.fromisoformat(item["created_time"]),
            url=item["url"],
            photos=item.get("photos", []),
            is_promoted=item.get("promotion", {}).get("top_ad", False),
        )
        for item in raw["data"]
    ]
