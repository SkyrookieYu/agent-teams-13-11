from __future__ import annotations

import asyncio
import random
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite
from fastapi import FastAPI, HTTPException

from models import CallbackPayload, PaymentOut, PayRequest

DB_PATH = Path(__file__).resolve().parent / "data" / "payments.db"


async def _get_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    return db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await _get_db()
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS payments (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id    INTEGER NOT NULL,
            method      TEXT    NOT NULL,
            transaction_id TEXT NOT NULL,
            status      TEXT    NOT NULL DEFAULT 'processing',
            paid_at     TEXT
        )
        """
    )
    await db.commit()
    await db.close()
    yield


app = FastAPI(title="Payment Processor", lifespan=lifespan)


@app.post("/pay")
async def pay(req: PayRequest) -> dict[str, Any]:
    transaction_id = str(uuid.uuid4())

    db = await _get_db()
    try:
        await db.execute(
            "INSERT INTO payments (order_id, method, transaction_id, status) VALUES (?, ?, ?, ?)",
            (req.order_id, req.method, transaction_id, "processing"),
        )
        await db.commit()

        # Simulate payment processing delay
        await asyncio.sleep(0.5)

        # 10% random failure
        if random.random() < 0.10:
            status = "failed"
            paid_at = None
        else:
            status = "completed"
            paid_at = datetime.now(timezone.utc).isoformat()

        if paid_at:
            await db.execute(
                "UPDATE payments SET status = ?, paid_at = ? WHERE transaction_id = ?",
                (status, paid_at, transaction_id),
            )
        else:
            await db.execute(
                "UPDATE payments SET status = ? WHERE transaction_id = ?",
                (status, transaction_id),
            )
        await db.commit()
    finally:
        await db.close()

    return {
        "order_id": req.order_id,
        "transaction_id": transaction_id,
        "payment_status": status,
    }


@app.post("/callback")
async def callback(payload: CallbackPayload) -> dict[str, Any]:
    db = await _get_db()
    try:
        cursor = await db.execute(
            "SELECT * FROM payments WHERE transaction_id = ?",
            (payload.transaction_id,),
        )
        row = await cursor.fetchone()

        if row is None:
            raise HTTPException(
                status_code=404,
                detail=f"Payment with transaction_id '{payload.transaction_id}' not found",
            )

        paid_at = (
            datetime.now(timezone.utc).isoformat()
            if payload.status == "completed"
            else None
        )

        await db.execute(
            "UPDATE payments SET status = ?, paid_at = ? WHERE transaction_id = ?",
            (payload.status, paid_at, payload.transaction_id),
        )
        await db.commit()
    finally:
        await db.close()

    return {
        "transaction_id": payload.transaction_id,
        "order_id": row["order_id"],
        "new_status": payload.status,
    }


@app.get("/payments/by-order/{order_id}")
async def payments_by_order(order_id: int) -> dict[str, Any]:
    db = await _get_db()
    try:
        cursor = await db.execute(
            "SELECT * FROM payments WHERE order_id = ?", (order_id,)
        )
        rows = await cursor.fetchall()
    finally:
        await db.close()

    data = [PaymentOut(**dict(r)).model_dump() for r in rows]
    return {"status": "ok", "data": data}


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "payment"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8001)
