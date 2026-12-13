"""Reproducible, idempotent seed script for ShopSphere (shopsphere_db)."""

from __future__ import annotations

import datetime as dt
import os
import random
import sys
from decimal import Decimal
from pathlib import Path

import psycopg
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

FIRST_NAMES = [
    "Aarav", "Vivaan", "Aditya", "Vihaan", "Arjun", "Sai", "Reyansh", "Ayaan",
    "Krishna", "Ishaan", "Rohan", "Karthik", "Siddharth", "Rahul", "Vikram",
    "Ananya", "Diya", "Saanvi", "Aadhya", "Kiara", "Myra", "Pari", "Ira",
    "Neha", "Priya", "Pooja", "Kavya", "Shruti", "Meera", "Riya",
]

LAST_NAMES = [
    "Sharma", "Verma", "Patel", "Reddy", "Nair", "Iyer", "Kulkarni", "Joshi",
    "Mehta", "Gupta", "Agarwal", "Singh", "Yadav", "Chauhan", "Deshmukh",
    "Bhat", "Rao", "Das", "Bose", "Banerjee", "Chatterjee", "Kapoor",
    "Malhotra", "Khanna", "Tiwari", "Pandey", "Mishra", "Saxena", "Jain", "Shah",
]

LOCATIONS = [
    ("New Delhi", "Delhi", "110001"),
    ("Mumbai", "Maharashtra", "400001"),
    ("Bengaluru", "Karnataka", "560001"),
    ("Hyderabad", "Telangana", "500001"),
    ("Chennai", "Tamil Nadu", "600001"),
    ("Kolkata", "West Bengal", "700001"),
    ("Pune", "Maharashtra", "411001"),
    ("Ahmedabad", "Gujarat", "380001"),
    ("Jaipur", "Rajasthan", "302001"),
    ("Lucknow", "Uttar Pradesh", "226001"),
    ("Chandigarh", "Chandigarh", "160001"),
    ("Kochi", "Kerala", "682001"),
    ("Indore", "Madhya Pradesh", "452001"),
    ("Patna", "Bihar", "800001"),
    ("Bhubaneswar", "Odisha", "751001"),
    ("Surat", "Gujarat", "395001"),
    ("Nagpur", "Maharashtra", "440001"),
    ("Coimbatore", "Tamil Nadu", "641001"),
]

STREET_PREFIXES = [
    "MG Road", "Brigade Road", "Linking Road", "Banjara Hills", "Anna Salai",
    "Park Street", "FC Road", "CG Road", "MI Road", "Gomti Nagar",
    "Sector 17", "Marine Drive", "Indiranagar 100ft Road", "Koramangala 4th Block",
]

CATEGORIES_DATA = [
    ("Electronics", "electronics", None, "Consumer electronics and gadgets"),
    ("Smartphones", "smartphones", "Electronics", "5G smartphones and mobile accessories"),
    ("Laptops & Tablets", "laptops-tablets", "Electronics", "Work, gaming, and study laptops"),
    ("Audio & Wearables", "audio-wearables", "Electronics", "Earbuds, headphones, and smartwatches"),
    ("Men's Fashion", "mens-fashion", None, "Apparel and ethnic wear for men"),
    ("Women's Fashion", "womens-fashion", None, "Ethnic, western, and casual wear"),
    ("Footwear", "footwear", None, "Sports, formal, and casual footwear"),
    ("Home & Kitchen", "home-kitchen", None, "Cookware, appliances, and storage"),
    ("Furniture", "furniture", None, "Home office and living room furniture"),
    ("Beauty & Personal Care", "beauty-personal-care", None, "Skincare, haircare, and grooming"),
    ("Books & Stationery", "books-stationery", None, "Fiction, exam prep, and office supplies"),
    ("Sports & Fitness", "sports-fitness", None, "Gym equipment, yoga, and outdoor sports"),
    ("Grocery & Gourmet", "grocery-gourmet", None, "Staples, tea, coffee, and dry fruits"),
    ("Baby & Kids", "baby-kids", None, "Toys, baby care, and kids clothing"),
    ("Watches & Jewellery", "watches-jewellery", None, "Analog, smart watches, and fashion jewellery"),
]

