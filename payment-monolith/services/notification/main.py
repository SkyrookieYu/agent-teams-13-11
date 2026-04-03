from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import List

import aiosqlite
import uvicorn
from fastapi import FastAPI, HTTPException

from models import NotificationOut, NotifyRequest

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "notifications.db")


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                channel TEXT NOT NULL,
                payload TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                sent_at TEXT
            )
            """
        )
        await db.commit()
    yield


app = FastAPI(title="Notification Service", lifespan=lifespan)


@app.post("/notify")
async def notify(req: NotifyRequest):
    sent_at = datetime.now(timezone.utc).isoformat()
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                "INSERT INTO notifications (order_id, channel, payload, status, sent_at) VALUES (?, ?, ?, ?, ?)",
                (req.order_id, req.channel, req.payload, "sent", sent_at),
            )
            await db.commit()
            notification_id = cursor.lastrowid
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    return {
        "id": notification_id,
        "order_id": req.order_id,
        "channel": req.channel,
        "status": "sent",
    }


@app.get("/by-order/{order_id}")
async def by_order(order_id: int):
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM notifications WHERE order_id = ?", (order_id,)
            )
            rows = await cursor.fetchall()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    data: List[dict] = [
        NotificationOut(**dict(row)).model_dump() for row in rows
    ]
    return {"status": "ok", "data": data}


@app.get("/health")
async def health():
    return {"status": "ok", "service": "notification"}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8002)
