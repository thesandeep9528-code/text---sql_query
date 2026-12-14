"""AI Text-to-SQL Copilot — Streamlit Frontend (Phase 8)."""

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

# Mirror top-level Streamlit Secrets into os.environ for backend services.
# Non-string scalars (e.g. unquoted port numbers in secrets.toml) are
# stringified, otherwise they would be silently dropped on Streamlit Cloud.
try:
    for _k, _v in st.secrets.items():
        if _k not in os.environ and isinstance(_v, (str, int, float, bool)):
            os.environ[_k] = str(_v)
except Exception:
    pass

REPORT_JSON_PATH = Path(__file__).resolve().parent / "reports" / "company_a_benchmark_report.json"

# Demo login credentials. Override via environment / Streamlit secrets:
#   APP_LOGIN_USERNAME (default: "demo")
#   APP_LOGIN_PASSWORD (default: "demo123")
DEFAULT_LOGIN_USERNAME = "demo"
DEFAULT_LOGIN_PASSWORD = "demo123"


def _expected_login_credentials() -> tuple[str, str]:
    """Return the configured (username, password) for the demo login."""
    username = (os.getenv("APP_LOGIN_USERNAME") or DEFAULT_LOGIN_USERNAME).strip()
    password = os.getenv("APP_LOGIN_PASSWORD") or DEFAULT_LOGIN_PASSWORD
    return username, password


def _credentials_valid(username: str, password: str) -> bool:
    """Constant-time check of a login attempt against the configured credentials."""
    expected_user, expected_password = _expected_login_credentials()
    user_ok = hmac.compare_digest(
        (username or "").strip().lower(), expected_user.strip().lower()
    )
    password_ok = hmac.compare_digest(password or "", expected_password)
    return user_ok and password_ok


def _is_authenticated() -> bool:
    return bool(st.session_state.get("authenticated"))


def _autofill_demo_credentials() -> None:
    """Fill the login fields with the demo credentials (runs before widgets render)."""
    username, password = _expected_login_credentials()
    st.session_state["login_username"] = username
    st.session_state["login_password"] = password


def _render_login() -> None:
    """Render the centered demo login card. Caller must st.stop() if unauthenticated."""
    st.markdown("<div style='height: 40px'></div>", unsafe_allow_html=True)
    _, center, _ = st.columns([1.4, 1.2, 1.4])
    expected_user, expected_password = _expected_login_credentials()
    with center:
        with st.container(border=True):
            st.markdown(
                "<h3 style='text-align: center;'>🔐 Login</h3>",
                unsafe_allow_html=True,
            )
            st.info(
                "**Demo Credentials**\n\n"
                f"- Username: `{expected_user}`\n"
                f"- Password: `{expected_password}`"
            )
            username = st.text_input("Username", key="login_username")
            password = st.text_input("Password", type="password", key="login_password")
            st.button(
                "✨ Auto-fill Demo Credentials",
                key="autofill_button",
                use_container_width=True,
                on_click=_autofill_demo_credentials,
            )
            if st.button("Login", type="primary", use_container_width=True, key="login_button"):
                if _credentials_valid(username, password):
                    st.session_state["authenticated"] = True
                    st.session_state["auth_username"] = username.strip()
                    st.rerun()
                else:
                    st.error("❌ Invalid username or password.")


def _logout() -> None:
    """Clear the whole session (auth, DB connection, chat) and return to login."""
    st.session_state.clear()
    st.rerun()


def _get_service() -> CopilotSessionService:
    if "copilot_service" not in st.session_state:
        st.session_state.copilot_service = CopilotSessionService()
    return st.session_state.copilot_service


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


