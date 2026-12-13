"""Reproducible, idempotent seed script for food_delivery_db."""

from __future__ import annotations

import datetime as dt
import os
import random
from decimal import Decimal
from pathlib import Path

import psycopg
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

FIRST_NAMES = [
    "Aarav", "Vivaan", "Aditya", "Arjun", "Rohan", "Karthik", "Vikram", "Nikhil",
    "Ananya", "Diya", "Saanvi", "Neha", "Priya", "Kavya", "Riya", "Sneha",
]
LAST_NAMES = [
    "Sharma", "Verma", "Patel", "Reddy", "Nair", "Iyer", "Kulkarni", "Joshi",
    "Mehta", "Gupta", "Singh", "Rao", "Das", "Kapoor", "Malhotra", "Jain",
]
CITIES = [
    ("Bengaluru", "Karnataka", "560001", ["Indiranagar", "Koramangala", "Whitefield", "HSR Layout"]),
    ("Mumbai", "Maharashtra", "400001", ["Bandra West", "Andheri West", "Powai", "Lower Parel"]),
    ("New Delhi", "Delhi", "110001", ["Connaught Place", "Hauz Khas", "Saket", "Dwarka"]),
    ("Hyderabad", "Telangana", "500001", ["Banjara Hills", "Madhapur", "Gachibowli", "Jubilee Hills"]),
    ("Pune", "Maharashtra", "411001", ["Koregaon Park", "Viman Nagar", "Baner", "Kothrud"]),
    ("Chennai", "Tamil Nadu", "600001", ["Adyar", "T Nagar", "Velachery", "Anna Nagar"]),
]

RESTAURANTS_DATA = [
    ("Biryani Blues", "Biryani & Mughlai", "mid", False),
    ("Dosa Plaza", "South Indian", "budget", True),
    ("Tandoor Junction", "North Indian", "mid", False),
    ("Wok Express", "Chinese & Asian", "mid", False),
    ("La Pinoz Kitchen", "Pizza & Italian", "mid", False),
    ("Green Bowl Co", "Healthy & Salads", "premium", True),
    ("Chai & Samosa", "Street Food & Snacks", "budget", True),
    ("Coastal Curry", "Seafood & Coastal", "premium", False),
    ("Burger Craft", "Burgers & Fast Food", "budget", False),
    ("Royal Thali", "Rajasthani & Gujarati", "mid", True),
    ("Momo Street", "Tibetan & Momos", "budget", False),
    ("Gelato & More", "Desserts & Beverages", "mid", True),
]

MENU_CATEGORIES = [
    ("Starters", 1),
    ("Main Course", 2),
    ("Biryani & Rice", 3),
    ("Breads", 4),
    ("Combos", 5),
    ("Beverages", 6),
    ("Desserts", 7),
]

MENU_ITEM_POOL = [
    ("Paneer Tikka", True, 280),
    ("Chicken Biryani", False, 340),
    ("Masala Dosa", True, 160),
    ("Butter Chicken", False, 390),
    ("Veg Hakka Noodles", True, 220),
    ("Margherita Pizza", True, 299),
    ("Quinoa Salad Bowl", True, 350),
    ("Cold Coffee", True, 140),
    ("Gulab Jamun (2 pcs)", True, 99),
    ("Tandoori Roti", True, 45),
    ("Crispy Chicken Burger", False, 210),
    ("Dal Makhani", True, 260),
    ("Steamed Chicken Momos", False, 180),
    ("Fish Curry Meal", False, 420),
    ("Mango Lassi", True, 130),
]

REFUND_REASONS = [
    "Order delivered late",
    "Missing item in order",
    "Food spilled during delivery",
    "Order cancelled by restaurant",
    "Wrong dish delivered",
]


def _get_conn() -> psycopg.Connection:
    host = os.getenv("FOOD_DELIVERY_DB_HOST") or os.getenv("COMPANY_A_DB_HOST", "localhost")
    port = int(os.getenv("FOOD_DELIVERY_DB_PORT") or os.getenv("COMPANY_A_DB_PORT", "5432"))
    user = os.getenv("FOOD_DELIVERY_DB_USER") or os.getenv("COMPANY_A_DB_USER", "postgres")
    pw = os.getenv("FOOD_DELIVERY_DB_PASSWORD") or os.getenv("COMPANY_A_DB_PASSWORD")
    if not pw:
        raise RuntimeError("Missing database password in .env.")
    return psycopg.connect(
        host=host, port=port, dbname="food_delivery_db", user=user, password=pw
    )


