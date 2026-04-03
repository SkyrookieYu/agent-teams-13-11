"""Payment Monolith — 刻意把所有邏輯塞在同一個檔案裡."""

import asyncio
import json
import random
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import aiosqlite
from fastapi import FastAPI, HTTPException

from models import (
    NotificationOut,
    OrderCreate,
    OrderOut,
    OrderShort,
    PaymentOut,
    PayRequest,
    WebhookPayload,
)

DATABASE = "data/store.db"


# ───────────────────────── DB helpers ─────────────────────────


async def get_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(DATABASE)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA foreign_keys = ON")
    return db


async def init_db() -> None:
    db = await get_db()
    try:
        await db.executescript(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_email TEXT NOT NULL,
                amount REAL NOT NULL,
                currency TEXT NOT NULL DEFAULT 'TWD',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id),
                method TEXT NOT NULL,
                transaction_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'processing',
                paid_at TEXT
            );
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id),
                channel TEXT NOT NULL,
                payload TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                sent_at TEXT
            );
            """
        )
        await db.commit()
    finally:
        await db.close()


# ───────────────────────── Lifespan ───────────────────────────


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    yield


app = FastAPI(title="Payment Monolith", lifespan=lifespan)


# ───────────────────────── 7. GET /health ─────────────────────


@app.get("/health")
async def health():
    return {"status": "ok"}


# ───────────────────────── 1. POST /orders ────────────────────


@app.post("/orders")
async def create_order(body: OrderCreate):
    now = datetime.now(timezone.utc).isoformat()
    db = await get_db()
    try:
        cursor = await db.execute(
            "INSERT INTO orders (customer_email, amount, currency, status, created_at) VALUES (?, ?, ?, 'pending', ?)",
            (body.customer_email, body.amount, body.currency, now),
        )
        await db.commit()
        order_id = cursor.lastrowid
    finally:
        await db.close()
    # 故意不套 envelope 格式
    return {"id": order_id, "customer_email": body.customer_email, "amount": body.amount, "currency": body.currency, "status": "pending", "created_at": now}


# ───────────────────────── 2. GET /orders/{id} ────────────────


@app.get("/orders/{order_id}")
async def get_order(order_id: int):
    db = await get_db()
    try:
        row = await db.execute_fetchall("SELECT * FROM orders WHERE id = ?", (order_id,))
        if not row:
            raise HTTPException(status_code=404, detail="Order not found")
        order = dict(row[0])

        payments_rows = await db.execute_fetchall("SELECT * FROM payments WHERE order_id = ?", (order_id,))
        notifications_rows = await db.execute_fetchall("SELECT * FROM notifications WHERE order_id = ?", (order_id,))
    finally:
        await db.close()

    order["payments"] = [dict(r) for r in payments_rows]
    order["notifications"] = [dict(r) for r in notifications_rows]

    # envelope 格式
    return {"status": "ok", "data": OrderOut(**order).model_dump()}


# ───────────────────────── 3. POST /orders/{id}/pay ───────────


@app.post("/orders/{order_id}/pay")
async def pay_order(order_id: int, body: PayRequest):
    # — 驗證訂單 —
    db = await get_db()
    try:
        rows = await db.execute_fetchall("SELECT * FROM orders WHERE id = ?", (order_id,))
        if not rows:
            raise HTTPException(status_code=404, detail="Order not found")
        order = dict(rows[0])
        if order["status"] != "pending":
            # 故意直接 return error dict 而非 raise HTTPException
            return {"error": True, "message": f"Order status is '{order['status']}', expected 'pending'"}

        # — 建立 Payment 紀錄 —
        txn_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        await db.execute(
            "INSERT INTO payments (order_id, method, transaction_id, status, paid_at) VALUES (?, ?, ?, 'processing', NULL)",
            (order_id, body.method, txn_id),
        )
        await db.commit()

        # — 模擬處理延遲 —
        await asyncio.sleep(0.5)

        # — 隨機 10% 失敗 —
        failed = random.random() < 0.10
        if failed:
            payment_status = "failed"
            order_status = "failed"
        else:
            payment_status = "completed"
            order_status = "paid"

        paid_at = datetime.now(timezone.utc).isoformat() if not failed else None

        await db.execute("UPDATE payments SET status = ?, paid_at = ? WHERE transaction_id = ?", (payment_status, paid_at, txn_id))
        await db.execute("UPDATE orders SET status = ? WHERE id = ?", (order_status, order_id))
        await db.commit()

        # — 通知（直接寫在這裡，不是非同步） —
        notification_payload = json.dumps({
            "order_id": order_id,
            "transaction_id": txn_id,
            "result": order_status,
            "amount": order["amount"],
            "currency": order["currency"],
        })
        sent_at = datetime.now(timezone.utc).isoformat()
        # email 通知
        await db.execute(
            "INSERT INTO notifications (order_id, channel, payload, status, sent_at) VALUES (?, 'email', ?, 'sent', ?)",
            (order_id, notification_payload, sent_at),
        )
        # webhook 通知
        await db.execute(
            "INSERT INTO notifications (order_id, channel, payload, status, sent_at) VALUES (?, 'webhook', ?, 'sent', ?)",
            (order_id, notification_payload, sent_at),
        )
        await db.commit()
    finally:
        await db.close()

    # 故意不套 envelope
    return {"order_id": order_id, "transaction_id": txn_id, "payment_status": payment_status, "order_status": order_status}


# ───────────────────────── 4. POST /orders/{id}/refund ────────


@app.post("/orders/{order_id}/refund")
async def refund_order(order_id: int):
    db = await get_db()
    try:
        rows = await db.execute_fetchall("SELECT * FROM orders WHERE id = ?", (order_id,))
        if not rows:
            raise HTTPException(status_code=404, detail="Order not found")
        order = dict(rows[0])
        if order["status"] != "paid":
            raise HTTPException(status_code=400, detail=f"Cannot refund order with status '{order['status']}'")

        await db.execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (order_id,))

        notification_payload = json.dumps({
            "order_id": order_id,
            "action": "refund",
            "amount": order["amount"],
            "currency": order["currency"],
        })
        sent_at = datetime.now(timezone.utc).isoformat()
        await db.execute(
            "INSERT INTO notifications (order_id, channel, payload, status, sent_at) VALUES (?, 'email', ?, 'sent', ?)",
            (order_id, notification_payload, sent_at),
        )
        await db.commit()
    finally:
        await db.close()

    return {"order_id": order_id, "status": "refunded"}


# ───────────────────────── 5. GET /orders/{id}/notifications ──


@app.get("/orders/{order_id}/notifications")
async def get_notifications(order_id: int):
    db = await get_db()
    try:
        # 不先檢查訂單是否存在（故意的不一致）
        rows = await db.execute_fetchall("SELECT * FROM notifications WHERE order_id = ?", (order_id,))
    finally:
        await db.close()
    data = [NotificationOut(**dict(r)).model_dump() for r in rows]
    return {"status": "ok", "data": data}


# ───────────────────────── 6. POST /webhooks/payment-callback ─


@app.post("/webhooks/payment-callback")
async def payment_callback(body: WebhookPayload):
    db = await get_db()
    try:
        rows = await db.execute_fetchall("SELECT * FROM payments WHERE transaction_id = ?", (body.transaction_id,))
        if not rows:
            # 故意用 dict 而非 HTTPException
            return {"error": True, "message": "Transaction not found"}
        payment = dict(rows[0])

        new_status = "completed" if body.status == "completed" else "failed"
        paid_at = datetime.now(timezone.utc).isoformat() if new_status == "completed" else None
        await db.execute("UPDATE payments SET status = ?, paid_at = ? WHERE transaction_id = ?", (new_status, paid_at, body.transaction_id))

        order_status = "paid" if new_status == "completed" else "failed"
        await db.execute("UPDATE orders SET status = ? WHERE id = ?", (order_status, payment["order_id"]))
        await db.commit()
    finally:
        await db.close()

    return {"received": True, "transaction_id": body.transaction_id, "new_status": new_status}


# ───────────────────────── Run ────────────────────────────────

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
