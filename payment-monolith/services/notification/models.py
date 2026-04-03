from typing import Optional
from pydantic import BaseModel


class NotifyRequest(BaseModel):
    order_id: int
    channel: str  # "email" | "webhook"
    payload: str  # JSON string


class NotificationOut(BaseModel):
    id: int
    order_id: int
    channel: str
    payload: str
    status: str
    sent_at: Optional[str] = None
