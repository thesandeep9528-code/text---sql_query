"""AI Text-to-SQL Copilot — Streamlit Frontend (Premium Light Theme Redesign)."""

from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from app.connection_manager import ConnectionParams, DatabaseSchema
from app.copilot_service import CopilotResponse, CopilotSessionService

load_dotenv()

REPORT_JSON_PATH = Path(__file__).resolve().parent / "reports" / "company_a_benchmark_report.json"

DEFAULT_LOGIN_USERNAME = "demo"
DEFAULT_LOGIN_PASSWORD = "demo123"


def _expected_login_credentials() -> tuple[str, str]:
    username = (os.getenv("APP_LOGIN_USERNAME") or DEFAULT_LOGIN_USERNAME).strip()
    password = os.getenv("APP_LOGIN_PASSWORD") or DEFAULT_LOGIN_PASSWORD
    return username, password


def _credentials_valid(username: str, password: str) -> bool:
    expected_user, expected_password = _expected_login_credentials()
    user_ok = hmac.compare_digest(
        (username or "").strip().lower(), expected_user.strip().lower()
    )
    password_ok = hmac.compare_digest(password or "", expected_password)
    return user_ok and password_ok


def _is_authenticated() -> bool:
    return bool(st.session_state.get("authenticated"))


def _autofill_demo_credentials() -> None:
    username, password = _expected_login_credentials()
    st.session_state["login_username"] = username
    st.session_state["login_password"] = password


def _logout() -> None:
    st.session_state.clear()
    st.rerun()


def _get_service() -> CopilotSessionService:
    if "copilot_service" not in st.session_state:
        st.session_state.copilot_service = CopilotSessionService()
    return st.session_state.copilot_service


def _show_toast(message: str, type_: str = "success") -> None:
    """Display a temporary toast notification."""
    toast_key = f"_toast_{type_}"
    if toast_key not in st.session_state:
        st.session_state[toast_key] = []
    st.session_state[toast_key].append(message)


def _render_toasts() -> None:
    """Render any pending toast notifications."""
    for toast_type in ("success", "error", "warning", "info"):
        key = f"_toast_{toast_type}"
        if key in st.session_state and st.session_state[key]:
            for msg in st.session_state[key]:
                getattr(st, f"toast")(msg, icon="✓" if toast_type == "success" else "✕" if toast_type == "error" else "⚠" if toast_type == "warning" else "ℹ")
            st.session_state[key] = []


def _render_login() -> None:
    expected_user, expected_password = _expected_login_credentials()

    st.markdown("""
        <style>
        .login-container {
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 60vh;
        }
        .login-card {
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 12px;
            padding: 40px 48px;
            width: 100%;
            max-width: 400px;
            box-shadow: 0 4px 6px -1px rgb(0 0 0 / 0.05), 0 2px 4px -2px rgb(0 0 0 / 0.03);
        }
        .login-title {
            font-size: 24px;
            font-weight: 600;
            color: #0f172a;
            margin-bottom: 8px;
            text-align: center;
        }
        .login-subtitle {
            font-size: 14px;
            color: #64748b;
            text-align: center;
            margin-bottom: 32px;
        }
        .demo-credentials {
            background: #f8fafc;
            border: 1px solid #e2e8f0;
            border-radius: 8px;
            padding: 16px;
            margin-bottom: 24px;
            font-size: 13px;
        }
        .demo-credentials strong {
            color: #334155;
        }
        .demo-credentials code {
            background: #e2e8f0;
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 12px;
        }
        </style>
    """, unsafe_allow_html=True)

    st.markdown(f"""
        <div class="login-container">
            <div class="login-card">
                <div class="login-title">Sign in to Text-to-SQL Copilot</div>
                <div class="login-subtitle">Enterprise schema-grounded SQL assistant</div>
                <div class="demo-credentials">
                    <strong>Demo Credentials</strong><br>
                    Username: <code>{expected_user}</code><br>
                    Password: <code>{expected_password}</code>
                </div>
            </div>
        </div>
    """, unsafe_allow_html=True)

    _, center, _ = st.columns([1.4, 1.2, 1.4])
    with center:
        username = st.text_input("Username", key="login_username", label_visibility="collapsed", placeholder="Username")
        password = st.text_input("Password", type="password", key="login_password", label_visibility="collapsed", placeholder="Password")
        st.button(
            "Auto-fill Demo Credentials",
            key="autofill_button",
            use_container_width=True,
            on_click=_autofill_demo_credentials,
        )
        if st.button("Sign In", type="primary", use_container_width=True, key="login_button"):
            if _credentials_valid(username, password):
                st.session_state["authenticated"] = True
                st.session_state["auth_username"] = username.strip()
                st.rerun()
            else:
                st.error("Invalid username or password.")


def _render_schema_sidebar(schema: DatabaseSchema) -> None:
    st.caption(f"Tables: {len(schema.tables)}")
    for table_name in sorted(schema.tables.keys()):
        tbl = schema.tables[table_name]
        with st.expander(f"{tbl.name} ({len(tbl.columns)} columns)", expanded=False):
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
                        f"FK: {', '.join(fk.constrained_columns)} → "
                        f"{fk.referred_table}({', '.join(fk.referred_columns)})"
                    )


