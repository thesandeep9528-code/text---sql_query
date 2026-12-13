"""Reproducible, idempotent seed script for saas_business_db."""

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

INDUSTRIES = ["FinTech", "E-Commerce", "HealthTech", "EdTech", "Logistics", "Manufacturing", "Retail", "Media"]
LOCATIONS = [
    ("India", "Bengaluru"), ("India", "Mumbai"), ("India", "Hyderabad"),
    ("India", "Pune"), ("India", "Gurugram"), ("India", "Chennai"),
    ("USA", "Austin"), ("UK", "London"), ("Singapore", "Singapore"),
]
FIRST_NAMES = ["Aarav", "Priya", "Rohan", "Maya", "Siddharth", "Ananya", "Vikram", "Neha", "Liam", "Sofia"]
LAST_NAMES = ["Mehta", "Nair", "Kulkarni", "Verma", "Sharma", "Patel", "Reddy", "Iyer", "Brooks", "Alvarez"]
EVENT_TYPES = ["sql_query_run", "report_export", "api_call", "dashboard_view", "schema_sync"]
TICKET_SUBJECTS = [
    "SSO SAML configuration help",
    "Invoice GST breakdown question",
    "API rate limit increase request",
    "Slow query performance on large table",
    "Seat upgrade billing inquiry",
    "Export CSV encoding issue",
]


def _get_conn() -> psycopg.Connection:
    host = os.getenv("SAAS_DB_HOST") or os.getenv("COMPANY_A_DB_HOST", "localhost")
    port = int(os.getenv("SAAS_DB_PORT") or os.getenv("COMPANY_A_DB_PORT", "5432"))
    user = os.getenv("SAAS_DB_USER") or os.getenv("COMPANY_A_DB_USER", "postgres")
    pw = os.getenv("SAAS_DB_PASSWORD") or os.getenv("COMPANY_A_DB_PASSWORD")
    if not pw:
        raise RuntimeError("Missing database password in .env.")
    return psycopg.connect(
        host=host, port=port, dbname="saas_business_db", user=user, password=pw
    )


