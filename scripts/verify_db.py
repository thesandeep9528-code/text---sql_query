"""CLI script to verify Phase 1 PostgreSQL connectivity without exposing secrets."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import load_database_config
from app.db import check_connection, dispose_all_engines


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify PostgreSQL connectivity for a configured company database."
    )
    parser.add_argument(
        "--company",
        default=None,
        help="Company ID prefix (defaults to DEFAULT_COMPANY_ID in .env).",
    )
    args = parser.parse_args()

    try:
        cfg = load_database_config(args.company)
        print(f"Testing connection ({cfg.safe_summary()})...")
        ok = check_connection(cfg.company_id)
        if ok:
            print("Connection OK (SELECT 1 succeeded).")
            return 0
        print("Connection check returned an unexpected result.")
        return 1
    except Exception as exc:
        print(f"Connection failed: {type(exc).__name__}: {exc}")
        return 1
    finally:
        dispose_all_engines()


if __name__ == "__main__":
    raise SystemExit(main())