def _render_database_connection_dialog(service: CopilotSessionService) -> None:
    """Render database connection as a dialog/modal."""
    default_host = os.getenv("COMPANY_A_DB_HOST", "localhost")
    default_port = int(os.getenv("COMPANY_A_DB_PORT", "5432"))
    default_db = os.getenv("COMPANY_A_DB_NAME", "company_a_db")
    default_user = os.getenv("COMPANY_A_RO_DB_USER", "copilot_readonly")
    env_ro_pw = os.getenv("COMPANY_A_RO_DB_PASSWORD", "")

    with st.dialog("Connect to Database", width="large"):
        st.markdown("""
            <div style="font-size: 13px; color: #64748b; margin-bottom: 16px;">
                Connect with a read-only PostgreSQL role.
            </div>
        """, unsafe_allow_html=True)

        mode = st.radio(
            "Connection Type",
            options=["Local Database", "Remote Database"],
            horizontal=True,
            key="db_conn_mode_dialog",
        )

        use_env_ro = False
        use_url_pw = False
        url_pw = ""
        sslmode: str | None = None
        connect_timeout = 5

        if mode == "Local Database":
            host = st.text_input("Host", value=default_host, key="db_host_dialog")
            port = st.number_input(
                "Port", min_value=1, max_value=65535, value=default_port, step=1, key="db_port_dialog"
            )
            db_choices = [
                "shopsphere_db",
                "food_delivery_db",
                "saas_business_db",
                "company_a_db",
                "Custom...",
            ]
            default_idx = db_choices.index(default_db) if default_db in db_choices else 0
            selected_db = st.selectbox("Database", options=db_choices, index=default_idx, key="db_select_dialog")
            if selected_db == "Custom...":
                database = st.text_input("Custom Database Name", value="", key="db_name_custom_dialog")
            else:
                database = selected_db
            username = st.text_input("Username", value=default_user, key="db_user_dialog")
            password = st.text_input("Password", value="", type="password", key="db_password_dialog")
            if env_ro_pw and username.strip() == default_user:
                use_env_ro = st.checkbox(
                    "Use .env read-only password",
                    value=True,
                    help="Reads COMPANY_A_RO_DB_PASSWORD on the server without exposing it in the browser.",
                    key="use_env_ro_dialog",
                )
        else:
            url_params: ConnectionParams | None = None
            database_url = os.getenv("NEON_DATABASE_URL", "") or os.getenv("DATABASE_URL", "")
            if database_url:
                try:
                    url_params = ConnectionParams.from_url(database_url)
                except Exception:
                    url_params = None
            if url_params is not None:
                url_pw = url_params.password
                st.caption(
                    f"DATABASE_URL detected (host {url_params.host}, database {url_params.database}). "
                    "Select the seeded database matching your question's domain."
                )
            remote_default_host = (
                url_params.host if url_params else os.getenv("REMOTE_DB_HOST", "")
            )
            host = st.text_input(
                "Host / IP",
                value=remote_default_host,
                placeholder="e.g. ep-xxx.aws.neon.tech",
                key="remote_db_host_dialog",
            )
            port = st.number_input(
                "Port",
                min_value=1,
                max_value=65535,
                value=url_params.port if url_params else 5432,
                step=1,
                key="remote_db_port_dialog",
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
                default_db,
            ):
                if candidate in remote_db_choices:
                    remote_default_idx = remote_db_choices.index(candidate)
                    break
            selected_remote_db = st.selectbox(
                "Database Name",
                options=remote_db_choices,
                index=remote_default_idx,
                key="remote_db_select_dialog",
            )
            if selected_remote_db == "Custom...":
                database = st.text_input(
                    "Custom Database Name",
                    value="",
                    placeholder="e.g. food_delivery_db",
                    key="remote_db_name_dialog",
                )
            else:
                database = selected_remote_db
            if database.strip().lower() == "neondb":
                st.warning(
                    "'neondb' is Neon's default empty database (no tables). "
                    "Select a seeded database: company_a_db, food_delivery_db, "
                    "shopsphere_db or saas_business_db."
                )
            username = st.text_input(
                "Username",
                value=(
                    url_params.username
                    if url_params
                    else (default_user if env_ro_pw else "")
                ),
                placeholder="read-only PostgreSQL user",
                key="remote_db_user_dialog",
            )
            password = st.text_input(
                "Password",
                value="",
                type="password",
                key="remote_db_password_dialog",
            )
            if url_pw and username.strip() == (url_params.username if url_params else ""):
                use_url_pw = st.checkbox(
                    "Use password from DATABASE_URL (secrets)",
                    value=True,
                    key="remote_use_url_pw_dialog",
                    help="Reads the password from the DATABASE_URL secret on the server without exposing it in the browser.",
                )
            if env_ro_pw and username.strip() == default_user:
                use_env_ro = st.checkbox(
                    "Use Secrets / .env read-only password",
                    value=True,
                    key="remote_use_env_ro_dialog",
                    help="Reads COMPANY_A_RO_DB_PASSWORD on the server without exposing it in the browser.",
                )
            c_ssl, c_to = st.columns(2)
            sslmode = c_ssl.selectbox(
                "SSL Mode",
                options=["require", "verify-full", "prefer", "disable"],
                index=0,
                key="remote_sslmode_dialog",
            )
            connect_timeout = int(
                c_to.number_input(
                    "Timeout (s)",
                    min_value=2,
                    max_value=60,
                    value=10,
                    step=1,
                    key="remote_timeout_dialog",
                )
            )

        st.markdown('<div style="margin-top: 16px;"></div>', unsafe_allow_html=True)
        col1, col2, col3 = st.columns([1, 1, 2])
        test_clicked = col1.button("Test Connection", use_container_width=True)
        connect_clicked = col2.button("Connect", type="primary", use_container_width=True)
        if col3.button("Cancel", use_container_width=True):
            st.session_state["show_db_dialog"] = False
            st.rerun()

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
                _show_toast(str(exc), "error")
            else:
                if test_clicked:
                    with st.spinner("Testing connection..."):
                        res = service.test_connection(params)
                    if res.success:
                        _show_toast(res.message, "success")
                    else:
                        _show_toast(res.message, "error")
                elif connect_clicked:
                    with st.spinner("Connecting and inspecting schema..."):
                        res = service.connect_database(params)
                    if res.success:
                        _show_toast(res.message, "success")
                        st.session_state["show_db_dialog"] = False
                        st.rerun()
                    else:
                        _show_toast(res.message, "error")


