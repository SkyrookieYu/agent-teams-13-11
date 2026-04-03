from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


class PayRequest(BaseModel):
    order_id: int
    method: str  # "credit_card" | "bank_transfer"


class PaymentOut(BaseModel):
    id: int
    order_id: int
    method: str
    transaction_id: str
    status: str
    paid_at: Optional[str] = None


class CallbackPayload(BaseModel):
    transaction_id: str
    status: str