CATEGORY_TEMPLATES = {
    "Electronics": (["boAt", "Philips", "TP-Link", "Anker", "Portronics"], ["Power Bank 20000mAh", "Wi-Fi 6 Router", "USB-C Hub", "Smart LED Bulb", "Surge Protector"], (499, 4999), 18.0),
    "Smartphones": (["Redmi", "Samsung", "OnePlus", "Realme", "Vivo"], ["5G Smartphone 128GB", "Pro 5G Phone 256GB", "Fast Charger 67W", "Tempered Glass Pack", "MagSafe Case"], (299, 54999), 18.0),
    "Laptops & Tablets": (["HP", "Lenovo", "Dell", "ASUS", "Acer"], ["SlimBook i5 16GB", "Ryzen 5 Laptop", "11-inch Android Tablet", "Wireless Mouse", "Laptop Cooling Pad"], (699, 74999), 18.0),
    "Audio & Wearables": (["boAt", "Noise", "JBL", "Sony", "Fire-Boltt"], ["Airdopes TWS", "AMOLED Smartwatch", "Bluetooth Soundbar", "ANC Headphones", "Fitness Band"], (899, 14999), 18.0),
    "Men's Fashion": (["Allen Solly", "Peter England", "Fabindia", "Van Heusen", "Levis"], ["Cotton Formal Shirt", "Slim Fit Chinos", "Linen Kurta", "Polo T-Shirt", "Denim Jeans"], (599, 3499), 12.0),
    "Women's Fashion": (["Biba", "Fabindia", "W", "Global Desi", "Aurelia"], ["Anarkali Kurta Set", "Cotton Palazzo", "Printed Maxi Dress", "Silk Dupatta", "Denim Jacket"], (699, 4999), 12.0),
    "Footwear": (["Bata", "Woodland", "Campus", "Puma", "Red Tape"], ["Running Shoes", "Leather Formal Shoes", "Canvas Sneakers", "Trekking Sandals", "Memory Foam Loafers"], (799, 5999), 12.0),
    "Home & Kitchen": (["Prestige", "Milton", "Pigeon", "Butterfly", "Borosil"], ["Induction Cooktop", "Mixer Grinder 750W", "Thermosteel Flask", "Non-Stick Cookware Set", "Air Fryer 4.5L"], (449, 8999), 18.0),
    "Furniture": (["Wakefit", "Nilkamal", "Sleepyhead", "Solimo", "Urban Ladder"], ["Ergonomic Office Chair", "Engineered Wood Desk", "Orthopedic Mattress", "Bookshelf 4-Tier", "Foldable Study Table"], (1999, 22999), 18.0),
    "Beauty & Personal Care": (["Mamaearth", "Minimalist", "Lakme", "Plum", "Beardo"], ["Vitamin C Serum", "SPF 50 Sunscreen", "Onion Hair Oil", "Matte Lipstick", "Beard Grooming Kit"], (249, 1499), 18.0),
    "Books & Stationery": (["Penguin", "Classmate", "Parker", "Oxford", "Arihant"], ["Notebook Pack of 6", "Fountain Pen", "UPSC General Studies Guide", "Bestseller Paperback", "Desk Organizer"], (199, 1299), 5.0),
    "Sports & Fitness": (["Nivia", "Cosco", "Boldfit", "Strauss", "Yonex"], ["Anti-Slip Yoga Mat", "Adjustable Dumbbells", "Badminton Racket", "Football Size 5", "Resistance Bands Set"], (299, 4499), 12.0),
    "Grocery & Gourmet": (["Tata Sampann", "Organic India", "Happilo", "Aashirvaad", "Vahdam"], ["Almonds 500g", "Darjeeling Green Tea", "Cold Pressed Mustard Oil", "Toor Dal 2kg", "Filter Coffee Powder"], (199, 1499), 5.0),
    "Baby & Kids": (["Mee Mee", "FirstCry", "Funskool", "Pampers", "Chicco"], ["Building Blocks Set", "Cotton Romper Pack", "Baby Gentle Lotion", "Board Game Classic", "Kids School Backpack"], (299, 2499), 12.0),
    "Watches & Jewellery": (["Titan", "Fastrack", "Timex", "Giva", "Voylla"], ["Chronograph Analog Watch", "Sterling Silver Pendant", "Leather Strap Watch", "Kundan Earrings", "Minimalist Bracelet"], (599, 9999), 18.0),
}