def seed_database() -> None:
    rng = random.Random(202)
    ist = dt.timezone(dt.timedelta(hours=5, minutes=30))
    start_ts = dt.datetime(2024, 1, 1, 9, 0, tzinfo=ist)
    end_ts = dt.datetime(2026, 12, 12, 22, 0, tzinfo=ist)
    total_sec = int((end_ts - start_ts).total_seconds())

    with _get_conn() as conn:
        with conn.transaction():
            cur = conn.cursor()
            if cur.execute("SELECT COUNT(*) FROM companies").fetchone()[0] > 0:
                print("saas_business_db already seeded. Skipping duplicate seed.")
                return

            # 1. Companies (120)
            prefixes = ["Apex", "Nova", "Velo", "Crest", "Pulse", "Zenith", "Orbit", "Prism", "Kinetix", "Lumen", "Verge", "Aura"]
            suffixes = ["Labs", "Systems", "Tech", "Cloud", "Analytics", "Digital", "Works", "Solutions", "AI", "Corp"]
            comp_rows = []
            for i in range(1, 121):
                cname = f"{prefixes[i % len(prefixes)]} {suffixes[(i // len(prefixes)) % len(suffixes)]} {i}"
                ind = rng.choice(INDUSTRIES)
                size = rng.choices(["startup", "smb", "mid_market", "enterprise"], weights=[35, 35, 20, 10])[0]
                country, city = rng.choice(LOCATIONS)
                comp_rows.append((cname, ind, size, country, city, start_ts + dt.timedelta(seconds=rng.randint(0, total_sec // 2))))
            cur.executemany(
                "INSERT INTO companies (company_name, industry, company_size, country, city, created_at) VALUES (%s, %s, %s, %s, %s, %s)",
                comp_rows,
            )
            comp_ids = [r[0] for r in cur.execute("SELECT company_id FROM companies ORDER BY company_id").fetchall()]

            # 2. Users (600, some never logged in -> NULL last_login_at)
            user_rows = []
            for i in range(1, 601):
                cid = comp_ids[(i - 1) % len(comp_ids)]
                fn, ln = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
                role = rng.choices(["owner", "admin", "analyst", "member", "viewer"], weights=[10, 15, 25, 35, 15])[0]
                is_act = rng.random() > 0.08
                created = start_ts + dt.timedelta(seconds=rng.randint(0, int(total_sec * 0.7)))
                last_login = created + dt.timedelta(days=rng.randint(1, 200)) if rng.random() > 0.12 else None
                user_rows.append((cid, f"{fn} {ln}", f"{fn.lower()}.{ln.lower()}.{i}@saas-tenant.example", role, is_act, last_login, created))
            cur.executemany(
                "INSERT INTO users (company_id, full_name, email, role, is_active, last_login_at, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                user_rows,
            )
            users_by_comp: dict[int, list[int]] = {}
            for uid, cid in cur.execute("SELECT user_id, company_id FROM users").fetchall():
                users_by_comp.setdefault(cid, []).append(uid)

            # 3. Subscription Plans (6) & 4. Plan Features (24)
            plans = [
                ("FREE_M", "Free", "monthly", Decimal("0.00"), 3, True),
                ("STARTER_M", "Starter Monthly", "monthly", Decimal("2999.00"), 10, True),
                ("STARTER_A", "Starter Annual", "annual", Decimal("29990.00"), 10, True),
                ("PRO_M", "Pro Monthly", "monthly", Decimal("7999.00"), 30, True),
                ("PRO_A", "Pro Annual", "annual", Decimal("79990.00"), 30, True),
                ("ENT_A", "Enterprise Annual", "annual", Decimal("249990.00"), 200, True),
            ]
            cur.executemany(
                "INSERT INTO subscription_plans (plan_code, plan_name, billing_cycle, price_inr, max_seats, is_active) VALUES (%s, %s, %s, %s, %s, %s)",
                plans,
            )
            plans_db = cur.execute("SELECT plan_id, plan_code, price_inr, max_seats FROM subscription_plans ORDER BY plan_id").fetchall()

            feat_rows = []
            for pid, pcode, _, max_s in plans_db:
                feat_rows.append((pid, "api_access", 1000 * max_s, pcode != "FREE_M"))
                feat_rows.append((pid, "sso_saml", None, pcode == "ENT_A"))
                feat_rows.append((pid, "scheduled_reports", 5 * max_s, pcode != "FREE_M"))
                feat_rows.append((pid, "audit_logs_days", 365 if "ENT" in pcode else 30, True))
            cur.executemany(
                "INSERT INTO plan_features (plan_id, feature_key, feature_limit, is_enabled) VALUES (%s, %s, %s, %s)",
                feat_rows,
            )

            # 5. Subscriptions (150 across 120 companies, including upgrades/churn)
            sub_rows = []
            for cid in comp_ids:
                n_subs = 2 if rng.random() < 0.25 else 1
                for s_i in range(n_subs):
                    pid, _, _, max_s = rng.choice(plans_db)
                    if n_subs == 2 and s_i == 0:
                        status = rng.choice(["cancelled", "expired"])
                    else:
                        status = rng.choices(["active", "trialing", "past_due", "cancelled"], weights=[68, 10, 8, 14])[0]
                    started = dt.date(2024, 1, 1) + dt.timedelta(days=rng.randint(0, 900))
                    ended = started + dt.timedelta(days=rng.randint(30, 365)) if status in ("cancelled", "expired") else None
                    seats = rng.randint(1, max_s)
                    sub_rows.append((cid, pid, status, seats, started, ended, status in ("active", "trialing")))
            cur.executemany(
                "INSERT INTO subscriptions (company_id, plan_id, status, seats_purchased, started_at, ended_at, auto_renew) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                sub_rows,
            )
            subs_db = cur.execute(
                "SELECT s.subscription_id, s.company_id, p.price_inr, s.status, s.started_at "
                "FROM subscriptions s JOIN subscription_plans p ON s.plan_id = p.plan_id ORDER BY s.subscription_id"
            ).fetchall()

            # 6. Invoices (~1,200) & 7. Payments (~1,150) & 8. Refunds (~60)
            inv_rows = []
            inv_meta = []
            inv_seq = 1
            for sid, cid, price, sstatus, started in subs_db:
                if price == 0:
                    continue
                n_inv = rng.randint(4, 12)
                for m_i in range(n_inv):
                    issued = min(dt.date(2026, 12, 10), started + dt.timedelta(days=30 * m_i))
                    due = issued + dt.timedelta(days=15)
                    tax = (price * Decimal("0.18")).quantize(Decimal("0.01"))
                    tot = price + tax
                    if sstatus == "past_due" and m_i == n_inv - 1:
                        istatus = "open"
                    elif rng.random() < 0.04:
                        istatus = "void"
                    elif rng.random() < 0.03:
                        istatus = "uncollectible"
                    else:
                        istatus = "paid"
                    paid_at = dt.datetime.combine(issued + dt.timedelta(days=rng.randint(0, 10)), dt.time(12, 0), tzinfo=ist) if istatus == "paid" else None
                    inv_rows.append((sid, cid, f"INV-{issued.year}-{inv_seq:05d}", istatus, issued, due, price, tax, tot, paid_at))
                    inv_meta.append((cid, istatus, tot, paid_at, issued))
                    inv_seq += 1

            cur.executemany(
                "INSERT INTO invoices (subscription_id, company_id, invoice_number, invoice_status, issued_date, due_date, subtotal_inr, tax_inr, total_inr, paid_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                inv_rows,
            )
            inv_ids = [r[0] for r in cur.execute("SELECT invoice_id FROM invoices ORDER BY invoice_id").fetchall()]

            pay_rows = []
            for idx, iid in enumerate(inv_ids):
                cid, istatus, tot, paid_at, issued = inv_meta[idx]
                if istatus == "void":
                    continue
                pmethod = rng.choice(["card", "upi", "bank_transfer", "neft"])
                if istatus == "paid":
                    pstatus = "refunded" if rng.random() < 0.05 else "succeeded"
                elif istatus == "uncollectible":
                    pstatus = "failed"
                else:
                    pstatus = rng.choice(["pending", "failed"])
                pay_rows.append((iid, cid, pmethod, pstatus, tot, paid_at))

            cur.executemany(
                "INSERT INTO payments (invoice_id, company_id, payment_method, payment_status, amount_inr, paid_at) VALUES (%s, %s, %s, %s, %s, %s)",
                pay_rows,
            )

            ref_cands = cur.execute(
                "SELECT payment_id, company_id, amount_inr, paid_at FROM payments WHERE payment_status = 'refunded' LIMIT 70"
            ).fetchall()
            ref_rows = []
            for pid, cid, amt, paid_at in ref_cands:
                rstatus = rng.choices(["processed", "pending", "rejected"], weights=[75, 15, 10])[0]
                req_at = (paid_at or start_ts) + dt.timedelta(days=rng.randint(1, 7))
                proc_at = req_at + dt.timedelta(days=rng.randint(1, 4)) if rstatus == "processed" else None
                ramt = amt if rstatus != "rejected" else Decimal("0.00")
                ref_rows.append((pid, cid, rng.choice(["Duplicate charge", "Downgraded plan", "Service credit"]), rstatus, ramt, req_at, proc_at))
            cur.executemany(
                "INSERT INTO refunds (payment_id, company_id, reason, refund_status, refund_amount_inr, requested_at, processed_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                ref_rows,
            )

            # 9. Usage Events (3,000, some with NULL user_id for system jobs)
            ev_rows = []
            for _ in range(3000):
                cid = rng.choice(comp_ids)
                uid = rng.choice(users_by_comp[cid]) if rng.random() > 0.05 else None
                ev_rows.append((cid, uid, rng.choice(EVENT_TYPES), rng.randint(1, 250), start_ts + dt.timedelta(seconds=rng.randint(0, total_sec))))
            cur.executemany(
                "INSERT INTO usage_events (company_id, user_id, event_type, units_consumed, occurred_at) VALUES (%s, %s, %s, %s, %s)",
                ev_rows,
            )

            # 10. Support Tickets (400, some open with NULL resolved_at)
            tkt_rows = []
            for _ in range(400):
                cid = rng.choice(comp_ids)
                uid = rng.choice(users_by_comp[cid]) if rng.random() > 0.05 else None
                prio = rng.choices(["low", "medium", "high", "urgent"], weights=[25, 45, 22, 8])[0]
                tstat = rng.choices(["open", "in_progress", "resolved", "closed"], weights=[15, 15, 35, 35])[0]
                cat = start_ts + dt.timedelta(seconds=rng.randint(0, total_sec))
                res_at = cat + dt.timedelta(hours=rng.randint(2, 96)) if tstat in ("resolved", "closed") else None
                tkt_rows.append((cid, uid, rng.choice(TICKET_SUBJECTS), prio, tstat, cat, res_at))
            cur.executemany(
                "INSERT INTO support_tickets (company_id, user_id, subject, priority, status, created_at, resolved_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                tkt_rows,
            )

            print("saas_business_db seeded successfully!")


if __name__ == "__main__":
    seed_database()