def seed_database() -> None:
    rng = random.Random(101)
    ist = dt.timezone(dt.timedelta(hours=5, minutes=30))
    start_ts = dt.datetime(2024, 1, 1, 8, 0, tzinfo=ist)
    end_ts = dt.datetime(2026, 12, 12, 23, 30, tzinfo=ist)
    total_sec = int((end_ts - start_ts).total_seconds())

    with _get_conn() as conn:
        with conn.transaction():
            cur = conn.cursor()
            if cur.execute("SELECT COUNT(*) FROM customers").fetchone()[0] > 0:
                print("food_delivery_db already seeded. Skipping duplicate seed.")
                return

            # 1. Customers (500)
            cust_rows = []
            for i in range(1, 501):
                fn, ln = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
                city, state, pin, _ = rng.choice(CITIES)
                tier = rng.choices(["standard", "pro", "vip"], weights=[60, 28, 12])[0]
                cust_rows.append(
                    (
                        f"{fn} {ln}",
                        f"{fn.lower()}.{ln.lower()}.{i}@foodmail.example",
                        f"+91-{rng.randint(7000000000, 9999999999)}",
                        city,
                        state,
                        pin,
                        tier,
                        start_ts + dt.timedelta(seconds=rng.randint(0, total_sec // 2)),
                    )
                )
            cur.executemany(
                "INSERT INTO customers (full_name, email, phone, city, state, pin_code, membership_tier, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                cust_rows,
            )
            cust_ids = [r[0] for r in cur.execute("SELECT customer_id FROM customers ORDER BY customer_id").fetchall()]

            # 2. Restaurants (12) & 3. Branches (36)
            cur.executemany(
                "INSERT INTO restaurants (name, cuisine_type, price_tier, is_pure_veg) VALUES (%s, %s, %s, %s)",
                RESTAURANTS_DATA,
            )
            rest_ids = [r[0] for r in cur.execute("SELECT restaurant_id, is_pure_veg FROM restaurants ORDER BY restaurant_id").fetchall()]
            rest_veg = dict(cur.execute("SELECT restaurant_id, is_pure_veg FROM restaurants").fetchall())

            branch_rows = []
            for rid in rest_ids:
                for city, _, pin, locs in rng.sample(CITIES, k=3):
                    loc = rng.choice(locs)
                    branch_rows.append(
                        (rid, f"{loc} Branch", city, loc, pin, rng.random() > 0.05, rng.randint(12, 40))
                    )
            cur.executemany(
                "INSERT INTO restaurant_branches (restaurant_id, branch_name, city, locality, pin_code, is_open, avg_prep_mins) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                branch_rows,
            )
            branches = cur.execute("SELECT branch_id, restaurant_id, city FROM restaurant_branches ORDER BY branch_id").fetchall()

            # 4. Menu Categories (7) & 5. Menu Items (~96)
            cur.executemany(
                "INSERT INTO menu_categories (name, display_order) VALUES (%s, %s)",
                MENU_CATEGORIES,
            )
            mcat_ids = [r[0] for r in cur.execute("SELECT menu_category_id FROM menu_categories ORDER BY menu_category_id").fetchall()]

            mitem_rows = []
            for rid in rest_ids:
                pure_veg = rest_veg[rid]
                for idx, (iname, is_veg, base_p) in enumerate(rng.sample(MENU_ITEM_POOL, k=8)):
                    if pure_veg and not is_veg:
                        iname = f"Paneer {iname}"
                        is_veg = True
                    price = Decimal(str(round(base_p * rng.uniform(0.85, 1.25), 2)))
                    mitem_rows.append(
                        (rid, mcat_ids[idx % len(mcat_ids)], iname, is_veg, price, rng.random() > 0.05)
                    )
            cur.executemany(
                "INSERT INTO menu_items (restaurant_id, menu_category_id, item_name, is_veg, price_inr, is_available) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                mitem_rows,
            )
            items_by_rest: dict[int, list[tuple[int, Decimal]]] = {}
            for iid, rid, p in cur.execute("SELECT item_id, restaurant_id, price_inr FROM menu_items").fetchall():
                items_by_rest.setdefault(rid, []).append((iid, p))

            # 6. Coupons (8)
            coupons_data = [
                ("WELCOME50", "flat", Decimal("50.00"), Decimal("199.00"), dt.date(2026, 12, 31), True),
                ("SAVE20", "percent", Decimal("20.00"), Decimal("299.00"), dt.date(2026, 12, 31), True),
                ("FEAST100", "flat", Decimal("100.00"), Decimal("499.00"), dt.date(2026, 12, 31), True),
                ("BINGE15", "percent", Decimal("15.00"), Decimal("249.00"), dt.date(2026, 6, 30), False),
                ("FREEDEL", "flat", Decimal("40.00"), Decimal("149.00"), dt.date(2026, 12, 31), True),
            ]
            cur.executemany(
                "INSERT INTO coupons (code, discount_type, discount_value, min_order_inr, valid_until, is_active) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                coupons_data,
            )
            coupon_ids = [r[0] for r in cur.execute("SELECT coupon_id FROM coupons ORDER BY coupon_id").fetchall()]

            # 7. Delivery Partners (60)
            partner_rows = []
            for i in range(1, 61):
                fn, ln = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
                city = rng.choice(CITIES)[0]
                vehicle = rng.choice(["bike", "scooter", "ev_scooter", "bicycle"])
                partner_rows.append(
                    (f"{fn} {ln}", f"+91-98{i:08d}", city, vehicle, rng.random() > 0.08, dt.date(2024, 1, 1) + dt.timedelta(days=rng.randint(0, 700)))
                )
            cur.executemany(
                "INSERT INTO delivery_partners (full_name, phone, city, vehicle_type, is_active, joined_on) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                partner_rows,
            )
            partner_ids = [r[0] for r in cur.execute("SELECT partner_id FROM delivery_partners ORDER BY partner_id").fetchall()]

            # 8. Orders (2,000) & 9. Order Items (~5,000)
            statuses = ["delivered", "out_for_delivery", "preparing", "accepted", "placed", "cancelled"]
            weights = [70, 5, 4, 4, 4, 13]
            order_rows = []
            order_meta = []

            for _ in range(2000):
                cid = rng.choice(cust_ids)
                bid, rid, _ = rng.choice(branches)
                coupon_id = rng.choice(coupon_ids) if rng.random() < 0.30 else None
                ostatus = rng.choices(statuses, weights=weights)[0]
                odate = start_ts + dt.timedelta(seconds=rng.randint(0, total_sec))
                del_fee = Decimal(str(rng.choice([0, 25, 35, 45])))
                order_rows.append((cid, bid, coupon_id, ostatus, odate, Decimal("0.00"), Decimal("0.00"), del_fee, Decimal("0.00")))
                order_meta.append((cid, rid, coupon_id, ostatus, odate, del_fee))

            cur.executemany(
                "INSERT INTO orders (customer_id, branch_id, coupon_id, order_status, ordered_at, subtotal_inr, discount_inr, delivery_fee_inr, total_amount_inr) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                order_rows,
            )
            order_ids = [r[0] for r in cur.execute("SELECT order_id FROM orders ORDER BY order_id").fetchall()]

            oitem_rows = []
            order_updates = []
            order_totals: list[Decimal] = []
            for idx, oid in enumerate(order_ids):
                _, rid, coupon_id, _, _, del_fee = order_meta[idx]
                ritems = items_by_rest[rid]
                chosen = rng.sample(ritems, k=rng.randint(1, min(4, len(ritems))))
                sub = Decimal("0.00")
                for iid, price in chosen:
                    qty = rng.choices([1, 2, 3], weights=[65, 25, 10])[0]
                    lt = (price * qty).quantize(Decimal("0.01"))
                    sub += lt
                    oitem_rows.append((oid, iid, qty, price, lt))
                disc = Decimal("50.00") if coupon_id and sub >= 200 else Decimal("0.00")
                tot = max(Decimal("0.00"), sub - disc + del_fee)
                order_updates.append((sub, disc, tot, oid))
                order_totals.append(tot)

            cur.executemany(
                "INSERT INTO order_items (order_id, item_id, quantity, unit_price_inr, line_total_inr) "
                "VALUES (%s, %s, %s, %s, %s)",
                oitem_rows,
            )
            cur.executemany(
                "UPDATE orders SET subtotal_inr = %s, discount_inr = %s, total_amount_inr = %s WHERE order_id = %s",
                order_updates,
            )

            # 10. Delivery Assignments (~1,750, intentionally leaving placed/some cancelled unassigned)
            assign_rows = []
            for idx, oid in enumerate(order_ids):
                _, _, _, ostatus, odate, _ = order_meta[idx]
                if ostatus in ("placed", "accepted") or (ostatus == "cancelled" and rng.random() < 0.6):
                    continue
                pid = rng.choice(partner_ids)
                astatus = "delivered" if ostatus == "delivered" else ("cancelled" if ostatus == "cancelled" else "picked_up")
                assigned_at = odate + dt.timedelta(minutes=rng.randint(2, 10))
                picked_at = assigned_at + dt.timedelta(minutes=rng.randint(10, 25)) if astatus in ("picked_up", "delivered") else None
                deliv_at = picked_at + dt.timedelta(minutes=rng.randint(12, 40)) if astatus == "delivered" and picked_at else None
                dist = Decimal(str(round(rng.uniform(0.8, 11.5), 2)))
                assign_rows.append((oid, pid, astatus, assigned_at, picked_at, deliv_at, dist))

            cur.executemany(
                "INSERT INTO delivery_assignments (order_id, partner_id, assignment_status, assigned_at, picked_up_at, delivered_at, distance_km) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                assign_rows,
            )

            # 11. Payments (2,000) & 12. Refunds (~150)
            pay_rows = []
            for idx, oid in enumerate(order_ids):
                _, _, _, ostatus, odate, _ = order_meta[idx]
                tot = order_totals[idx]
                pmethod = rng.choices(["upi", "credit_card", "debit_card", "wallet", "cod"], weights=[50, 15, 10, 12, 13])[0]
                if ostatus == "cancelled":
                    pstatus = rng.choices(["refunded", "failed", "pending"], weights=[45, 45, 10])[0]
                elif ostatus == "placed":
                    pstatus = rng.choices(["pending", "failed"], weights=[70, 30])[0]
                else:
                    pstatus = "paid" if pmethod != "cod" or ostatus == "delivered" else "pending"
                paid_at = odate + dt.timedelta(minutes=rng.randint(1, 5)) if pstatus in ("paid", "refunded") else None
                pay_rows.append((oid, pmethod, pstatus, tot, paid_at))

            cur.executemany(
                "INSERT INTO payments (order_id, payment_method, payment_status, amount_inr, paid_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                pay_rows,
            )

            refund_candidates = cur.execute(
                "SELECT p.order_id, p.payment_id, p.amount_inr, o.ordered_at "
                "FROM payments p JOIN orders o ON p.order_id = o.order_id "
                "WHERE p.payment_status = 'refunded' OR (o.order_status = 'delivered' AND p.payment_status = 'paid') "
                "ORDER BY CASE WHEN p.payment_status = 'refunded' THEN 0 ELSE 1 END, p.order_id "
                "LIMIT 160"
            ).fetchall()
            refund_rows = []
            for oid, pid, amt, odate in refund_candidates:
                rstatus = rng.choices(["processed", "initiated", "rejected"], weights=[70, 20, 10])[0]
                req_at = odate + dt.timedelta(hours=rng.randint(1, 24))
                proc_at = req_at + dt.timedelta(hours=rng.randint(2, 48)) if rstatus == "processed" else None
                ramt = amt if rstatus != "rejected" else Decimal("0.00")
                refund_rows.append((oid, pid, rng.choice(REFUND_REASONS), rstatus, ramt, req_at, proc_at))

            cur.executemany(
                "INSERT INTO refunds (order_id, payment_id, reason, refund_status, refund_amount_inr, requested_at, processed_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                refund_rows,
            )

            # 13. Reviews (~800, some with NULL delivery_rating / comment)
            delivered_orders = cur.execute(
                "SELECT o.order_id, o.customer_id, rb.restaurant_id, o.ordered_at "
                "FROM orders o JOIN restaurant_branches rb ON o.branch_id = rb.branch_id "
                "WHERE o.order_status = 'delivered' LIMIT 800"
            ).fetchall()
            rev_rows = []
            for oid, cid, rid, odate in delivered_orders:
                fr = rng.choices([5, 4, 3, 2, 1], weights=[45, 28, 14, 7, 6])[0]
                dr = rng.choice([5, 4, 3, 2, 1, None])
                cmt = f"Food quality {fr}/5." if rng.random() > 0.25 else None
                rev_rows.append((oid, cid, rid, fr, dr, cmt, odate + dt.timedelta(hours=rng.randint(2, 48))))
            cur.executemany(
                "INSERT INTO reviews (order_id, customer_id, restaurant_id, food_rating, delivery_rating, comment, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                rev_rows,
            )

            print("food_delivery_db seeded successfully!")


if __name__ == "__main__":
    seed_database()
