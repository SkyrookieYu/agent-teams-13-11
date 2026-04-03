from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class OrderCreate(BaseModel):
    customer_email: str
    amount: float
    currency: str = Field(default="TWD", pattern="^(TWD|USD)$")


class OrderShort(BaseModel):
    id: int
    customer_email: str
    amount: float
    currency: str
    status: str
    created_at: str


class OrderOut(BaseModel):
    id: int
    customer_email: str
    amount: float
    currency: str
    status: str
    created_at: str
    payments: list[dict] = []
    notifications: list[dict] = []


class PayRequest(BaseModel):
    method: str = Field(default="credit_card", pattern="^(credit_card|bank_transfer)$")
