"""Seed script for microservices — creates 5 test orders via the Gateway API."""

import asyncio
import httpx

GATEWAY = "http://localhost:8000"


async def seed():
    async with httpx.AsyncClient(timeout=10) as http:
        orders = [
            {"customer_email": "alice@example.com", "amount": 1500.0, "currency": "TWD"},
            {"customer_email": "bob@example.com", "amount": 42.99, "currency": "USD"},
            {"customer_email": "charlie@example.com", "amount": 780.0, "currency": "TWD"},
            {"customer_email": "dave@example.com", "amount": 200.0, "currency": "TWD"},
            {"customer_email": "eve@example.com", "amount": 55.00, "currency": "USD"},
        ]

        order_ids = []
        for o in orders:
            resp = await http.post(f"{GATEWAY}/orders", json=o)
            data = resp.json()
            order_ids.append(data["id"])
            print(f"  Created order #{data['id']} {o['customer_email']} → pending")

        # Pay orders 1 and 2
        for oid in order_ids[:2]:
            resp = await http.post(f"{GATEWAY}/orders/{oid}/pay", json={"method": "credit_card"})
            data = resp.json()
            print(f"  Paid order #{oid} → {data.get('order_status', data)}")

        # Refund order 3: pay first, then refund
        oid3 = order_ids[2]
        resp = await http.post(f"{GATEWAY}/orders/{oid3}/pay", json={"method": "credit_card"})
        pay_data = resp.json()
        print(f"  Paid order #{oid3} → {pay_data.get('order_status', pay_data)}")
        if pay_data.get("order_status") == "paid":
            resp = await http.post(f"{GATEWAY}/orders/{oid3}/refund")
            data = resp.json()
            print(f"  Refunded order #{oid3} → {data.get('status', data)}")
        else:
            print(f"  Skipped refund for #{oid3} (payment failed)")

        # Orders 4 and 5 stay pending
        print(f"  Order #{order_ids[3]} stays pending")
        print(f"  Order #{order_ids[4]} stays pending")

        # Summary
        print("\n=== Summary ===")
        for oid in order_ids:
            resp = await http.get(f"{GATEWAY}/orders/{oid}")
            data = resp.json()["data"]
            print(f"  #{data['id']} {data['customer_email']} → {data['status']}  "
                  f"(payments: {len(data['payments'])}, notifications: {len(data['notifications'])})")


if __name__ == "__main__":
    print("Seeding via Gateway API...")
    asyncio.run(seed())
