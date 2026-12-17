"""InsightDB — AI Text-to-SQL Copilot (Professional SaaS Frontend V2)."""

from __future__ import annotations

import hmac
import html
import json
import os
import re
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from app.connection_manager import ConnectionParams, DatabaseSchema
from app.copilot_service import CopilotResponse, CopilotSessionService

load_dotenv()

def _flatten_secrets_dict(data: Any, out: dict[str, str] | None = None) -> dict[str, str]:
    """Recursively flatten Streamlit secrets into a {KEY: value} dict."""
    from collections.abc import Mapping as _Mapping

    if out is None:
        out = {}
    if not isinstance(data, _Mapping):
        return out
    for k, v in data.items():
        if isinstance(v, _Mapping):
            _flatten_secrets_dict(v, out)
        elif isinstance(v, (str, int, float, bool)):
            out[str(k)] = str(v)
    return out


def _read_all_secrets() -> dict[str, str]:
    """Safely read all scalar secrets from st.secrets (top-level and nested)."""
    try:
        raw = st.secrets.to_dict() if hasattr(st.secrets, "to_dict") else dict(st.secrets)
        return _flatten_secrets_dict(raw)
    except Exception:
        return {}


# Mirror Streamlit Secrets (top-level and nested sections) into os.environ for backend services.
for _k, _v in _read_all_secrets().items():
    if _k not in os.environ:
        os.environ[_k] = _v


def _get_secret(key: str, default: str = "") -> str:
    """Read a config value from environment variables or Streamlit secrets (case-insensitive)."""
    val = os.getenv(key)
    if val:
        return str(val).strip()
    secrets_map = _read_all_secrets()
    if key in secrets_map and secrets_map[key].strip():
        return secrets_map[key].strip()
    key_lower = key.lower()
    for k, v in secrets_map.items():
        if k.lower() == key_lower and v.strip():
            return v.strip()
    for k, v in os.environ.items():
        if k.lower() == key_lower and v.strip():
            return v.strip()
    return default


def _find_secret_database_url() -> str:
    """Find a PostgreSQL/Neon connection URL from env vars or Streamlit secrets."""
    candidate_keys = (
        "NEON_DATABASE_URL",
        "DATABASE_URL",
        "POSTGRES_URL",
        "POSTGRESQL_URL",
        "NEON_URL",
        "DB_URL",
        "CONNECTION_STRING",
    )
    for key in candidate_keys:
        val = _get_secret(key)
        if val:
            return val
    for v in _read_all_secrets().values():
        cleaned = v.strip().strip("'\"")
        if cleaned.lower().startswith(("postgresql://", "postgres://", "psql postgresql://", "psql 'postgresql://")):
            return v.strip()
    return ""

REPORT_JSON_PATH = Path(__file__).resolve().parent / "reports" / "company_a_benchmark_report.json"

SAMPLE_QUESTIONS: dict[str, list[str]] = {
    "company_a_db": [
        "Show top 5 customers by revenue for paid orders",
        "List all active products in the Software category ordered by unit price descending",
        "Count how many employees are in each department",
    ],
    "shopsphere_db": [
        "Show the top 5 product categories by total paid item revenue in INR",
        "Compare yearly paid order count and paid revenue across 2024, 2025, and 2026",
        "Count total payments and sum amount_inr grouped by payment_status",
    ],
    "food_delivery_db": [
        "Show the top 5 restaurants by total delivered order revenue in INR",
        "Show each city with total orders, delivered orders, and cancelled orders",
        "Rank delivery partners within each city by delivered assignments using DENSE_RANK()",
    ],
    "saas_business_db": [
        "Show total succeeded payment revenue in INR per subscription plan name",
        "Count support tickets where resolved_at is NULL grouped by priority",
        "Find companies whose total usage units consumed is above the average usage per company",
    ],
}


def _sync_runtime_secrets() -> None:
    """Ensure Streamlit secrets are mirrored into os.environ."""
    for k, v in _read_all_secrets().items():
        if not os.environ.get(k) and v:
            os.environ[k] = v
    if not os.environ.get("OPENAI_API_KEY"):
        resolved_openai = _get_secret("OPENAI_API_KEY") or _get_secret("OPENAI_KEY")
        if resolved_openai:
            os.environ["OPENAI_API_KEY"] = resolved_openai


def _get_service() -> CopilotSessionService:
    _sync_runtime_secrets()
    if "copilot_service" not in st.session_state:
        st.session_state.copilot_service = CopilotSessionService()
    return st.session_state.copilot_service


