"""Deterministic cross-database guard.

If the user's question belongs to a different database than the one
currently selected/connected, the question must be rejected with an
error only -- no SQL is generated, executed, or shown, and no result
is returned. This module provides that check before any LLM call, so
a question can never be silently remapped onto similarly named tables
of the wrong database.

Only *distinctive* concepts are used: a concept triggers a mismatch
only when the selected schema contains none of the tables that could
answer it. Questions answerable from the selected schema are untouched.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.connection_manager import DatabaseSchema

# Known databases bundled with this project: alias -> canonical database name.
KNOWN_DATABASES: dict[str, str] = {
    "company_a_db": "company_a_db",
    "company a": "company_a_db",
    "shopsphere_db": "shopsphere_db",
    "shopsphere": "shopsphere_db",
    "food_delivery_db": "food_delivery_db",
    "food delivery": "food_delivery_db",
    "saas_business_db": "saas_business_db",
    "saas business": "saas_business_db",
    "saas": "saas_business_db",
}

# Distinctive tables of the bundled databases. A question that explicitly
# names one of these tables while it is absent from the selected schema
# belongs to another database.
KNOWN_DISTINCTIVE_TABLES: frozenset[str] = frozenset(
    {
        "departments",
        "employees",
        "categories",
        "inventory",
        "shipments",
        "returns",
        "restaurants",
        "restaurant_branches",
        "menu_categories",
        "menu_items",
        "coupons",
        "delivery_partners",
        "delivery_assignments",
        "companies",
        "subscription_plans",
        "plan_features",
        "subscriptions",
        "invoices",
        "usage_events",
        "support_tickets",
    }
)


DATABASE_DISPLAY_NAMES: dict[str, str] = {
    "company_a_db": "Company A",
    "shopsphere_db": "ShopSphere",
    "food_delivery_db": "Food Delivery",
    "saas_business_db": "SaaS Business",
}


@dataclass(frozen=True)
class _ConceptGroup:
    label: str
    target_database: str
    patterns: tuple[str, ...]
    required_tables: frozenset[str]
    required_description: str


CONCEPT_GROUPS: tuple[_ConceptGroup, ...] = (
    _ConceptGroup(
        label="employees/departments (company_a_db)",
        target_database="company_a_db",
        patterns=(
            r"\bemployees?\b",
            r"\bdepartments?\b",
            r"\bsales\s+reps?\b",
            r"\bpayroll\b",
            r"\bsalar(?:y|ies)\b",
        ),
        required_tables=frozenset({"employees", "departments"}),
        required_description="employee/department data (tables: employees, departments)",
    ),
    _ConceptGroup(
        label="food delivery (food_delivery_db)",
        target_database="food_delivery_db",
        patterns=(
            r"\bdelivery\s+partners?\b",
            r"\bdelivery\s+assignments?\b",
            r"\bdelivery\s+(?:drivers?|agents?)\b",
            r"\brestaurants?\b",
            r"\bmenu\s+items?\b",
            r"\bmenu\s+categor(?:y|ies)\b",
            r"\bcoupons?\b",
            r"\bpromo\s+codes?\b",
            r"\bcuisines?\b",
            r"\bfood\s+delivery\b",
        ),
        required_tables=frozenset(
            {
                "delivery_partners",
                "delivery_assignments",
                "restaurants",
                "restaurant_branches",
                "menu_items",
                "menu_categories",
                "coupons",
            }
        ),
        required_description=(
            "food-delivery data such as delivery partners, restaurants, menu items or coupons "
            "(tables: delivery_partners, restaurants, menu_items, coupons)"
        ),
    ),
    _ConceptGroup(
        label="SaaS subscriptions/billing (saas_business_db)",
        target_database="saas_business_db",
        patterns=(
            r"\bsubscriptions?\b",
            r"\bsubscription\s+plans?\b",
            r"\bchurn(?:ed|ing)?\b",
            r"\bmrr\b",
            r"\bmonthly\s+recurring\s+revenue\b",
            r"\binvoices?\b",
            r"\busage\s+events?\b",
            r"\bsupport\s+tickets?\b",
            r"\bplan\s+features?\b",
            r"\bsaas\b",
        ),
        required_tables=frozenset(
            {
                "subscriptions",
                "subscription_plans",
                "invoices",
                "usage_events",
                "support_tickets",
                "plan_features",
                "companies",
            }
        ),
        required_description=(
            "SaaS subscription/billing data such as subscriptions, plans, invoices or usage events "
            "(tables: subscriptions, subscription_plans, invoices, usage_events)"
        ),
    ),
    _ConceptGroup(
        label="shipments/inventory (shopsphere_db)",
        target_database="shopsphere_db",
        patterns=(
            r"\bshipments?\b",
            r"\btracking\s+numbers?\b",
            r"\binventory\b",
            r"\bstock\s+levels?\b",
            r"\blow\s+stock\b",
            r"\bout\s+of\s+stock\b",
        ),
        required_tables=frozenset({"shipments", "inventory", "returns"}),
        required_description=(
            "shipment/inventory data (tables: shipments, inventory)"
        ),
    ),
)


@dataclass(frozen=True)
class SchemaGuardResult:
    """Outcome of the cross-database check for one question."""

    is_mismatch: bool
    message: str | None = None
    concept: str | None = None
    target_database: str | None = None
    toast_message: str | None = None


def _canonical_database(name: str | None) -> str | None:
    if not name:
        return None
    lowered = name.strip().lower().replace("-", "_")
    if lowered in KNOWN_DATABASES.values():
        return lowered
    spaced = lowered.replace("_db", "").replace("_", " ").strip()
    for alias, canonical in KNOWN_DATABASES.items():
        alias_key = alias.replace("_db", "").replace("_", " ").strip()
        if alias_key and alias_key in (lowered, spaced):
            return canonical
    return None


def _build_toast_message(selected_database: str, target_database: str | None) -> str | None:
    if not target_database:
        return None
    target_label = DATABASE_DISPLAY_NAMES.get(target_database, target_database)
    selected_label = DATABASE_DISPLAY_NAMES.get(selected_database, selected_database)
    return (
        f"This question appears to be related to the {target_label} database, "
        f"but {selected_label} is currently selected. Please switch databases."
    )


def mismatch_message(selected_database: str, requirement: str, detail: str | None = None) -> str:
    """Build the user-facing error for a cross-database question."""
    msg = (
        f"This question does not belong to the selected database '{selected_database}'. "
        f"It requires {requirement}, which is not available in '{selected_database}'. "
        "Please connect to the correct database and ask the question again. "
        "No SQL was generated and no query was executed on the selected database."
    )
    if detail and detail.strip() and detail.strip() not in msg:
        msg += f" ({detail.strip()})"
    return msg


def check_database_mismatch(question: str, schema: DatabaseSchema) -> SchemaGuardResult:
    """Detect whether ``question`` belongs to a different database than ``schema``.

    Returns ``is_mismatch=True`` only for distinctive concepts / explicit
    other-database or other-database-table references that the selected
    schema cannot answer. Generic questions are never flagged here; the
    LLM schema-grounding and SQL validator remain the safety net for them.
    """
    if schema is None or not schema.tables:
        return SchemaGuardResult(is_mismatch=False)

    cleaned = (question or "").strip()
    if not cleaned:
        return SchemaGuardResult(is_mismatch=False)

    selected = schema.database or ""
    selected_tables = {name.lower() for name in schema.tables.keys()}
    q_lower = cleaned.lower()

    # 1. Explicit mention of a different known database.
    selected_canonical = _canonical_database(selected)
    for alias in sorted(KNOWN_DATABASES, key=len, reverse=True):
        if not re.search(rf"\b{re.escape(alias)}\b", q_lower.replace("_db", "_db")):
            continue
        canonical = KNOWN_DATABASES[alias]
        if selected_canonical is not None and canonical == selected_canonical:
            continue
        if selected_canonical is None and canonical == selected.lower():
            continue
        # For databases with unknown/custom names (e.g. a remote host), the
        # inspected schema -- not the name -- decides; only an explicit
        # full database name (``shopsphere_db``) is treated as a mismatch.
        if selected_canonical is None and not alias.endswith("_db"):
            continue
        return SchemaGuardResult(
            is_mismatch=True,
            concept=f"database '{canonical}'",
            target_database=canonical,
            toast_message=_build_toast_message(selected, canonical),
            message=mismatch_message(
                selected,
                f"data from database '{canonical}'",
            ),
        )

    # 2. Explicit mention of a known table that is not in the selected schema.
    for token in re.findall(r"\b[a-z][a-z0-9_]*_[a-z0-9_]+\b", q_lower):
        if token in KNOWN_DISTINCTIVE_TABLES and token not in selected_tables:
            return SchemaGuardResult(
                is_mismatch=True,
                concept=f"table '{token}'",
                message=mismatch_message(
                    selected,
                    f"table '{token}'",
                ),
            )

    # 3. Distinctive business concept absent from the selected schema.
    for group in CONCEPT_GROUPS:
        if selected_tables & group.required_tables:
            continue
        if any(re.search(pattern, q_lower) for pattern in group.patterns):
            return SchemaGuardResult(
                is_mismatch=True,
                concept=group.label,
                target_database=group.target_database,
                toast_message=_build_toast_message(selected, group.target_database),
                message=mismatch_message(selected, group.required_description),
            )

    return SchemaGuardResult(is_mismatch=False)