def _render_sidebar(service: CopilotSessionService) -> None:
    with st.sidebar:
        st.caption(f"👤 Logged in as **{st.session_state.get('auth_username', '')}**")
        if st.button("Logout", use_container_width=True, key="logout_button"):
            _logout()
        st.header("Database Connection")
        st.caption("Connect with a non-superuser read-only PostgreSQL role.")

        mode = st.radio(
            "Connection Type",
            options=["Local Database", "Remote Database"],
            horizontal=True,
            key="db_conn_mode",
        )

        default_host = os.getenv("COMPANY_A_DB_HOST", "localhost")
        default_port = int(os.getenv("COMPANY_A_DB_PORT", "5432"))
        default_db = os.getenv("COMPANY_A_DB_NAME", "company_a_db")
        default_user = os.getenv("COMPANY_A_RO_DB_USER", "copilot_readonly")
        env_ro_pw = os.getenv("COMPANY_A_RO_DB_PASSWORD", "")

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
            # Optional DATABASE_URL / NEON_DATABASE_URL secret (Streamlit
            # Cloud): prefill host/port/user so manually re-typing the
            # Neon pooler host and password is not needed.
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
                    f"DATABASE_URL secret detected (host {url_params.host}, "
                    f"database {url_params.database}). Pick the seeded database "
                    "name below that matches your question's domain."
                )
            remote_default_host = (
                url_params.host if url_params else os.getenv("REMOTE_DB_HOST", "")
            )
            host = st.text_input(
                "Host / IP",
                value=remote_default_host,
                placeholder="e.g. ep-xxx.aws.neon.tech",
                key="remote_db_host",
            )
            port = st.number_input(
                "Port",
                min_value=1,
                max_value=65535,
                value=url_params.port if url_params else 5432,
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
                    "'neondb' is Neon's default EMPTY database (no tables). "
                    "Select a seeded database instead: company_a_db, "
                    "food_delivery_db, shopsphere_db or saas_business_db."
                )
            username = st.text_input(
                "Username",
                value=(
                    url_params.username
                    if url_params
                    else (default_user if env_ro_pw else "")
                ),
                placeholder="read-only PostgreSQL user",
                key="remote_db_user",
            )
            password = st.text_input(
                "Password",
                value="",
                type="password",
                key="remote_db_password",
            )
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
        connect_clicked = col2.button(
            "Connect", type="primary", use_container_width=True
        )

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
                        st.success(res.message)
                    else:
                        st.error(res.message)
                elif connect_clicked:
                    with st.spinner("Connecting and inspecting schema..."):
                        res = service.connect_database(params)
                    if res.success:
                        st.success(res.message)
                    else:
                        st.error(res.message)

        if service.is_connected:
            st.success(f"Connected: {service.current_connection_summary}")
            c_disc, c_clr = st.columns(2)
            if c_disc.button("Disconnect", use_container_width=True):
                service.disconnect_database()
                st.rerun()
            if c_clr.button("Reset Chat", use_container_width=True):
                service.clear_conversation()
                st.rerun()

            if service.current_schema is not None:
                st.divider()
                st.subheader("Schema")
                if not service.current_schema.tables:
                    st.warning(
                        f"Connected database '{service.current_database}' has no tables. "
                        "On Neon, do not use the default 'neondb' database — connect to a "
                        "seeded database: company_a_db, food_delivery_db, shopsphere_db "
                        "or saas_business_db."
                    )
                _render_schema_sidebar(service.current_schema)
        else:
            st.info("Not connected to any database.")