COURIERS = ["Delhivery", "Blue Dart", "DTDC", "Xpressbees", "Ecom Express", "Shadowfax"]
WAREHOUSES = ["Mumbai", "Bengaluru", "Delhi", "Hyderabad", "Chennai", "Kolkata", "Pune"]
RETURN_REASONS = [
    "Damaged product delivered",
    "Size or fit issue",
    "Received wrong item",
    "Product quality below expectations",
    "Defective or not working on arrival",
    "Changed mind after delivery",
]
REVIEW_TITLES = [
    "Great value for money",
    "Good quality product",
    "Satisfied with delivery and build",
    "Decent for the price",
    "Expected better packaging",
    "Works as advertised",
]


def _get_admin_conn() -> psycopg.Connection:
    host = os.getenv("SHOPSPHERE_DB_HOST") or os.getenv("COMPANY_A_DB_HOST", "localhost")
    port = int(os.getenv("SHOPSPHERE_DB_PORT") or os.getenv("COMPANY_A_DB_PORT", "5432"))
    dbname = os.getenv("SHOPSPHERE_DB_NAME", "shopsphere_db")
    user = os.getenv("SHOPSPHERE_DB_USER") or os.getenv("COMPANY_A_DB_USER", "postgres")
    password = os.getenv("SHOPSPHERE_DB_PASSWORD") or os.getenv("COMPANY_A_DB_PASSWORD")
    if not password:
        raise RuntimeError("Missing database password in .env.")
    return psycopg.connect(
        host=host, port=port, dbname=dbname, user=user, password=password
    )