def _render_sidebar(service: CopilotSessionService) -> None:
    with st.sidebar:
        # Branding
        st.markdown("""
        <div style="padding: 16px 0 8px 0; border-bottom: 1px solid #e2e8f0; margin-bottom: 24px;">
            <div style="font-size: 20px; font-weight: 700; color: #0f172a; letter-spacing: -0.02em;">InsightDB</div>
            <div style="font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.1em; margin-top: 4px;">Text-to-SQL</div>
        </div>
        """, unsafe_allow_html=True)

        # Navigation
        nav_items = [
            ("New Query", "nav_query"),
            ("Chat History", "nav_history"),
            ("Evaluation", "nav_eval"),
        ]
        current_page = st.session_state.get("current_page", "query")
        for label, key in nav_items:
            is_active = (key == f"nav_{current_page}")
            if st.button(label, key=f"sidebar_{key}", use_container_width=True, type="primary" if is_active else "secondary"):
                st.session_state["current_page"] = key.replace("nav_", "")
                st.rerun()

        st.markdown('<div style="margin-top: 24px;"></div>', unsafe_allow_html=True)

        # Database selector
        st.markdown("""
        <div style="font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.1em; margin-bottom: 8px; font-weight: 600;">Database</div>
        """, unsafe_allow_html=True)

        if service.is_connected:
            db_name = service.current_database or "Unknown"
            st.markdown(f"""
            <div style="display: flex; align-items: center; gap: 8px; padding: 10px 12px; background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 8px; margin-bottom: 12px;">
                <div style="width: 8px; height: 8px; background: #059669; border-radius: 50%;"></div>
                <div style="font-size: 13px; font-weight: 500; color: #166534;">{db_name}</div>
            </div>
            """, unsafe_allow_html=True)
            if st.button("Change Database", key="sidebar_change_db", use_container_width=True):
                st.session_state["show_db_dialog"] = True
                st.rerun()
            if st.button("Disconnect", key="sidebar_disconnect", use_container_width=True):
                service.disconnect_database()
                st.rerun()
        else:
            st.markdown("""
            <div style="padding: 10px 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 12px;">
                <div style="font-size: 13px; color: #64748b;">Not connected</div>
            </div>
            """, unsafe_allow_html=True)
            if st.button("Connect Database", key="sidebar_connect_db", use_container_width=True, type="primary"):
                st.session_state["show_db_dialog"] = True
                st.rerun()

        st.markdown('<div style="margin-top: 24px;"></div>', unsafe_allow_html=True)

        # Schema viewer (collapsed by default)
        if service.is_connected and service.current_schema is not None:
            with st.expander("Schema", expanded=False):
                _render_schema_sidebar(service.current_schema)

        st.markdown('<div style="margin-top: 24px;"></div>', unsafe_allow_html=True)

        # User info and logout
        st.markdown(f"""
        <div style="padding: 12px 0; border-top: 1px solid #e2e8f0;">
            <div style="font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.1em; margin-bottom: 4px;">Account</div>
            <div style="font-size: 13px; color: #0f172a; font-weight: 500;">{st.session_state.get('auth_username', '')}</div>
        </div>
        """, unsafe_allow_html=True)
        if st.button("Sign Out", key="sidebar_logout", use_container_width=True):
            _logout()