def _extract_tick_options(clarification_questions: list[str]) -> list[str]:
    """Extract clean selectable options from clarification questions for tick-mark UI."""
    import re

    options: list[str] = []
    for q in clarification_questions:
        # Extract parenthetical examples like "(e.g., revenue, order count)"
        eg_match = re.search(r"\((?:e\.g\.,?|such as|like)?\s*([^)]+)\)", q, flags=re.IGNORECASE)
        if eg_match:
            raw_items = re.split(r",|\bor\b", eg_match.group(1))
            for item in raw_items:
                cleaned = item.strip(" .?\"'")
                if cleaned and cleaned not in options:
                    options.append(cleaned)

        # Handle yes/no style questions ("Should cancelled or refunded orders be included...")
        if re.match(r"^(should|do you want to include|would you like to include)\b", q.strip(), flags=re.IGNORECASE):
            for yn in (f"Yes — {q.rstrip('?')}", f"No — exclude in: {q.rstrip('?')}"):
                if yn not in options:
                    options.append(yn)

        # Handle "X or Y" phrasing when no e.g. list was found
        if not eg_match and " or " in q.lower():
            or_match = re.search(r"(?:by|between|for)\s+([a-zA-Z0-9_ ]+\s+or\s+[a-zA-Z0-9_ ,]+)\??$", q, flags=re.IGNORECASE)
            if or_match:
                for item in re.split(r",|\bor\b", or_match.group(1)):
                    cleaned = item.strip(" .?\"'")
                    if cleaned and cleaned not in options:
                        options.append(cleaned)

        # Timeframe / date-range questions without explicit (e.g., ...)
        if re.search(r"\b(timeframe|date range|period|which months?|which years?)\b", q, flags=re.IGNORECASE):
            for tf in ("All time", "2026 only", "2025 only", "Last 6 months"):
                if tf not in options:
                    options.append(tf)

        # Metric / ranking questions without explicit (e.g., ...)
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
        st.caption(f"✅ Resolved intent ({resp.intent_type}): {resp.resolved_question}")

    if resp.status == "clarification_needed":
        st.warning(f"❓ {resp.ambiguity_reason or 'Clarification needed before generating SQL.'}")
        for q in resp.clarification_questions:
            st.markdown(f"- {q}")

        if is_latest and service is not None:
            tick_options = _extract_tick_options(resp.clarification_questions)
            with st.form(f"clarify_form_{turn_idx}"):
                selected: list[str] = []
                if tick_options:
                    st.markdown("**Tick your choice(s):**")
                    for opt_i, opt in enumerate(tick_options):
                        if st.checkbox(opt, key=f"clarify_chk_{turn_idx}_{opt_i}"):
                            selected.append(opt)
                custom_note = st.text_input(
                    "Or type a custom clarification:",
                    key=f"clarify_txt_{turn_idx}",
                    placeholder="e.g. By total revenue from paid orders",
                )
                apply_btn = st.form_submit_button("✅ Apply Clarification", type="primary")

            if apply_btn:
                parts = selected + ([custom_note.strip()] if custom_note.strip() else [])
                if parts:
                    combined = "; ".join(parts)
                    with st.spinner("Applying clarification and generating SQL..."):
                        service.ask(combined)
                    st.rerun()
        return

    if resp.status == "cannot_determine":
        st.error(f"❌ {resp.error_message or 'Cannot answer from the connected schema.'}")
        return

    if resp.status == "failed":
        # Error only: never show generated SQL or any result for a failed
        # (e.g. cross-database) question.
        st.error(f"❌ {resp.error_message or 'Query could not be executed on the selected database.'}")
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
        st.caption("Assumptions: " + "; ".join(resp.assumptions))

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
                st.info("Query executed successfully and returned 0 rows.")
        elif resp.error_message:
            st.error(resp.error_message)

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
    elif resp.error_message:
        st.error(resp.error_message)


def _render_copilot_tab(service: CopilotSessionService) -> None:
    if not service.is_connected:
        st.info("Connect to a PostgreSQL database in the sidebar to start asking questions.")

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

    with st.form("query_form", clear_on_submit=True):
        question = st.text_input(
            "Ask a business question (or follow up on the previous query):",
            placeholder="e.g. Show top 5 customers by revenue for paid orders",
            disabled=not service.is_connected,
        )
        submitted = st.form_submit_button(
            "Submit Query", type="primary", disabled=not service.is_connected
        )

    if submitted and question.strip():
        with st.spinner("Analyzing question, validating SQL, and executing safely..."):
            service.ask(question.strip())
        st.rerun()


def _render_history_tab(service: CopilotSessionService) -> None:
    st.subheader("Session Query History")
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
    st.subheader("Benchmark Evaluation (Phase 7)")
    if not REPORT_JSON_PATH.exists():
        st.warning(
            "No benchmark report found yet. Run `python scripts/run_benchmark.py` "
            "to generate real evaluation metrics."
        )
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


def main() -> None:
    st.set_page_config(
        page_title="AI Text-to-SQL Copilot",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.title("AI Text-to-SQL Copilot")
    st.caption("Schema-grounded, read-only PostgreSQL assistant with safety validation and verification.")

    if not _is_authenticated():
        _render_login()
        st.stop()

    service = _get_service()
    _render_sidebar(service)

    tab_copilot, tab_history, tab_eval = st.tabs(
        ["Copilot", "Query History", "Evaluation"]
    )
    with tab_copilot:
        _render_copilot_tab(service)
    with tab_history:
        _render_history_tab(service)
    with tab_eval:
        _render_evaluation_tab()


if __name__ == "__main__":
    main()