def seed_database() -> None:
    rng = random.Random(42)
    start_ts = dt.datetime(2024, 1, 1, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))
    end_ts = dt.datetime(2026, 12, 12, 23, 59, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))
    total_seconds = int((end_ts - start_ts).total_seconds())

    with _get_admin_conn() as conn:
        with conn.transaction():
            cur = conn.cursor()
            existing_customers = cur.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
            if existing_customers > 0:
                print(
                    f"shopsphere_db already seeded ({existing_customers} customers found). Skipping duplicate seed."
                )
                return

            # 1. Categories (15)
            cat_id_by_name: dict[str, int] = {}
            for name, slug, parent_name, desc in CATEGORIES_DATA:
                parent_id = cat_id_by_name.get(parent_name) if parent_name else None
                cid = cur.execute(
                    "INSERT INTO categories (name, slug, parent_category_id, description) "
                    "VALUES (%s, %s, %s, %s) RETURNING category_id",
                    (name, slug, parent_id, desc),
                ).fetchone()[0]
                cat_id_by_name[name] = cid

            # 2. Customers (1,000)
            customer_rows = []
            customer_locs: list[tuple[str, str, str]] = []
            for i in range(1, 1001):
                fname = rng.choice(FIRST_NAMES)
                lname = rng.choice(LAST_NAMES)
                full_name = f"{fname} {lname}"
                email = f"{fname.lower()}.{lname.lower()}.{i}@shopsphere.example"
                phone = f"+91-{rng.randint(7000000000, 9999999999)}"
                city, state, pin = rng.choice(LOCATIONS)
                addr = f"Flat {rng.randint(101, 909)}, {rng.choice(STREET_PREFIXES)}, {city}"
                segment = rng.choices(["regular", "plus", "vip"], weights=[65, 25, 10])[0]
                created_at = start_ts + dt.timedelta(seconds=rng.randint(0, int(total_seconds * 0.6)))
                customer_rows.append((full_name, email, phone, city, state, addr, pin, segment, created_at))
                customer_locs.append((city, state, pin))

            cur.executemany(
                "INSERT INTO customers (full_name, email, phone, city, state, address_line, pin_code, segment, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                customer_rows,
            )
            customer_ids = [
                r[0] for r in cur.execute("SELECT customer_id FROM customers ORDER BY customer_id").fetchall()
            ]

            # 3. Products (200) & 4. Inventory (200)
            product_rows = []
            cat_names = list(cat_id_by_name.keys())
            for i in range(1, 201):
                cname = cat_names[(i - 1) % len(cat_names)]
                brands, titles, (pmin, pmax), gst = CATEGORY_TEMPLATES[cname]
                brand = rng.choice(brands)
                title = rng.choice(titles)
                variant = rng.choice(["Classic", "Pro", "Max", "Lite", "Edition", "Series"])
                name = f"{brand} {title} {variant} #{i}"
                sku = f"SS-{cname[:3].upper()}-{1000 + i}"
                unit_price = Decimal(str(round(rng.uniform(pmin, pmax), 2)))
                cost_price = (unit_price * Decimal(str(round(rng.uniform(0.55, 0.78), 2)))).quantize(Decimal("0.01"))
                is_active = rng.random() > 0.05
                product_rows.append((cat_id_by_name[cname], sku, name, brand, unit_price, cost_price, Decimal(str(gst)), is_active))

            cur.executemany(
                "INSERT INTO products (category_id, sku, name, brand, unit_price_inr, cost_price_inr, gst_percent, is_active) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                product_rows,
            )
            products_db = cur.execute(
                "SELECT product_id, unit_price_inr FROM products ORDER BY product_id"
            ).fetchall()

            inv_rows = [
                (
                    pid,
                    rng.choice(WAREHOUSES),
                    rng.randint(0, 450),
                    rng.randint(0, 20),
                    rng.choice([10, 15, 20, 30]),
                )
                for pid, _ in products_db
            ]
            cur.executemany(
                "INSERT INTO inventory (product_id, warehouse_city, stock_quantity, reserved_quantity, reorder_level) "
                "VALUES (%s, %s, %s, %s, %s)",
                inv_rows,
            )

            # 5. Orders (5,000) + 6. Order Items (10,000+)
            order_statuses = ["delivered", "shipped", "packed", "confirmed", "pending", "cancelled", "returned"]
            order_weights = [64, 10, 4, 4, 4, 8, 6]

            order_rows = []
            order_meta = []
            for i in range(1, 5001):
                cidx = rng.randrange(len(customer_ids))
                cid = customer_ids[cidx]
                city, state, pin = customer_locs[cidx]
                ostatus = rng.choices(order_statuses, weights=order_weights)[0]
                odate = start_ts + dt.timedelta(seconds=rng.randint(0, total_seconds))
                discount = Decimal(str(rng.choice([0, 0, 0, 50, 100, 250, 500])))
                shipping = Decimal(str(rng.choice([0, 0, 49, 79, 99])))
                order_rows.append(
                    (cid, f"ORD-{odate.year}-{100000 + i}", ostatus, odate, city, state, pin, discount, shipping, Decimal("0.00"))
                )
                order_meta.append((ostatus, odate, discount, shipping, cid))

            cur.executemany(
                "INSERT INTO orders (customer_id, order_number, order_status, order_date, shipping_city, shipping_state, shipping_pin_code, discount_inr, shipping_fee_inr, total_amount_inr) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                order_rows,
            )
            order_ids = [
                r[0] for r in cur.execute("SELECT order_id FROM orders ORDER BY order_id").fetchall()
            ]

            item_rows = []
            order_totals: list[tuple[Decimal, int]] = []
            for idx, oid in enumerate(order_ids):
                n_items = rng.choices([1, 2, 3, 4], weights=[20, 40, 30, 10])[0]
                chosen_products = rng.sample(products_db, k=n_items)
                subtotal = Decimal("0.00")
                for pid, price in chosen_products:
                    qty = rng.choices([1, 2, 3], weights=[70, 22, 8])[0]
                    line_total = (price * qty).quantize(Decimal("0.01"))
                    subtotal += line_total
                    item_rows.append((oid, pid, qty, price, line_total))

                _, _, discount, shipping, _ = order_meta[idx]
                grand_total = max(Decimal("0.00"), subtotal - discount + shipping)
                order_totals.append((grand_total, oid))

            cur.executemany(
                "INSERT INTO order_items (order_id, product_id, quantity, unit_price_inr, line_total_inr) "
                "VALUES (%s, %s, %s, %s, %s)",
                item_rows,
            )
            cur.executemany(
                "UPDATE orders SET total_amount_inr = %s WHERE order_id = %s",
                order_totals,
            )

            # 7. Payments (5,000) & 8. Shipments
            payment_methods = ["upi", "credit_card", "debit_card", "net_banking", "cod", "wallet"]
            payment_weights = [45, 20, 12, 8, 10, 5]
            payment_rows = []
            shipment_rows = []

            for idx, oid in enumerate(order_ids):
                ostatus, odate, _, _, _ = order_meta[idx]
                total_amt = order_totals[idx][0]
                pmethod = rng.choices(payment_methods, weights=payment_weights)[0]

                if ostatus == "cancelled":
                    pstatus = rng.choices(["failed", "refunded", "pending"], weights=[55, 35, 10])[0]
                elif ostatus == "returned":
                    pstatus = rng.choices(["refunded", "partially_refunded"], weights=[80, 20])[0]
                elif ostatus == "pending":
                    pstatus = rng.choices(["pending", "failed"], weights=[70, 30])[0]
                else:
                    pstatus = "paid" if pmethod != "cod" or ostatus == "delivered" else "pending"

                paid_at = odate + dt.timedelta(minutes=rng.randint(1, 30)) if pstatus in ("paid", "refunded", "partially_refunded") else None
                payment_rows.append(
                    (oid, pmethod, pstatus, total_amt, f"TXN-{oid:06d}-{rng.randint(1000,9999)}", paid_at)
                )

                if ostatus != "pending":
                    ship_map = {
                        "confirmed": "label_created",
                        "packed": "label_created",
                        "shipped": rng.choice(["in_transit", "out_for_delivery"]),
                        "delivered": "delivered",
                        "returned": "delivered",
                        "cancelled": rng.choice(["cancelled", "rto"]),
                    }
                    sstatus = ship_map[ostatus]
                    shipped_at = odate + dt.timedelta(hours=rng.randint(6, 48)) if sstatus not in ("label_created", "cancelled") else None
                    delivered_at = shipped_at + dt.timedelta(days=rng.randint(1, 6)) if sstatus == "delivered" and shipped_at else None
                    shipment_rows.append(
                        (oid, rng.choice(COURIERS), f"TRK-{oid:07d}", sstatus, shipped_at, delivered_at)
                    )

            cur.executemany(
                "INSERT INTO payments (order_id, payment_method, payment_status, amount_inr, transaction_ref, paid_at) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                payment_rows,
            )
            cur.executemany(
                "INSERT INTO shipments (order_id, courier_partner, tracking_number, shipment_status, shipped_at, delivered_at) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                shipment_rows,
            )

            # 9. Reviews (2,000)
            review_rows = []
            for _ in range(2000):
                pid, _ = rng.choice(products_db)
                cid = rng.choice(customer_ids)
                rating = rng.choices([5, 4, 3, 2, 1], weights=[42, 30, 14, 8, 6])[0]
                title = rng.choice(REVIEW_TITLES)
                body = f"Reviewed by verified buyer. Overall rating {rating}/5."
                created_at = start_ts + dt.timedelta(seconds=rng.randint(0, total_seconds))
                review_rows.append((pid, cid, rating, title, body, rng.random() > 0.1, created_at))

            cur.executemany(
                "INSERT INTO reviews (product_id, customer_id, rating, title, review_text, is_verified_purchase, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                review_rows,
            )

            # 10. Returns (300) linked to returned/delivered order_items
            candidate_items = cur.execute(
                "SELECT oi.order_id, oi.order_item_id, o.customer_id, oi.line_total_inr, o.order_date, o.order_status "
                "FROM order_items oi "
                "JOIN orders o ON oi.order_id = o.order_id "
                "WHERE o.order_status IN ('returned', 'delivered') "
                "ORDER BY CASE WHEN o.order_status = 'returned' THEN 0 ELSE 1 END, oi.order_item_id "
                "LIMIT 300"
            ).fetchall()

            return_rows = []
            for oid, oi_id, cid, line_amt, odate, ostatus in candidate_items:
                rstatus = "refunded" if ostatus == "returned" else rng.choice(["approved", "picked_up", "refunded", "rejected"])
                req_at = odate + dt.timedelta(days=rng.randint(3, 12))
                res_at = req_at + dt.timedelta(days=rng.randint(1, 5)) if rstatus in ("refunded", "rejected") else None
                refund_amt = line_amt if rstatus != "rejected" else Decimal("0.00")
                return_rows.append(
                    (oid, oi_id, cid, rng.choice(RETURN_REASONS), rstatus, refund_amt, req_at, res_at)
                )

            cur.executemany(
                "INSERT INTO returns (order_id, order_item_id, customer_id, reason, return_status, refund_amount_inr, requested_at, resolved_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                return_rows,
            )

            print("ShopSphere database seeded successfully!")


if __name__ == "__main__":
    try:
        seed_database()
    except Exception as exc:
        print(f"Seeding failed: {type(exc).__name__}: {exc}")
        raise SystemExit(1)
