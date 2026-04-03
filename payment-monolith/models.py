from __future__ import annotations

import datetime
from typing import Optional

from pydantic import BaseModel, Field


# ---------- Order ----------

class OrderCreate(BaseModel):
    customer_email: str
    amount: float
    currency: str = Field(default="TWD", pattern="^(TWD|USD)$")


class OrderOut(BaseModel):
    id: int
    customer_email: str
    amount: float
    currency: str
    status: str
    created_at: str
    payments: list[PaymentOut] = []
    notifications: list[NotificationOut] = []


class OrderShort(BaseModel):
    id: int
    customer_email: str
    amount: float
    currency: str
    status: str
    created_at: str


# ---------- Payment ----------

class PayRequest(BaseModel):
    method: str = Field(default="credit_card", pattern="^(credit_card|bank_transfer)$")


class PaymentOut(BaseModel):
    id: int
    order_id: int
    method: str
    transaction_id: str
    status: str
    paid_at: Optional[str] = None


# ---------- Notification ----------

class NotificationOut(BaseModel):
    id: int
    order_id: int
    channel: str
    payload: str
    status: str
    sent_at: Optional[str] = None


# ---------- Webhook ----------

class WebhookPayload(BaseModel):
    transaction_id: str
    status: str  # completed / failed


# rebuild forward refs
OrderOut.model_rebuild()