def _extract_tick_options(clarification_questions: list[str]) -> list[str]:
    import re

    options: list[str] = []
    for q in clarification_questions:
        eg_match = re.search(r"\((?:e\.g\.,?|such as|like)?\s*([^)]+)\)", q, flags=re.IGNORECASE)
        if eg_match:
            raw_items = re.split(r",|\bor\b", eg_match.group(1))
            for item in raw_items:
                cleaned = item.strip(" .?\"'")
                if cleaned and cleaned not in options:
                    options.append(cleaned)

        if re.match(r"^(should|do you want to include|would you like to include)\b", q.strip(), flags=re.IGNORECASE):
            for yn in (f"Yes — {q.rstrip('?')}", f"No — exclude in: {q.rstrip('?')}"):
                if yn not in options:
                    options.append(yn)

        if not eg_match and " or " in q.lower():
            or_match = re.search(r"(?:by|between|for)\s+([a-zA-Z0-9_ ]+\s+or\s+[a-zA-Z0-9_ ,]+)\??$", q, flags=re.IGNORECASE)
            if or_match:
                for item in re.split(r",|\bor\b", or_match.group(1)):
                    cleaned = item.strip(" .?\"'")
                    if cleaned and cleaned not in options:
                        options.append(cleaned)

        if re.search(r"\b(timeframe|date range|period|which months?|which years?)\b", q, flags=re.IGNORECASE):
            for tf in ("All time", "2026 only", "2025 only", "Last 6 months"):
                if tf not in options:
                    options.append(tf)

        if not options and re.search(r"\b(metric|rank|define\s+['\"]?(best|top))\b", q, flags=re.IGNORECASE):
            for m in ("Total revenue", "Order count", "Average rating"):
                if m not in options:
                    options.append(m)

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
    if resp.resolved_question and resp.resolved_question != resp.user_question:
        st.markdown(f"""
            <div style="font-size: 13px; color: #059669; margin-bottom: 12px; padding: 10px 12px; background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 6px;">
                Resolved intent ({resp.intent_type}): {resp.resolved_question}
            </div>
        """, unsafe_allow_html=True)

    if resp.status == "clarification_needed":
        st.markdown(f"""
            <div style="font-size: 13px; color: #92400e; padding: 12px; background: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; margin-bottom: 12px;">
                {resp.ambiguity_reason or 'Clarification needed before generating SQL.'}
            </div>
        """, unsafe_allow_html=True)
        for q in resp.clarification_questions:
            st.markdown(f"- {q}")

        if is_latest and service is not None:
            tick_options = _extract_tick_options(resp.clarification_questions)
            with st.form(f"clarify_form_{turn_idx}"):
                selected: list[str] = []
                if tick_options:
                    st.markdown("**Select your choice(s):**")
                    for opt_i, opt in enumerate(tick_options):
                        if st.checkbox(opt, key=f"clarify_chk_{turn_idx}_{opt_i}"):
                            selected.append(opt)
                custom_note = st.text_input(
                    "Or type a custom clarification:",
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

    if resp.status == "cannot_determine":
        st.markdown(f"""
            <div style="font-size: 13px; color: #b91c1c; padding: 12px; background: #fef2f2; border: 1px solid #fecaca; border-radius: 6px;">
                {resp.error_message or 'Cannot answer from the connected schema.'}
            </div>
        """, unsafe_allow_html=True)
        return

    if resp.status == "failed":
        st.markdown(f"""
            <div style="font-size: 13px; color: #b91c1c; padding: 12px; background: #fef2f2; border: 1px solid #fecaca; border-radius: 6px;">
                {resp.error_message or 'Query could not be executed on the selected database.'}
            </div>
        """, unsafe_allow_html=True)
        return

    if resp.generated_sql:
        st.markdown("**Generated SQL**")
        st.code(resp.generated_sql, language="sql")

    meta_cols = st.columns(2)
    if resp.explanation:
        meta_cols[0].markdown(f"**Explanation:** {resp.explanation}")
    if resp.tables_used or resp.columns_used:
        meta_cols[1].markdown(
            f"**Tables:** {', '.join(resp.tables_used) or '—'}  \n"
            f"**Columns:** {', '.join(resp.columns_used) or '—'}"
        )

    if resp.assumptions:
        st.markdown(f"""
        <div style="font-size: 12px; color: #64748b; margin-top: 8px; padding: 8px 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px;">
            Assumptions: {"; ".join(resp.assumptions)}
        </div>
        """, unsafe_allow_html=True)

    report = resp.verification_report
    if report is not None:
        exec_res = report.final_execution_result
        if exec_res is not None and exec_res.success:
            m1, m2, m3 = st.columns(3)
            m1.metric("Rows Returned", exec_res.total_rows)
            m2.metric("Execution Time", f"{exec_res.execution_time_ms:.1f} ms")
            m3.metric("Corrections", report.corrections_attempted)

            if exec_res.rows:
                df = pd.DataFrame(exec_res.rows, columns=exec_res.columns)
                st.dataframe(df, hide_index=True, use_container_width=True)
            else:
                st.markdown("""
                    <div style="font-size: 13px; color: #64748b; padding: 16px; text-align: center; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px;">
                        Query executed successfully — returned 0 rows
                    </div>
                """, unsafe_allow_html=True)
        elif resp.error_message:
            st.markdown(f"""
                <div style="font-size: 13px; color: #b91c1c; padding: 12px; background: #fef2f2; border: 1px solid #fecaca; border-radius: 6px;">
                    {resp.error_message}
                </div>
            """, unsafe_allow_html=True)

        with st.expander(f"Verification Details ({report.overall_status})", expanded=False):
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
    elif resp.error_message:
        st.markdown(f"""
            <div style="font-size: 13px; color: #b91c1c; padding: 12px; background: #fef2f2; border: 1px solid #fecaca; border-radius: 6px;">
                {resp.error_message}
            </div>
        """, unsafe_allow_html=True)


def _render_query_page(service: CopilotSessionService) -> None:
    # Top bar: connection indicator
    if service.is_connected:
        db_name = service.current_database or "Unknown"
        st.markdown(f"""
        <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 24px; padding: 10px 16px; background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 8px;">
            <div style="width: 8px; height: 8px; background: #059669; border-radius: 50%;"></div>
            <div style="font-size: 13px; font-weight: 500; color: #166534;">{db_name}</div>
        </div>
        """, unsafe_allow_html=True)

    # Page header
    st.markdown("""
        <div style="margin-bottom: 24px;">
            <h1 style="font-size: 28px; font-weight: 700; color: #0f172a; letter-spacing: -0.02em; margin: 0;">Ask your database</h1>
            <p style="font-size: 15px; color: #64748b; margin: 8px 0 0 0;">Ask questions in natural language. Get accurate SQL and results instantly.</p>
        </div>
    """, unsafe_allow_html=True)

    if not service.is_connected:
        st.markdown("""
            <div style="padding: 48px 32px; text-align: center; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; margin-bottom: 24px;">
                <div style="font-size: 18px; font-weight: 600; color: #0f172a; margin-bottom: 8px;">Connect to a database to begin</div>
                <div style="font-size: 14px; color: #64748b; margin-bottom: 24px;">Use the sidebar to configure and connect to a PostgreSQL database. Once connected, you can ask business questions in natural language.</div>
            </div>
        """, unsafe_allow_html=True)

    # Sample questions (only show when connected and no chat history)
    if service.is_connected and not service.chat_log:
        st.markdown("**Try one of these questions:**")
        sample_questions = [
            "Show top 5 customers by revenue for paid orders",
            "List all products with their categories and stock levels",
            "What is the average order value by month for 2026?",
            "Find customers who haven't placed an order in 90 days",
        ]
        cols = st.columns(2)
        for i, q in enumerate(sample_questions):
            with cols[i % 2]:
                if st.button(q, key=f"sample_q_{i}", use_container_width=True):
                    with st.spinner("Analyzing question, validating SQL, and executing safely..."):
                        service.ask(q)
                    st.rerun()

    # Chat history
    total_turns = len(service.chat_log)
    for idx, entry in enumerate(service.chat_log):
        with st.chat_message("user"):
            st.write(entry["question"])
        with st.chat_message("assistant"):
            _render_response_card(
                entry["response"],
                service=service,
                is_latest=(idx == total_turns - 1),
                turn_idx=idx,
            )

    # Query input form
    with st.form("query_form", clear_on_submit=True):
        question = st.text_input(
            "Ask a business question",
            placeholder="e.g. Show top 5 customers by revenue for paid orders",
            disabled=not service.is_connected,
            label_visibility="collapsed",
        )
        submitted = st.form_submit_button(
            "Run Query", type="primary", disabled=not service.is_connected, use_container_width=True
        )

    if submitted and question.strip():
        with st.spinner("Analyzing question, validating SQL, and executing safely..."):
            service.ask(question.strip())
        st.rerun()


def _render_history_page(service: CopilotSessionService) -> None:
    st.markdown("""
        <div style="margin-bottom: 24px;">
            <h1 style="font-size: 28px; font-weight: 700; color: #0f172a; letter-spacing: -0.02em; margin: 0;">Chat History</h1>
            <p style="font-size: 15px; color: #64748b; margin: 8px 0 0 0;">Review your previous queries and results.</p>
        </div>
    """, unsafe_allow_html=True)

    if not service.history:
        st.markdown("""
            <div style="padding: 48px 32px; text-align: center; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px;">
                <div style="font-size: 16px; font-weight: 500; color: #334155; margin-bottom: 4px;">No queries yet</div>
                <div style="font-size: 13px; color: #64748b;">Run queries in the New Query tab to see history here.</div>
            </div>
        """, unsafe_allow_html=True)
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

    st.markdown('<div style="margin-top: 24px;"></div>', unsafe_allow_html=True)
    st.markdown("""
        <div style="font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.1em; margin-bottom: 12px; font-weight: 600;">Query Details</div>
    """, unsafe_allow_html=True)

    for idx, h in enumerate(service.history, start=1):
        if h.sql or h.error_message:
            with st.expander(f"{idx}. {h.question} [{h.status}]", expanded=False):
                if h.sql and h.status not in ("failed", "cannot_determine"):
                    st.code(h.sql, language="sql")
                if h.error_message:
                    st.markdown(f"""
                        <div style="font-size: 13px; color: #b91c1c; padding: 12px; background: #fef2f2; border: 1px solid #fecaca; border-radius: 6px;">
                            {h.error_message}
                        </div>
                    """, unsafe_allow_html=True)


def _render_evaluation_page() -> None:
    st.markdown("""
        <div style="margin-bottom: 24px;">
            <h1 style="font-size: 28px; font-weight: 700; color: #0f172a; letter-spacing: -0.02em; margin: 0;">Evaluation</h1>
            <p style="font-size: 15px; color: #64748b; margin: 8px 0 0 0;">Benchmark results and model performance metrics.</p>
        </div>
    """, unsafe_allow_html=True)

    if not REPORT_JSON_PATH.exists():
        st.markdown("""
            <div style="padding: 48px 32px; text-align: center; background: #fffbeb; border: 1px solid #fde68a; border-radius: 12px;">
                <div style="font-size: 16px; font-weight: 500; color: #92400e; margin-bottom: 8px;">No benchmark report found</div>
                <div style="font-size: 13px; color: #92400e;">Run <code style="background: #fde68a; padding: 2px 6px; border-radius: 4px;">python scripts/run_benchmark.py</code> to generate evaluation metrics.</div>
            </div>
        """, unsafe_allow_html=True)
        return

    data: dict[str, Any] = json.loads(REPORT_JSON_PATH.read_text(encoding="utf-8"))
    st.caption(
        f"Database: `{data.get('database_name')}` | Model: `{data.get('model')}` | "
        f"Generated: `{data.get('generated_at_utc')}`"
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Overall Accuracy", f"{data.get('overall_accuracy_pct', 0)}%", f"{data.get('passed_cases')}/{data.get('total_cases')} passed")
    c2.metric("Execution Success", f"{data.get('execution_success_rate_pct', 0)}%")
    c3.metric("Avg Latency", f"{data.get('avg_latency_ms', 0)} ms")
    cost = data.get("total_estimated_cost_usd")
    c4.metric("Est. API Cost", f"${cost:.4f}" if isinstance(cost, (int, float)) else "N/A")

    diff_metrics = data.get("difficulty_metrics", {})
    if diff_metrics:
        st.markdown("""
            <div style="font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.1em; margin: 24px 0 12px 0; font-weight: 600;">Difficulty Breakdown</div>
        """, unsafe_allow_html=True)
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
        st.markdown("""
            <div style="font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.1em; margin: 24px 0 12px 0; font-weight: 600;">Benchmark Cases</div>
        """, unsafe_allow_html=True)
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
            st.markdown("""
                <div style="font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.1em; margin: 24px 0 12px 0; font-weight: 600;">Failed Cases Detail</div>
            """, unsafe_allow_html=True)
            for f in failed:
                with st.expander(f"{f['test_id']} ({f['difficulty']}): {f['question']}"):
                    st.write(f"**Failure reason:** {f.get('failure_reason')}")
                    if f.get("generated_sql"):
                        st.code(f["generated_sql"], language="sql")
                    if f.get("expected_sql"):
                        st.caption("Expected SQL:")
                        st.code(f["expected_sql"], language="sql")


def _inject_custom_css() -> None:
    """Inject premium light theme styling."""
    st.markdown("""
        <style>
        /* ===== CSS Custom Properties ===== */
        :root {
            --color-primary: #2563eb;
            --color-primary-hover: #1d4ed8;
            --color-primary-light: #eff6ff;
            --color-success: #059669;
            --color-success-light: #f0fdf4;
            --color-error: #dc2626;
            --color-error-light: #fef2f2;
            --color-border: #e2e8f0;
            --color-border-strong: #cbd5e1;
            --color-bg: #ffffff;
            --color-bg-secondary: #f8fafc;
            --color-bg-tertiary: #f1f5f9;
            --color-text: #0f172a;
            --color-text-secondary: #475569;
            --color-text-muted: #94a3b8;
            --radius-md: 8px;
            --radius-lg: 12px;
            --shadow-sm: 0 1px 2px 0 rgb(0 0 0 / 0.05);
            --shadow-md: 0 4px 6px -1px rgb(0 0 0 / 0.1), 0 2px 4px -2px rgb(0 0 0 / 0.1);
            --transition: 150ms ease;
        }

        /* ===== Global Typography ===== */
        html, body, [class*="st-"] {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif !important;
            font-size: 14px;
            line-height: 1.5;
            color: var(--color-text);
        }

        /* ===== Page Layout ===== */
        .main .block-container {
            padding-top: 24px;
            padding-bottom: 32px;
            max-width: 1000px;
        }

        .main {
            background: var(--color-bg);
        }

        /* Hide Streamlit default chrome */
        header[data-testid="stHeader"] { display: none !important; }
        footer { display: none !important; }

        /* ===== Headings ===== */
        h1 {
            font-size: 28px !important;
            font-weight: 700 !important;
            color: var(--color-text) !important;
            letter-spacing: -0.02em !important;
            margin-bottom: 4px !important;
        }

        h2 {
            font-size: 20px !important;
            font-weight: 600 !important;
            color: var(--color-text) !important;
            letter-spacing: -0.01em !important;
        }

        h3 {
            font-size: 16px !important;
            font-weight: 600 !important;
            color: var(--color-text) !important;
        }

        /* ===== Caption / Muted Text ===== */
        .stCaption, [data-testid="stCaption"] {
            font-size: 12px !important;
            color: var(--color-text-muted) !important;
            font-weight: 400 !important;
        }

        /* ===== Sidebar ===== */
        section[data-testid="stSidebar"] {
            background: var(--color-bg-secondary) !important;
            border-right: 1px solid var(--color-border) !important;
            width: 260px !important;
        }

        section[data-testid="stSidebar"] > div {
            padding-top: 24px;
            padding-bottom: 24px;
        }

        section[data-testid="stSidebar"] .stButton > button {
            border-radius: var(--radius-md) !important;
            font-weight: 500 !important;
            font-size: 13px !important;
            height: 38px !important;
            padding: 0 16px !important;
            transition: all var(--transition) !important;
            border: 1px solid var(--color-border) !important;
            background: var(--color-bg) !important;
            color: var(--color-text-secondary) !important;
            width: 100% !important;
            justify-content: flex-start !important;
        }

        section[data-testid="stSidebar"] .stButton > button[kind="primary"] {
            background: var(--color-primary) !important;
            border-color: var(--color-primary) !important;
            color: white !important;
        }

        section[data-testid="stSidebar"] .stButton > button[kind="primary"]:hover:not(:disabled) {
            background: var(--color-primary-hover) !important;
            border-color: var(--color-primary-hover) !important;
        }

        section[data-testid="stSidebar"] .stButton > button:not([kind="primary"]):hover:not(:disabled) {
            background: var(--color-bg-tertiary) !important;
            border-color: var(--color-border-strong) !important;
            color: var(--color-text) !important;
        }

        section[data-testid="stSidebar"] .stButton > button:focus-visible {
            outline: none !important;
            box-shadow: 0 0 0 3px var(--color-primary-light) !important;
        }

        section[data-testid="stSidebar"] .stTextInput > div > div > input,
        section[data-testid="stSidebar"] .stNumberInput > div > div > input,
        section[data-testid="stSidebar"] .stSelectbox > div > div > div {
            border-radius: var(--radius-md) !important;
            border: 1px solid var(--color-border) !important;
            background: var(--color-bg) !important;
            font-size: 13px !important;
            height: 36px !important;
            transition: all var(--transition) !important;
        }

        section[data-testid="stSidebar"] .stTextInput > div > div > input:focus,
        section[data-testid="stSidebar"] .stNumberInput > div > div > input:focus,
        section[data-testid="stSidebar"] .stSelectbox > div > div > div:focus-within {
            border-color: var(--color-primary) !important;
            box-shadow: 0 0 0 3px var(--color-primary-light) !important;
        }

        section[data-testid="stSidebar"] .stCheckbox > label {
            font-size: 13px !important;
            color: var(--color-text-secondary) !important;
        }

        section[data-testid="stSidebar"] .stRadio > div {
            gap: 8px !important;
        }

        section[data-testid="stSidebar"] .stRadio > div > label {
            font-size: 13px !important;
            font-weight: 500 !important;
            color: var(--color-text-secondary) !important;
            padding: 8px 12px !important;
            border-radius: var(--radius-md) !important;
            border: 1px solid var(--color-border) !important;
            background: var(--color-bg) !important;
            transition: all var(--transition) !important;
        }

        section[data-testid="stSidebar"] .stRadio > div > label[data-selected="true"] {
            background: var(--color-primary-light) !important;
            border-color: var(--color-primary) !important;
            color: var(--color-primary) !important;
        }

        section[data-testid="stSidebar"] .stExpander {
            border: 1px solid var(--color-border) !important;
            border-radius: var(--radius-md) !important;
            background: var(--color-bg) !important;
        }

        section[data-testid="stSidebar"] .stExpander > div:first-child {
            font-size: 13px !important;
            font-weight: 500 !important;
            color: var(--color-text-secondary) !important;
        }

        section[data-testid="stSidebar"] .stDataFrame {
            border: 1px solid var(--color-border) !important;
            border-radius: var(--radius-md) !important;
        }

        section[data-testid="stSidebar"] hr,
        section[data-testid="stSidebar"] .stDivider {
            border-color: var(--color-border) !important;
            margin: 16px 0 !important;
        }

        /* ===== Buttons ===== */
        .stButton > button {
            border-radius: var(--radius-md) !important;
            font-weight: 500 !important;
            font-size: 13px !important;
            height: 42px !important;
            padding: 0 20px !important;
            transition: all var(--transition) !important;
        }

        .stButton > button[kind="primary"] {
            background: var(--color-primary) !important;
            border-color: var(--color-primary) !important;
            color: white !important;
        }

        .stButton > button[kind="primary"]:hover:not(:disabled) {
            background: var(--color-primary-hover) !important;
            border-color: var(--color-primary-hover) !important;
        }

        .stButton > button[kind="primary"]:disabled {
            background: var(--color-bg-tertiary) !important;
            border-color: var(--color-border) !important;
            color: var(--color-text-muted) !important;
        }

        .stButton > button:not([kind="primary"]) {
            background: var(--color-bg) !important;
            border: 1px solid var(--color-border) !important;
            color: var(--color-text-secondary) !important;
        }

        .stButton > button:not([kind="primary"]):hover:not(:disabled) {
            background: var(--color-bg-secondary) !important;
            border-color: var(--color-border-strong) !important;
        }

        .stButton > button:focus-visible {
            outline: none !important;
            box-shadow: 0 0 0 3px var(--color-primary-light) !important;
        }

        /* ===== Form Submit Button ===== */
        .stFormSubmitButton > button {
            width: 100% !important;
        }

        /* ===== Inputs ===== */
        .stTextInput > div > div > input,
        .stTextArea > div > div > textarea,
        .stNumberInput > div > div > input,
        .stSelectbox > div > div > div {
            border-radius: var(--radius-md) !important;
            border: 1px solid var(--color-border) !important;
            background: var(--color-bg) !important;
            font-size: 14px !important;
            height: 44px !important;
            transition: all var(--transition) !important;
        }

        .stTextInput > div > div > input:focus,
        .stTextArea > div > div > textarea:focus,
        .stNumberInput > div > div > input:focus,
        .stSelectbox > div > div > div:focus-within {
            border-color: var(--color-primary) !important;
            box-shadow: 0 0 0 3px var(--color-primary-light) !important;
        }

        .stTextInput > label,
        .stTextArea > label,
        .stNumberInput > label,
        .stSelectbox > label {
            font-size: 13px !important;
            font-weight: 500 !important;
            color: var(--color-text-secondary) !important;
            margin-bottom: 6px !important;
        }

        /* ===== Code Blocks ===== */
        .stCodeBlock {
            border-radius: var(--radius-md) !important;
            border: 1px solid var(--color-border) !important;
            background: #1e1e1e !important;
        }

        .stCodeBlock > div:first-child {
            background: #252526 !important;
            border-bottom: 1px solid #3c3c3c !important;
            border-radius: var(--radius-md) var(--radius-md) 0 0 !important;
            padding: 8px 12px !important;
        }

        .stCodeBlock code {
            font-family: "JetBrains Mono", "Fira Code", "SF Mono", Menlo, monospace !important;
            font-size: 12.5px !important;
            line-height: 1.6 !important;
        }

        /* ===== DataFrames / Tables ===== */
        .stDataFrame {
            border: 1px solid var(--color-border) !important;
            border-radius: var(--radius-md) !important;
            overflow: hidden !important;
        }

        .stDataFrame [data-testid="stTable"] {
            font-size: 12.5px !important;
        }

        .stDataFrame th {
            background: var(--color-bg-secondary) !important;
            font-weight: 600 !important;
            font-size: 11.5px !important;
            text-transform: uppercase !important;
            letter-spacing: 0.05em !important;
            color: var(--color-text-muted) !important;
            border-bottom: 1px solid var(--color-border) !important;
            padding: 10px 12px !important;
        }

        .stDataFrame td {
            padding: 10px 12px !important;
            border-bottom: 1px solid var(--color-border) !important;
            font-size: 12.5px !important;
        }

        .stDataFrame tr:last-child td {
            border-bottom: none !important;
        }

        .stDataFrame tr:hover td {
            background: var(--color-bg-secondary) !important;
        }

        /* ===== Expanders ===== */
        .stExpander {
            border: 1px solid var(--color-border) !important;
            border-radius: var(--radius-md) !important;
            background: var(--color-bg) !important;
            margin-bottom: 8px !important;
        }

        .stExpander > div:first-child {
            font-size: 13px !important;
            font-weight: 500 !important;
            color: var(--color-text-secondary) !important;
            padding: 12px 16px !important;
            border-bottom: 1px solid var(--color-border) !important;
        }

        .stExpander > div:last-child {
            padding: 16px !important;
        }

        .stExpander summary {
            cursor: pointer !important;
        }

        /* ===== Chat Messages ===== */
        [data-testid="stChatMessage"] {
            padding: 12px 16px !important;
            margin-bottom: 8px !important;
        }

        [data-testid="stChatMessage"] > div:first-child {
            border-radius: var(--radius-lg) !important;
        }

        [data-testid="stChatMessage"][data-author="user"] > div:first-child {
            background: var(--color-primary-light) !important;
            border: 1px solid #bfdbfe !important;
        }

        [data-testid="stChatMessage"][data-author="assistant"] > div:first-child {
            background: var(--color-bg) !important;
            border: 1px solid var(--color-border) !important;
        }

        /* ===== Metrics ===== */
        [data-testid="stMetric"] {
            background: var(--color-bg) !important;
            border: 1px solid var(--color-border) !important;
            border-radius: var(--radius-md) !important;
            padding: 16px !important;
        }

        [data-testid="stMetricLabel"] {
            font-size: 11.5px !important;
            font-weight: 500 !important;
            text-transform: uppercase !important;
            letter-spacing: 0.05em !important;
            color: var(--color-text-muted) !important;
        }

        [data-testid="stMetricValue"] {
            font-size: 22px !important;
            font-weight: 700 !important;
            color: var(--color-text) !important;
        }

        /* ===== Dialog ===== */
        [data-testid="stDialog"] {
            border-radius: var(--radius-lg) !important;
        }

        [data-testid="stDialog"] > div:first-child {
            background: var(--color-bg) !important;
            border-radius: var(--radius-lg) !important;
        }

        /* ===== Spinner ===== */
        .stSpinner > div {
            border-top-color: var(--color-primary) !important;
        }

        /* ===== Alerts / Messages ===== */
        .stAlert {
            border-radius: var(--radius-md) !important;
            border-width: 1px !important;
            font-size: 13px !important;
        }

        .stAlert[data-baseweb="notification"] {
            padding: 12px 16px !important;
        }

        /* ===== Divider ===== */
        hr, .stDivider {
            border-color: var(--color-border) !important;
            margin: 16px 0 !important;
        }

        /* ===== Scrollbar ===== */
        ::-webkit-scrollbar {
            width: 8px;
            height: 8px;
        }

        ::-webkit-scrollbar-track {
            background: transparent;
        }

        ::-webkit-scrollbar-thumb {
            background: var(--color-border-strong);
            border-radius: 4px;
        }

        ::-webkit-scrollbar-thumb:hover {
            background: var(--color-text-muted);
        }

        /* ===== Responsive ===== */
        @media (max-width: 768px) {
            .main .block-container {
                padding-left: 16px;
                padding-right: 16px;
            }

            h1 {
                font-size: 22px !important;
            }

            .stButton > button {
                height: 48px !important;
            }

            .stTextInput > div > div > input,
            .stTextArea > div > div > textarea {
                height: 48px !important;
            }
        }

        /* ===== Focus Visible for Accessibility ===== */
        *:focus-visible {
            outline: none !important;
        }

        button:focus-visible,
        input:focus-visible,
        textarea:focus-visible,
        select:focus-visible,
        [role="button"]:focus-visible {
            box-shadow: 0 0 0 3px var(--color-primary-light) !important;
        }

        /* ===== Toast Override ===== */
        .stToast {
            border-radius: var(--radius-md) !important;
            font-size: 13px !important;
        }

        /* ===== File Uploader (if any) ===== */
        .stFileUploader {
            border-radius: var(--radius-md) !important;
            border: 1px solid var(--color-border) !important;
        }
        </style>
    """, unsafe_allow_html=True)


def main() -> None:
    st.set_page_config(
        page_title="AI Text-to-SQL Copilot",
        page_icon="",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    _inject_custom_css()

    # Render any pending toasts at the top of each run
    _render_toasts()

    # Page title for test compatibility
    st.title("AI Text-to-SQL Copilot")

    # Handle database connection dialog
    if st.session_state.get("show_db_dialog", False):
        service = _get_service()
        _render_database_connection_dialog(service)

    if not _is_authenticated():
        _render_login()
        st.stop()

    service = _get_service()
    _render_sidebar(service)

    # Initialize current_page if not set
    if "current_page" not in st.session_state:
        st.session_state["current_page"] = "query"

    # Render selected page
    page = st.session_state.get("current_page", "query")
    if page == "query":
        _render_query_page(service)
    elif page == "history":
        _render_history_page(service)
    elif page == "eval":
        _render_evaluation_page()


if __name__ == "__main__":
    main()