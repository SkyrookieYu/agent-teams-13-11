"""Seed script — 塞入 5 筆測試訂單."""

import asyncio
import json
import uuid
from datetime import datetime, timezone

import aiosqlite

DATABASE = "data/store.db"


async def seed():
    db = await aiosqlite.connect(DATABASE)
    await db.execute("PRAGMA foreign_keys = ON")

    # 清空舊資料
    await db.executescript(
        """
        DELETE FROM notifications;
        DELETE FROM payments;
        DELETE FROM orders;
        """
    )

    now = datetime.now(timezone.utc).isoformat()

    orders = [
        # (email, amount, currency, status)
        ("alice@example.com", 1500.0, "TWD", "paid"),
        ("bob@example.com", 42.99, "USD", "paid"),
        ("charlie@example.com", 780.0, "TWD", "refunded"),
        ("dave@example.com", 200.0, "TWD", "pending"),
        ("eve@example.com", 55.00, "USD", "pending"),
    ]

    for email, amount, currency, status in orders:
        cursor = await db.execute(
            "INSERT INTO orders (customer_email, amount, currency, status, created_at) VALUES (?, ?, ?, ?, ?)",
            (email, amount, currency, status, now),
        )
        order_id = cursor.lastrowid

        # paid / refunded 的訂單附帶 payment + notification
        if status in ("paid", "refunded"):
            txn_id = str(uuid.uuid4())
            await db.execute(
                "INSERT INTO payments (order_id, method, transaction_id, status, paid_at) VALUES (?, 'credit_card', ?, 'completed', ?)",
                (order_id, txn_id, now),
            )
            payload = json.dumps({"order_id": order_id, "transaction_id": txn_id, "result": "paid", "amount": amount, "currency": currency})
            await db.execute(
                "INSERT INTO notifications (order_id, channel, payload, status, sent_at) VALUES (?, 'email', ?, 'sent', ?)",
                (order_id, payload, now),
            )

        # refunded 的訂單多一筆退款通知
        if status == "refunded":
            refund_payload = json.dumps({"order_id": order_id, "action": "refund", "amount": amount, "currency": currency})
            await db.execute(
                "INSERT INTO notifications (order_id, channel, payload, status, sent_at) VALUES (?, 'email', ?, 'sent', ?)",
                (order_id, refund_payload, now),
            )

    await db.commit()
    await db.close()

    # 驗證
    db = await aiosqlite.connect(DATABASE)
    db.row_factory = aiosqlite.Row
    rows = await db.execute_fetchall("SELECT id, customer_email, status FROM orders ORDER BY id")
    print("=== Seeded Orders ===")
    for r in rows:
        print(f"  #{r['id']} {r['customer_email']} → {r['status']}")

    pay_count = await db.execute_fetchall("SELECT COUNT(*) as c FROM payments")
    notif_count = await db.execute_fetchall("SELECT COUNT(*) as c FROM notifications")
    print(f"\nPayments: {pay_count[0]['c']}, Notifications: {notif_count[0]['c']}")
    await db.close()


if __name__ == "__main__":
    asyncio.run(seed())
