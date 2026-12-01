from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Listing:
    id: str
    title: str
    price: float
    currency: str
    city: str
    seller_id: str
    created_at: datetime
    url: str
    photos: list = field(default_factory=list)
    status: str = "new"
    category: Optional[str] = None
    is_promoted: bool = False