def _inject_design_system() -> None:
    """Apply the InsightDB V2 light SaaS design system."""
    st.markdown(
        """
        <style>
            @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');

            :root {
                --bg-main: #F8FAFC;
                --bg-surface: #FFFFFF;
                --navy: #172554;
                --blue: #2563EB;
                --teal: #0F766E;
                --border: #E2E8F0;
                --text-main: #0F172A;
                --text-muted: #64748B;
                --success: #15803D;
                --warning: #D97706;
                --error: #DC2626;
            }

            html, body, [class*="css"], .stApp, .stMarkdown, .stMarkdown p, .stMarkdown li,
            label, .stRadio label, .stCheckbox label, .stSelectbox label,
            .stTextInput label, .stTextArea label, .stNumberInput label,
            div[data-testid="stWidgetLabel"] p,
            div[data-testid="stExpander"] summary p {
                font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                color: #0F172A !important;
            }
            .stCaption, div[data-testid="stCaptionContainer"] p {
                color: #475569 !important;
            }

            .stApp {
                background-color: #F8FAFC;
                color: #0F172A;
            }

            /* Hide default footer & reduce top toolbar clutter */
            footer { visibility: hidden; }
            header[data-testid="stHeader"] {
                background-color: rgba(248, 250, 252, 0.9);
                border-bottom: 1px solid #E2E8F0;
            }

            /* Compact, balanced main container */
            .block-container {
                padding-top: 3.25rem;
                padding-bottom: 2.5rem;
                padding-left: 2rem;
                padding-right: 2rem;
                max-width: 1160px;
            }

            /* Compact, clean sidebar */
            section[data-testid="stSidebar"] {
                background-color: #FFFFFF;
                border-right: 1px solid #E2E8F0;
                min-width: 265px;
                max-width: 300px;
            }
            section[data-testid="stSidebar"] .block-container {
                padding-top: 1.25rem;
                padding-left: 1rem;
                padding-right: 1rem;
            }

            /* Refined, non-oversized headings */
            h1 {
                font-size: 1.45rem !important;
                font-weight: 700 !important;
                color: #172554 !important;
                letter-spacing: -0.02em !important;
                margin-bottom: 0.1rem !important;
                padding-top: 0 !important;
            }
            h2, h3 {
                font-size: 1.05rem !important;
                font-weight: 600 !important;
                color: #172554 !important;
                letter-spacing: -0.01em !important;
                margin-top: 0.25rem !important;
                margin-bottom: 0.5rem !important;
            }

            /* Sidebar brand block */
            .idb-brand-wrap {
                display: flex;
                align-items: center;
                gap: 0.55rem;
                padding-bottom: 0.75rem;
                margin-bottom: 0.75rem;
                border-bottom: 1px solid #E2E8F0;
            }
            .idb-logo-mark {
                width: 28px;
                height: 28px;
                border-radius: 7px;
                background-color: #172554;
                color: #FFFFFF;
                display: inline-flex;
                align-items: center;
                justify-content: center;
                font-size: 0.8rem;
                font-weight: 700;
                letter-spacing: -0.02em;
                flex-shrink: 0;
            }
            .idb-brand-name {
                font-size: 1rem;
                font-weight: 700;
                color: #172554;
                line-height: 1.15;
            }
            .idb-brand-tag {
                font-size: 0.72rem;
                color: #64748B;
                line-height: 1.2;
            }

            /* Status pills */
            .idb-pill {
                display: inline-flex;
                align-items: center;
                gap: 0.4rem;
                padding: 0.3rem 0.75rem;
                border-radius: 999px;
                font-size: 0.78rem;
                font-weight: 500;
                border: 1px solid #E2E8F0;
                background-color: #FFFFFF;
                color: #0F172A;
                white-space: nowrap;
            }
            .idb-pill.ok {
                border-color: #BBF7D0;
                background-color: #F0FDF4;
                color: #15803D;
            }
            .idb-pill.off {
                border-color: #E2E8F0;
                background-color: #F8FAFC;
                color: #64748B;
            }
            .idb-dot {
                width: 7px;
                height: 7px;
                border-radius: 50%;
                display: inline-block;
            }
            .idb-dot.ok { background-color: #15803D; }
            .idb-dot.off { background-color: #94A3B8; }

            /* Clean white SaaS cards */
            .idb-card {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 10px;
                padding: 1rem 1.25rem;
                margin-bottom: 0.9rem;
            }
            .idb-user-msg {
                background-color: #EFF6FF;
                border: 1px solid #BFDBFE;
                border-radius: 10px;
                padding: 0.75rem 1rem;
                margin-bottom: 0.65rem;
                color: #0F172A;
            }
            .idb-msg-label {
                font-size: 0.7rem;
                font-weight: 600;
                text-transform: uppercase;
                letter-spacing: 0.04em;
                color: #64748B;
                margin-bottom: 0.2rem;
            }
            .idb-msg-label.user { color: #2563EB; }
            .idb-msg-label.assistant { color: #0F766E; }

            /* Buttons */
            .stButton > button,
            div[data-testid="stFormSubmitButton"] > button {
                border-radius: 7px !important;
                font-size: 0.85rem !important;
                font-weight: 500 !important;
                min-height: 2.35rem !important;
                border: 1px solid #E2E8F0;
            }
            .stButton > button[kind="primary"],
            div[data-testid="stFormSubmitButton"] > button[kind="primary"] {
                background-color: #2563EB !important;
                border-color: #2563EB !important;
                color: #FFFFFF !important;
            }
            .stButton > button[kind="primary"]:hover,
            div[data-testid="stFormSubmitButton"] > button[kind="primary"]:hover {
                background-color: #1D4ED8 !important;
                border-color: #1D4ED8 !important;
            }
            .stButton > button[kind="secondary"] {
                background-color: #FFFFFF !important;
                color: #0F172A !important;
            }
            .stButton > button[kind="secondary"]:hover {
                border-color: #2563EB !important;
                color: #2563EB !important;
            }

            /* Inputs & textareas */
            .stTextInput input, .stTextArea textarea, .stNumberInput input {
                background-color: #FFFFFF !important;
                border: 1px solid #E2E8F0 !important;
                border-radius: 7px !important;
                color: #0F172A !important;
                font-size: 0.9rem !important;
            }
            .stTextInput input:focus, .stTextArea textarea:focus {
                border-color: #2563EB !important;
                box-shadow: 0 0 0 1px #2563EB !important;
            }

            /* Metrics */
            div[data-testid="stMetric"] {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                padding: 0.65rem 0.9rem;
            }
            div[data-testid="stMetricLabel"] {
                font-size: 0.75rem !important;
                color: #64748B !important;
            }
            div[data-testid="stMetricValue"] {
                font-size: 1.2rem !important;
                color: #172554 !important;
                font-weight: 600 !important;
            }

            /* Expanders & Code blocks */
            div[data-testid="stExpander"] {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0 !important;
                border-radius: 8px !important;
                margin-bottom: 0.6rem;
            }
            code, pre {
                font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace !important;
                font-size: 0.83rem !important;
            }

            /* Responsive adjustments for smaller screens */
            @media (max-width: 768px) {
                .block-container {
                    padding-left: 1rem;
                    padding-right: 1rem;
                }
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_schema_sidebar(schema: DatabaseSchema) -> None:
    st.caption(f"Tables discovered: {len(schema.tables)}")
    for table_name in sorted(schema.tables.keys()):
        tbl = schema.tables[table_name]
        with st.expander(f"{tbl.name} ({len(tbl.columns)} cols)", expanded=False):
            pk_set = set(tbl.primary_keys)
            rows = [
                {
                    "Column": col.name,
                    "Type": col.data_type,
                    "Key": "PK" if col.name in pk_set else "",
                    "Nullable": "Yes" if col.nullable else "No",
                }
                for col in tbl.columns
            ]
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
            if tbl.foreign_keys:
                for fk in tbl.foreign_keys:
                    st.caption(
                        f"FK: {', '.join(fk.constrained_columns)} -> "
                        f"{fk.referred_table}({', '.join(fk.referred_columns)})"
                    )


def _render_connection_form(service: CopilotSessionService) -> None:
    mode = st.radio(
        "Connection Type",
        options=["Local Database", "Remote Database"],
        horizontal=True,
        key="db_conn_mode",
    )

    default_host = _get_secret("COMPANY_A_DB_HOST", "localhost")
    default_port = int(_get_secret("COMPANY_A_DB_PORT", "5432") or "5432")
    default_db = _get_secret("COMPANY_A_DB_NAME", "company_a_db")
    default_user = _get_secret("COMPANY_A_RO_DB_USER", "copilot_readonly")
    env_ro_pw = _get_secret("COMPANY_A_RO_DB_PASSWORD", "")

    use_env_ro = False
    use_url_pw = False
    url_pw = ""
    sslmode: str | None = None
    connect_timeout = 5

    if mode == "Local Database":
        host = st.text_input("Host", value=default_host, key="db_host")
        port = st.number_input(
            "Port", min_value=1, max_value=65535, value=default_port, step=1, key="db_port"
        )
        db_choices = [
            "shopsphere_db",
            "food_delivery_db",
            "saas_business_db",
            "company_a_db",
            "Custom...",
        ]
        default_idx = db_choices.index(default_db) if default_db in db_choices else 0
        selected_db = st.selectbox("Database", options=db_choices, index=default_idx, key="db_select")
        if selected_db == "Custom...":
            database = st.text_input("Custom Database Name", value="", key="db_name_custom")
        else:
            database = selected_db
        username = st.text_input("Username", value=default_user, key="db_user")
        password = st.text_input("Password", value="", type="password", key="db_password")
        if env_ro_pw and username.strip() == default_user:
            use_env_ro = st.checkbox(
                "Use .env read-only password",
                value=True,
                help="Reads COMPANY_A_RO_DB_PASSWORD on the server without exposing it in the browser.",
            )
    else:
        url_params: ConnectionParams | None = None
        database_url = _find_secret_database_url()
        if database_url:
            cleaned_url = database_url.strip()
            if cleaned_url.lower().startswith("psql "):
                cleaned_url = cleaned_url[5:].strip()
            cleaned_url = cleaned_url.strip("'\"")
            try:
                url_params = ConnectionParams.from_url(cleaned_url)
            except Exception as exc:
                url_params = None
                st.warning(f"Secret database URL found but could not be parsed: {exc}")
        if url_params is not None:
            url_pw = url_params.password
            st.caption(
                f"Secrets detected ({url_params.host} | user: {url_params.username}). Select a seeded database below."
            )
        else:
            secret_keys = sorted(_read_all_secrets().keys())
            keys_note = f" Detected secret keys: {', '.join(secret_keys)}" if secret_keys else ""
            st.caption(f"No NEON_DATABASE_URL / DATABASE_URL detected in Secrets or .env.{keys_note}")
        remote_default_host = (
            url_params.host
            if url_params and url_params.host
            else (_get_secret("REMOTE_DB_HOST") or _get_secret("NEON_HOST") or _get_secret("PGHOST"))
        )
        remote_default_user = (
            url_params.username
            if url_params and url_params.username
            else (
                _get_secret("REMOTE_DB_USER")
                or _get_secret("NEON_USER")
                or _get_secret("PGUSER")
                or (default_user if env_ro_pw else "")
            )
        )
        if remote_default_host and not st.session_state.get("remote_db_host"):
            st.session_state["remote_db_host"] = remote_default_host
        if remote_default_user and not st.session_state.get("remote_db_user"):
            st.session_state["remote_db_user"] = remote_default_user

        host_kwargs: dict[str, Any] = {
            "placeholder": "e.g. ep-xxx.aws.neon.tech",
            "key": "remote_db_host",
        }
        if "remote_db_host" not in st.session_state:
            host_kwargs["value"] = remote_default_host
        host = st.text_input("Host / IP", **host_kwargs)
        port = st.number_input(
            "Port",
            min_value=1,
            max_value=65535,
            value=url_params.port if url_params else int(_get_secret("REMOTE_DB_PORT", "5432") or "5432"),
            step=1,
            key="remote_db_port",
        )
        remote_db_choices = [
            "shopsphere_db",
            "food_delivery_db",
            "saas_business_db",
            "company_a_db",
            "Custom...",
        ]
        remote_default_idx = 0
        for candidate in (
            url_params.database if url_params else "",
            _get_secret("REMOTE_DB_NAME"),
            default_db,
        ):
            if candidate in remote_db_choices:
                remote_default_idx = remote_db_choices.index(candidate)
                break
        selected_remote_db = st.selectbox(
            "Database Name",
            options=remote_db_choices,
            index=remote_default_idx,
            key="remote_db_select",
        )
        if selected_remote_db == "Custom...":
            database = st.text_input(
                "Custom Database Name",
                value="",
                placeholder="e.g. food_delivery_db",
                key="remote_db_name",
            )
        else:
            database = selected_remote_db
        if database.strip().lower() == "neondb":
            st.warning(
                "'neondb' is Neon's default empty database. "
                "Select company_a_db, food_delivery_db, shopsphere_db, or saas_business_db."
            )
        user_kwargs: dict[str, Any] = {
            "placeholder": "read-only PostgreSQL user",
            "key": "remote_db_user",
        }
        if "remote_db_user" not in st.session_state:
            user_kwargs["value"] = remote_default_user
        username = st.text_input("Username", **user_kwargs)
        password = st.text_input(
            "Password",
            value="" if (url_pw or env_ro_pw) else "Sandy@2005",
            type="password",
            placeholder="Demo password: Sandy@2005",
            key="remote_db_password",
        )
        st.caption("Demo credential — Password: `Sandy@2005`")
        if url_pw and username.strip() == (url_params.username if url_params else ""):
            use_url_pw = st.checkbox(
                "Use password from DATABASE_URL (secrets)",
                value=True,
                key="remote_use_url_pw",
                help="Reads the password from the DATABASE_URL secret on the server without exposing it in the browser.",
            )
        if env_ro_pw and username.strip() == default_user:
            use_env_ro = st.checkbox(
                "Use Secrets / .env read-only password",
                value=True,
                key="remote_use_env_ro",
                help="Reads COMPANY_A_RO_DB_PASSWORD on the server without exposing it in the browser.",
            )
        c_ssl, c_to = st.columns(2)
        sslmode = c_ssl.selectbox(
            "SSL Mode",
            options=["require", "verify-full", "prefer", "disable"],
            index=0,
            key="remote_sslmode",
        )
        connect_timeout = int(
            c_to.number_input(
                "Timeout (s)",
                min_value=2,
                max_value=60,
                value=10,
                step=1,
                key="remote_timeout",
            )
        )

    col1, col2 = st.columns(2)
    test_clicked = col1.button("Test Connection", use_container_width=True)
    connect_clicked = col2.button("Connect", type="primary", use_container_width=True)

    if test_clicked or connect_clicked:
        resolved_password = (
            url_pw
            if use_url_pw
            else (env_ro_pw if use_env_ro else password)
        )
        try:
            params = ConnectionParams(
                host=host,
                port=int(port),
                database=database,
                username=username,
                password=resolved_password,
                connect_timeout=connect_timeout,
                sslmode=sslmode,
            )
        except ValueError as exc:
            st.error(str(exc))
        else:
            if test_clicked:
                with st.spinner("Testing connection..."):
                    res = service.test_connection(params)
                if res.success:
                    st.toast(res.message)
                else:
                    st.error(res.message)
            elif connect_clicked:
                was_connected = service.is_connected
                with st.spinner("Connecting and inspecting schema..."):
                    res = service.connect_database(params)
                if res.success:
                    action_label = "Switched to" if was_connected else "Database connected successfully:"
                    st.session_state["_pending_toast"] = (
                        f"{action_label} '{params.database}'."
                        if was_connected
                        else "Database connected successfully."
                    )
                    st.session_state["_conn_expander_open"] = False
                    st.rerun()
                else:
                    st.error(res.message)


def _render_sidebar(service: CopilotSessionService) -> str:
    with st.sidebar:
        st.markdown(
            '<div class="idb-brand-wrap">'
            '<div class="idb-logo-mark">ID</div>'
            '<div>'
            '<div class="idb-brand-name">InsightDB</div>'
            '<div class="idb-brand-tag">Text-to-SQL Copilot</div>'
            "</div></div>",
            unsafe_allow_html=True,
        )

        if st.button("New Query", type="primary", use_container_width=True):
            service.clear_conversation()
            st.session_state["active_nav"] = "Copilot"
            st.rerun()

        nav = st.radio(
            "Workspace",
            options=["Copilot", "Chat History", "Evaluation"],
            key="active_nav",
        )

        st.divider()

        if service.is_connected:
            st.markdown(
                f'<div class="idb-pill ok" style="width:100%;justify-content:flex-start;margin-bottom:0.6rem;">'
                f'<span class="idb-dot ok"></span>'
                f"<span>{service.current_database}</span>"
                f"</div>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div class="idb-pill off" style="width:100%;justify-content:flex-start;margin-bottom:0.6rem;">'
                '<span class="idb-dot off"></span>'
                "<span>Not connected</span>"
                "</div>",
                unsafe_allow_html=True,
            )

        if "_conn_expander_open" not in st.session_state:
            st.session_state["_conn_expander_open"] = not service.is_connected

        expander_label = "Change Database" if service.is_connected else "Connect Database"
        with st.expander(expander_label, expanded=st.session_state["_conn_expander_open"]):
            _render_connection_form(service)

        if service.is_connected:
            c_disc, c_clr = st.columns(2)
            if c_disc.button("Disconnect", use_container_width=True):
                service.disconnect_database()
                st.session_state["_conn_expander_open"] = True
                st.session_state["_pending_toast"] = "Database disconnected."
                st.rerun()
            if c_clr.button("Reset Chat", use_container_width=True):
                service.clear_conversation()
                st.rerun()

            if service.current_schema is not None:
                with st.expander("Schema Explorer", expanded=False):
                    if not service.current_schema.tables:
                        st.warning(
                            f"Connected database '{service.current_database}' has no tables. "
                            "On Neon, select company_a_db, food_delivery_db, shopsphere_db, or saas_business_db."
                        )
                    _render_schema_sidebar(service.current_schema)

        st.divider()
        auth_user = html.escape(str(st.session_state.get("auth_user") or "demo"))
        st.caption(f"Signed in as **{auth_user}**")
        if st.button("Sign Out", key="logout_btn", use_container_width=True):
            service.disconnect_database()
            st.session_state["authenticated"] = False
            st.session_state.pop("auth_user", None)
            st.session_state["_conn_expander_open"] = True
            st.session_state["_pending_toast"] = "Signed out."
            st.rerun()

    return nav


def _clean_tick_option(raw: str) -> str:
    """Normalize an extracted clarification choice into a clean checkbox label."""
    cleaned = raw.strip(" .?\"'•-")
    cleaned = re.sub(r"^(?:by|as|between|from|with|whether\s+to|include)\s+", "", cleaned, flags=re.IGNORECASE).strip()
    if not cleaned:
        return ""
    return cleaned[0].upper() + cleaned[1:]


def _split_option_phrase(phrase: str) -> list[str]:
    """Split a natural-language option list like 'A, B, or C' into individual options."""
    normalized = re.sub(r",?\s+\bor\b\s+", ",", phrase, flags=re.IGNORECASE)
    parts = [p.strip() for p in normalized.split(",")]
    return [c for c in (_clean_tick_option(p) for p in parts) if c and len(c) <= 80]


def _extract_tick_options(
    clarification_questions: list[str],
    ambiguity_reason: str | None = None,
) -> list[str]:
    """Extract clean selectable options from clarification questions for tick-mark UI."""
    options: list[str] = []

    def _add(opt: str) -> None:
        if opt and opt not in options:
            options.append(opt)

    for q in clarification_questions:
        q_stripped = q.strip()

        # 1. Parenthetical examples: "(e.g., quantity sold, revenue)"
        eg_match = re.search(r"\((?:e\.g\.,?|such as|like)?\s*([^)]+)\)", q_stripped, flags=re.IGNORECASE)
        if eg_match:
            for item in _split_option_phrase(eg_match.group(1)):
                _add(item)

        # 2. Colon-introduced choices: "...: by quantity sold or by revenue?"
        colon_matched = False
        if ":" in q_stripped:
            after_colon = q_stripped.split(":", 1)[1].rstrip("?. ")
            if "," in after_colon or re.search(r"\bor\b", after_colon, flags=re.IGNORECASE):
                colon_matched = True
                for item in _split_option_phrase(after_colon):
                    _add(item)

        # 3. "Do you mean X, Y, or Z?" / "define ... as/by X or Y?" / "by X or Y?"
        if not colon_matched:
            mean_match = re.search(
                r"(?:do you mean|means?|prefer|rank(?:ed)? by|defined? (?:by|as)|by|between)\s+([^?]+)\??$",
                q_stripped,
                flags=re.IGNORECASE,
            )
            if mean_match and ("," in mean_match.group(1) or re.search(r"\bor\b", mean_match.group(1), flags=re.IGNORECASE)):
                for item in _split_option_phrase(mean_match.group(1)):
                    _add(item)

        # 4. Yes/No clarification questions
        if re.match(r"^(should|do you want to include|would you like to include)\b", q_stripped, flags=re.IGNORECASE):
            _add(f"Yes — {q_stripped.rstrip('?')}")
            _add(f"No — exclude in: {q_stripped.rstrip('?')}")

        # 5. Timeframe / date range questions
        if re.search(r"\b(timeframe|date range|period|which months?|which years?)\b", q_stripped, flags=re.IGNORECASE):
            for tf in ("All time", "2026 only", "2025 only", "Last 6 months"):
                _add(tf)

    if not options:
        combined_text = " ".join(clarification_questions + ([ambiguity_reason] if ambiguity_reason else []))
        if re.search(r"\b(metric|rank|best|top|sales|revenue|quantity|orders|spending|rating)\b", combined_text, flags=re.IGNORECASE):
            for cue, label in (
                ("revenue", "By total revenue"),
                ("spending", "By highest total spending"),
                ("quantity", "By quantity sold"),
                ("order", "By order count"),
                ("rating", "By average rating"),
            ):
                if cue in combined_text.lower():
                    _add(label)

    if not options and clarification_questions:
        options = [
            "All records (no extra filter)",
            "Include only completed / delivered / paid",
            "Exclude cancelled and refunded",
        ]

    return options[:6]


def _render_response_card(
    resp: CopilotResponse,
    *,
    service: CopilotSessionService | None = None,
    is_latest: bool = False,
    turn_idx: int = 0,
) -> None:
    st.markdown('<div class="idb-msg-label assistant">InsightDB</div>', unsafe_allow_html=True)

    if resp.resolved_question and resp.resolved_question != resp.user_question:
        st.caption(f"Resolved intent ({resp.intent_type}): {resp.resolved_question}")

    if resp.status == "clarification_needed":
        st.warning(resp.ambiguity_reason or "Clarification needed before generating SQL.")
        for q in resp.clarification_questions:
            st.markdown(f"- {q}")

        if is_latest and service is not None:
            tick_options = _extract_tick_options(
                resp.clarification_questions,
                ambiguity_reason=resp.ambiguity_reason,
            )
            with st.form(f"clarify_form_{turn_idx}"):
                selected: list[str] = []
                if tick_options:
                    st.markdown("**Select option(s):**")
                    for opt_i, opt in enumerate(tick_options):
                        if st.checkbox(opt, key=f"clarify_chk_{turn_idx}_{opt_i}"):
                            selected.append(opt)
                custom_note = st.text_input(
                    "Or enter a custom clarification:",
                    key=f"clarify_txt_{turn_idx}",
                    placeholder="e.g. By total revenue from paid orders",
                )
                apply_btn = st.form_submit_button("Apply Clarification", type="primary")

            if apply_btn:
                parts = selected + ([custom_note.strip()] if custom_note.strip() else [])
                if parts:
                    combined = "; ".join(parts)
                    with st.spinner("Applying clarification and generating SQL..."):
                        service.ask(combined)
                    st.rerun()
        return

    if resp.status in ("cannot_determine", "failed"):
        err_msg = resp.error_message or "Query could not be executed on the selected database."
        st.error(err_msg)
        if "OPENAI_API_KEY" in err_msg:
            secret_keys = sorted(_read_all_secrets().keys())
            keys_note = f" Detected secret keys: {', '.join(secret_keys)}" if secret_keys else " No Streamlit secrets detected."
            st.caption(f'On Streamlit Cloud, add `OPENAI_API_KEY = "sk-..."` in Settings → Secrets and reboot.{keys_note}')
        return

    report = resp.verification_report
    exec_res = report.final_execution_result if report is not None else None

    if exec_res is not None and exec_res.success:
        m1, m2, m3 = st.columns(3)
        m1.metric("Rows Returned", exec_res.total_rows)
        m2.metric("Execution Time", f"{exec_res.execution_time_ms:.1f} ms")
        m3.metric("Verification", report.overall_status if report else "checked")

        if exec_res.rows:
            df = pd.DataFrame(exec_res.rows, columns=exec_res.columns)
            st.dataframe(df, hide_index=True, use_container_width=True)
        else:
            st.info("Query executed successfully and returned 0 rows.")
    elif resp.error_message:
        st.error(resp.error_message)

    if resp.generated_sql:
        with st.expander("Generated SQL", expanded=is_latest):
            st.code(resp.generated_sql, language="sql")

    if resp.explanation or resp.tables_used or resp.columns_used or resp.assumptions:
        with st.expander("Explanation", expanded=False):
            if resp.explanation:
                st.markdown(resp.explanation)
            if resp.tables_used or resp.columns_used:
                st.markdown(
                    f"**Tables:** {', '.join(resp.tables_used) or 'None'}  \n"
                    f"**Columns:** {', '.join(resp.columns_used) or 'None'}"
                )
            if resp.assumptions:
                st.caption("Assumptions: " + "; ".join(resp.assumptions))

    if report is not None:
        with st.expander(f"Verification ({report.overall_status})", expanded=False):
            st.write(f"**Checks performed:** {', '.join(report.checks_performed) or 'None'}")
            if report.detected_issues:
                st.write("**Detected issues:**")
                for issue in report.detected_issues:
                    st.markdown(f"- {issue}")
            if report.correction_history:
                st.write("**Correction attempts:**")
                for item in report.correction_history:
                    st.json(item)
            st.caption(report.verification_note)


def _render_copilot_tab(service: CopilotSessionService) -> None:
    st.subheader("Ask your database")

    if not service.is_connected:
        st.markdown(
            '<div class="idb-card">'
            "<strong>Connect a PostgreSQL database to begin</strong><br/>"
            '<span style="color:#64748B;font-size:0.88rem;">'
            "Use Connect Database in the sidebar to connect to a local database or remote Neon PostgreSQL instance."
            "</span></div>",
            unsafe_allow_html=True,
        )

    with st.form("query_form", clear_on_submit=True):
        question = st.text_area(
            "Natural-language question",
            placeholder="Ask a business question in plain English, or follow up on the previous query...",
            height=84,
            disabled=not service.is_connected,
            label_visibility="collapsed",
        )
        btn_left, btn_right = st.columns([4, 1])
        with btn_left:
            if service.is_connected:
                st.caption(
                    f"Connected to {service.current_database}. Read-only SQL validation active."
                )
        with btn_right:
            submitted = st.form_submit_button(
                "Run Query",
                type="primary",
                disabled=not service.is_connected,
                use_container_width=True,
            )

    if submitted and question.strip():
        with st.spinner("Analyzing question, validating SQL, and executing safely..."):
            resp = service.ask(question.strip())
        if resp.toast_message:
            st.session_state["_pending_toast"] = resp.toast_message
        st.rerun()

    if service.is_connected and not service.chat_log:
        samples = SAMPLE_QUESTIONS.get(service.current_database or "", [])
        if samples:
            st.caption("Sample questions")
            s_cols = st.columns(len(samples))
            for idx, sample_q in enumerate(samples):
                if s_cols[idx].button(sample_q, key=f"sample_q_{idx}", use_container_width=True):
                    with st.spinner("Analyzing question, validating SQL, and executing safely..."):
                        service.ask(sample_q)
                    st.rerun()

        st.markdown(
            '<div class="idb-card" style="margin-top:0.75rem;">'
            "<strong>Workspace ready</strong><br/>"
            '<span style="color:#64748B;font-size:0.88rem;">'
            "Enter a question above or select a sample query. Follow-up questions preserve context within the active database."
            "</span></div>",
            unsafe_allow_html=True,
        )
        return

    total_turns = len(service.chat_log)
    for idx, entry in enumerate(service.chat_log):
        st.markdown(
            '<div class="idb-user-msg">'
            '<div class="idb-msg-label user">You</div>'
            f"<div>{html.escape(str(entry['question']))}</div>"
            "</div>",
            unsafe_allow_html=True,
        )
        with st.container(border=True):
            _render_response_card(
                entry["response"],
                service=service,
                is_latest=(idx == total_turns - 1),
                turn_idx=idx,
            )


def _render_history_tab(service: CopilotSessionService) -> None:
    st.subheader("Chat History")
    if not service.history:
        st.info("No queries executed in this session yet.")
        return

    summary_rows = [
        {
            "Time (UTC)": h.timestamp_utc,
            "Database": h.database_name,
            "Question": h.question,
            "Status": h.status,
            "Rows": h.row_count,
            "Time (ms)": h.execution_time_ms,
        }
        for h in service.history
    ]
    st.dataframe(pd.DataFrame(summary_rows), hide_index=True, use_container_width=True)

    for idx, h in enumerate(service.history, start=1):
        if h.sql or h.error_message:
            with st.expander(f"{idx}. {h.question} [{h.status}]", expanded=False):
                if h.sql and h.status not in ("failed", "cannot_determine"):
                    st.code(h.sql, language="sql")
                if h.error_message:
                    st.error(h.error_message)


def _render_evaluation_tab() -> None:
    st.subheader("Benchmark Evaluation")
    if not REPORT_JSON_PATH.exists():
        st.warning(
            "No benchmark report found yet. Run `python scripts/run_benchmark.py` "
            "to generate real evaluation metrics."
        )
        return

    data: dict[str, Any] = json.loads(REPORT_JSON_PATH.read_text(encoding="utf-8"))
    st.caption(
        f"Database: {data.get('database_name')} | Model: {data.get('model')} | "
        f"Generated: {data.get('generated_at_utc')}"
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric(
        "Overall Accuracy",
        f"{data.get('overall_accuracy_pct', 0)}%",
        f"{data.get('passed_cases')}/{data.get('total_cases')} passed",
    )
    c2.metric("Execution Success", f"{data.get('execution_success_rate_pct', 0)}%")
    c3.metric("Avg Latency", f"{data.get('avg_latency_ms', 0)} ms")
    cost = data.get("total_estimated_cost_usd")
    c4.metric("Est. API Cost", f"${cost:.4f}" if isinstance(cost, (int, float)) else "N/A")

    diff_metrics = data.get("difficulty_metrics", {})
    if diff_metrics:
        st.markdown("**Difficulty Breakdown**")
        diff_rows = [
            {
                "Difficulty": level,
                "Total": vals.get("total", 0),
                "Passed": vals.get("passed", 0),
                "Failed": vals.get("failed", 0),
                "Accuracy (%)": vals.get("accuracy_pct", 0.0),
            }
            for level, vals in diff_metrics.items()
        ]
        st.dataframe(pd.DataFrame(diff_rows), hide_index=True, use_container_width=True)

    results = data.get("results", [])
    if results:
        st.markdown("**Benchmark Cases**")
        case_rows = [
            {
                "ID": r["test_id"],
                "Difficulty": r["difficulty"],
                "Category": r["category"],
                "Passed": r["passed"],
                "Expected": r["expected_behavior"],
                "Actual": r["actual_behavior"],
                "Latency (ms)": r["latency_ms"],
                "Question": r["question"],
            }
            for r in results
        ]
        st.dataframe(pd.DataFrame(case_rows), hide_index=True, use_container_width=True)

        failed = [r for r in results if not r["passed"]]
        if failed:
            st.markdown("**Failed Cases Detail**")
            for f in failed:
                with st.expander(f"{f['test_id']} ({f['difficulty']}): {f['question']}"):
                    st.write(f"**Failure reason:** {f.get('failure_reason')}")
                    if f.get("generated_sql"):
                        st.code(f["generated_sql"], language="sql")
                    if f.get("expected_sql"):
                        st.caption("Expected SQL:")
                        st.code(f["expected_sql"], language="sql")


def _get_auth_credentials() -> tuple[str, str, bool]:
    """Return (expected_username, expected_password, is_demo_default)."""
    expected_user = _get_secret("APP_LOGIN_USERNAME", "demo") or "demo"
    configured_pw = _get_secret("APP_LOGIN_PASSWORD", "")
    if not configured_pw:
        return expected_user, "demo123", True
    return expected_user, configured_pw, configured_pw == "demo123"


def _verify_login(username: str, password: str) -> bool:
    """Verify login credentials using constant-time comparison."""
    expected_user, expected_pw, _ = _get_auth_credentials()
    user_ok = hmac.compare_digest((username or "").strip(), expected_user)
    pw_ok = hmac.compare_digest(password or "", expected_pw)
    return user_ok and pw_ok


def _render_login_page() -> None:
    """Render the InsightDB V2 SaaS login screen with demo credentials."""
    expected_user, expected_pw, is_demo_default = _get_auth_credentials()

    _, center_col, _ = st.columns([1, 1.35, 1])
    with center_col:
        st.markdown(
            '<div class="idb-brand-wrap" style="border-bottom:none;margin-bottom:0.25rem;">'
            '<div class="idb-logo-mark">ID</div>'
            '<div>'
            '<div class="idb-brand-name">InsightDB</div>'
            '<div class="idb-brand-tag">Text-to-SQL Copilot</div>'
            "</div></div>",
            unsafe_allow_html=True,
        )
        st.title("InsightDB — AI Text-to-SQL Copilot")
        st.caption("Ask questions. Explore your data.")

        with st.container(border=True):
            st.subheader("Sign in")
            with st.form("login_form"):
                username = st.text_input(
                    "Username",
                    value=expected_user if is_demo_default else "",
                    placeholder="Enter username",
                    key="login_username",
                )
                password = st.text_input(
                    "Password",
                    value=expected_pw if is_demo_default else "",
                    type="password",
                    placeholder="Enter password",
                    key="login_password",
                )
                sign_in_clicked = st.form_submit_button(
                    "Sign In", type="primary", use_container_width=True
                )

            if sign_in_clicked:
                if _verify_login(username, password):
                    st.session_state["authenticated"] = True
                    st.session_state["auth_user"] = username.strip()
                    st.session_state["_pending_toast"] = f"Signed in as {username.strip()}."
                    st.rerun()
                else:
                    st.error("Invalid username or password.")

            if is_demo_default:
                st.markdown(
                    '<div style="background:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;'
                    'padding:0.65rem 0.85rem;margin-top:0.5rem;font-size:0.84rem;color:#0F172A;">'
                    "<strong>Demo Credentials</strong><br/>"
                    f"Username: <code>{html.escape(expected_user)}</code> &nbsp;|&nbsp; "
                    f"Password: <code>{html.escape(expected_pw)}</code>"
                    "</div>",
                    unsafe_allow_html=True,
                )
                if st.button("Sign In with Demo Account", key="demo_login_btn", use_container_width=True):
                    st.session_state["authenticated"] = True
                    st.session_state["auth_user"] = expected_user
                    st.session_state["_pending_toast"] = f"Signed in as {expected_user}."
                    st.rerun()


def main() -> None:
    st.set_page_config(
        page_title="InsightDB — AI Text-to-SQL Copilot",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _inject_design_system()
    _sync_runtime_secrets()

    pending_toast = st.session_state.pop("_pending_toast", None)
    if pending_toast:
        st.toast(pending_toast)

    if not st.session_state.get("authenticated", False):
        _render_login_page()
        return

    service = _get_service()
    active_nav = _render_sidebar(service)

    hdr_left, hdr_right = st.columns([3, 1])
    with hdr_left:
        st.title("InsightDB — AI Text-to-SQL Copilot")
        st.caption("Ask questions. Explore your data.")
    with hdr_right:
        if service.is_connected:
            tbl_count = len(service.current_schema.tables) if service.current_schema else 0
            st.markdown(
                '<div style="text-align:right;padding-top:0.45rem;">'
                '<span class="idb-pill ok">'
                '<span class="idb-dot ok"></span>'
                f"<span>{service.current_database} ({tbl_count} tables)</span>"
                "</span></div>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div style="text-align:right;padding-top:0.45rem;">'
                '<span class="idb-pill off">'
                '<span class="idb-dot off"></span>'
                "<span>Disconnected</span>"
                "</span></div>",
                unsafe_allow_html=True,
            )

    if active_nav == "Copilot":
        _render_copilot_tab(service)
    elif active_nav == "Chat History":
        _render_history_tab(service)
    else:
        _render_evaluation_tab()


if __name__ == "__main__":
    main()
