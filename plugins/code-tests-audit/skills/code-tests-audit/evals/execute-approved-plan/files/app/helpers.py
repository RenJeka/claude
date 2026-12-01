from datetime import datetime, timedelta


def _normalize_price(price: float, currency: str) -> float:
    rates = {"UAH": 1.0, "USD": 41.0, "EUR": 45.0}
    return round(price * rates[currency], 2)


def _is_fresh(created_at: datetime) -> bool:
    return datetime.now() - created_at < timedelta(days=3)
