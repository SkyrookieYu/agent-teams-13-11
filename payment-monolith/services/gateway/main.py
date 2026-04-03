from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import aiosqlite
import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from models import OrderCreate, OrderOut, OrderShort, PayRequest

PAYMENT_SERVICE = "http://localhost:8001"
NOTIFICATION_SERVICE = "http://localhost:8002"

DB_PATH = "data/orders.db"


async def init_db(db: aiosqlite.Connection) -> None:
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_email TEXT NOT NULL,
            amount REAL NOT NULL,
            currency TEXT NOT NULL DEFAULT 'TWD',
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL
        )
        """
    )
    await db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    await init_db(db)
    app.state.db = db
    app.state.http = httpx.AsyncClient()
    yield
    await app.state.http.aclose()
    await db.close()


app = FastAPI(title="API Gateway / Order Service", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _get_order(order_id: int) -> dict:
    db: aiosqlite.Connection = app.state.db
    cursor = await db.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    row = await cursor.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return dict(row)


async def _update_order_status(order_id: int, status: str) -> dict:
    db: aiosqlite.Connection = app.state.db
    await db.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
    await db.commit()
    return await _get_order(order_id)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.post("/orders")
async def create_order(body: OrderCreate):
    db: aiosqlite.Connection = app.state.db
    now = datetime.now(timezone.utc).isoformat()
    cursor = await db.execute(
        "INSERT INTO orders (customer_email, amount, currency, status, created_at) VALUES (?, ?, ?, 'pending', ?)",
        (body.customer_email, body.amount, body.currency, now),
    )
    await db.commit()
    order = await _get_order(cursor.lastrowid)
    return order


@app.get("/orders/{order_id}")
async def get_order(order_id: int):
    order = await _get_order(order_id)
    http: httpx.AsyncClient = app.state.http

    async def fetch_payments():
        try:
            resp = await http.get(f"{PAYMENT_SERVICE}/payments/by-order/{order_id}")
            resp.raise_for_status()
            body = resp.json()
            return body.get("data", [])
        except Exception:
            return []

    async def fetch_notifications():
        try:
            resp = await http.get(f"{NOTIFICATION_SERVICE}/by-order/{order_id}")
            resp.raise_for_status()
            body = resp.json()
            return body.get("data", [])
        except Exception:
            return []

    payments, notifications = await asyncio.gather(
        fetch_payments(), fetch_notifications()
    )

    data = OrderOut(
        **order,
        payments=payments,
        notifications=notifications,
    )
    return {"status": "ok", "data": data.model_dump()}


@app.post("/orders/{order_id}/pay")
async def pay_order(order_id: int, body: PayRequest):
    order = await _get_order(order_id)
    if order["status"] != "pending":
        raise HTTPException(status_code=400, detail="Order is not pending")

    http: httpx.AsyncClient = app.state.http

    # Call Payment Service
    pay_resp = await http.post(
        f"{PAYMENT_SERVICE}/pay",
        json={"order_id": order_id, "method": body.method},
    )
    if pay_resp.status_code != 200:
        raise HTTPException(status_code=pay_resp.status_code, detail=pay_resp.text)
    pay_data = pay_resp.json()

    transaction_id = pay_data["transaction_id"]
    payment_status = pay_data["payment_status"]  # "completed" | "failed"
    order_status = "paid" if payment_status == "completed" else "failed"

    await _update_order_status(order_id, order_status)

    # Send notifications (email + webhook)
    notification_payload = json.dumps({
        "order_id": order_id,
        "transaction_id": transaction_id,
        "result": order_status,
        "amount": order["amount"],
        "currency": order["currency"],
    })

    for channel in ("email", "webhook"):
        try:
            await http.post(
                f"{NOTIFICATION_SERVICE}/notify",
                json={
                    "order_id": order_id,
                    "channel": channel,
                    "payload": notification_payload,
                },
            )
        except Exception:
            pass

    return {
        "order_id": order_id,
        "transaction_id": transaction_id,
        "payment_status": payment_status,
        "order_status": order_status,
    }


@app.post("/orders/{order_id}/refund")
async def refund_order(order_id: int):
    order = await _get_order(order_id)
    if order["status"] != "paid":
        raise HTTPException(status_code=400, detail="Order is not paid")

    await _update_order_status(order_id, "refunded")

    http: httpx.AsyncClient = app.state.http
    refund_payload = json.dumps({
        "order_id": order_id,
        "action": "refund",
        "amount": order["amount"],
        "currency": order["currency"],
    })

    try:
        await http.post(
            f"{NOTIFICATION_SERVICE}/notify",
            json={
                "order_id": order_id,
                "channel": "email",
                "payload": refund_payload,
            },
        )
    except Exception:
        pass

    return {"order_id": order_id, "status": "refunded"}


@app.get("/orders/{order_id}/notifications")
async def get_order_notifications(order_id: int):
    http: httpx.AsyncClient = app.state.http
    resp = await http.get(f"{NOTIFICATION_SERVICE}/by-order/{order_id}")
    return resp.json()


class PaymentCallbackBody(BaseModel):
    transaction_id: str
    status: str


@app.post("/webhooks/payment-callback")
async def payment_callback(body: PaymentCallbackBody):
    http: httpx.AsyncClient = app.state.http

    resp = await http.post(
        f"{PAYMENT_SERVICE}/callback",
        json={"transaction_id": body.transaction_id, "status": body.status},
    )
    if resp.status_code != 200:
        raise HTTPException(status_code=resp.status_code, detail=resp.text)

    cb_data = resp.json()
    order_id = cb_data.get("order_id")
    new_status = "paid" if body.status == "completed" else "failed"

    if order_id:
        await _update_order_status(order_id, new_status)

    return {
        "received": True,
        "transaction_id": body.transaction_id,
        "new_status": new_status,
    }


class StatusUpdateBody(BaseModel):
    status: str


@app.patch("/orders/{order_id}/status")
async def update_order_status(order_id: int, body: StatusUpdateBody):
    await _get_order(order_id)  # ensure exists
    await _update_order_status(order_id, body.status)
    return {"order_id": order_id, "status": body.status}


@app.get("/health")
async def health():
    return {"status": "ok", "service": "gateway"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
