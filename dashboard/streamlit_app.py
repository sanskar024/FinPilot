"""
FinPilot dashboard — Streamlit app. Talks ONLY to the Node API, never
directly to Postgres or the Python agent service (see README architecture).

Run with: streamlit run streamlit_app.py
Requires NODE_API_URL env var (defaults to http://localhost:4000).
Optional: DEMO_EMAIL, DEMO_PASSWORD, DEMO_ORG_ID enable the one-click demo
button and set the organization new sign-ups join.

Authentication: the dashboard does NOT let the user pick an organization
ID — that would defeat the entire point of the backend's authorization
model. Instead, the user logs in, Node returns a JWT containing their
organization_id, and every subsequent request carries that JWT. The
organization shown is always whichever one the JWT says, never a value
typed into a text box.
"""

import os
from html import escape
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

NODE_API_URL = os.getenv("NODE_API_URL", "http://localhost:4000")
DEMO_EMAIL = os.getenv("DEMO_EMAIL", "")
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "")
DEMO_ORG_ID = int(os.getenv("DEMO_ORG_ID", "1"))

st.set_page_config(page_title="FinPilot", layout="wide")

st.html(Path(__file__).with_name("workspace.css"))


def page_heading(title: str, description: str) -> None:
    st.html(
        f'<header class="fp-heading"><h1>{escape(title)}</h1>'
        f'<p>{escape(description)}</p></header>'
    )


# ---------------------------------------------------------------------------
# Session / API helpers
# ---------------------------------------------------------------------------
def auth_headers():
    token = st.session_state.get("token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def _clear_session():
    for key in ("token", "user", "chat_history", "workspace_page", "scenario_result"):
        st.session_state.pop(key, None)


def _force_logout(message):
    _clear_session()
    st.session_state["logout_message"] = message


@st.cache_data(ttl=30, show_spinner=False)
def _cached_get(path, token):
    """Cache successful dashboard GETs briefly to avoid duplicate API work on reruns."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    resp = requests.get(
        f"{NODE_API_URL}{path}",
        headers=headers,
        timeout=60,
    )
    # Exceptions are not cached, so a 429/5xx can recover on the next rerun.
    resp.raise_for_status()
    return resp.json()


def get(path, params=None):
    try:
        token = st.session_state.get("token")
        # Keep optional query params uncached until a caller needs them.
        if params:
            resp = requests.get(
                f"{NODE_API_URL}{path}",
                params=params,
                headers=auth_headers(),
                timeout=60,
            )
            if resp.status_code == 401:
                _force_logout("Your session has expired — please log in again.")
                st.rerun()
            resp.raise_for_status()
            return resp.json(), None

        return _cached_get(path, token), None
    except requests.exceptions.HTTPError as e:
        if e.response is not None and e.response.status_code == 401:
            _force_logout("Your session has expired — please log in again.")
            st.rerun()
        if e.response is not None and e.response.status_code == 429:
            retry_after = e.response.headers.get("Retry-After")
            suffix = f" Retry after {retry_after} seconds." if retry_after and retry_after.isdigit() else " Please wait briefly before retrying."
            return None, f"API rate limit reached (HTTP 429).{suffix}"
        return None, str(e)
    except requests.exceptions.RequestException as e:
        return None, str(e)


def post(path, json=None):
    try:
        resp = requests.post(f"{NODE_API_URL}{path}", json=json, headers=auth_headers(), timeout=90)
        if resp.status_code == 401:
            _force_logout("Your session has expired — please log in again.")
            st.rerun()
        resp.raise_for_status()
        return resp.json(), None
    except requests.exceptions.RequestException as e:
        return None, str(e)


# ---------------------------------------------------------------------------
# Login gate — nothing below this renders until a valid JWT is in session
# ---------------------------------------------------------------------------
def _login(email: str, password: str) -> None:
    try:
        resp = requests.post(
            f"{NODE_API_URL}/api/auth/login",
            json={"email": email, "password": password},
            timeout=60,
        )
        if resp.status_code == 200:
            data = resp.json()
            st.session_state["token"] = data["token"]
            st.session_state["user"] = data["user"]
            st.rerun()
        else:
            st.error("Invalid email or password.")
    except requests.exceptions.RequestException as e:
        st.error(f"Could not reach the login service (it may be waking up, retry in 30s): {e}")


def _signup(email: str, password: str) -> None:
    try:
        resp = requests.post(
            f"{NODE_API_URL}/api/auth/register",
            json={"email": email, "password": password, "organization_id": DEMO_ORG_ID},
            timeout=60,
        )
        if resp.status_code == 201:
            data = resp.json()
            st.session_state["token"] = data["token"]
            st.session_state["user"] = data["user"]
            st.rerun()
        else:
            body = resp.json()
            errs = body.get("errors") or [body.get("error", "Sign up failed")]
            st.error(" · ".join(errs))
    except requests.exceptions.RequestException as e:
        st.error(f"Could not reach the service: {e}")


if "token" not in st.session_state:
    with st.container(key="fp_login"):
        intro, access = st.columns([1.15, 1], gap="medium", vertical_alignment="center")
        with intro:
            st.html("""
                <div class="fp-login-intro">
                  <div class="fp-brand"><span class="fp-mark">F</span> FinPilot</div>
                  <h1>Make the next cash decision with confidence.</h1>
                  <p>See where cash is going, ask about your numbers, and model the decisions that could change your runway.</p>
                  <ul><li>Cash flow and risk monitoring</li><li>CFO chat grounded in your transactions</li><li>Hiring and payment-delay scenarios</li></ul>
                </div>
            """)
        with access, st.container(key="fp_access", border=True):
            st.subheader("Access your workspace")
            if st.session_state.get("logout_message"):
                st.warning(st.session_state.pop("logout_message"))
            if DEMO_EMAIL and DEMO_PASSWORD:
                if st.button("Try the demo", type="primary", width="stretch"):
                    with st.spinner("Opening the demo workspace…"):
                        _login(DEMO_EMAIL, DEMO_PASSWORD)
                st.caption("Explore with sample transactions.")
                st.divider()

            tab_login, tab_signup = st.tabs(["Log in", "Sign up"])
            with tab_login, st.form("login_form", border=False):
                email = st.text_input("Email")
                password = st.text_input("Password", type="password")
                if st.form_submit_button("Log in", width="stretch"):
                    _login(email, password)

            with tab_signup:
                with st.form("signup_form", border=False):
                    s_email = st.text_input("Email", key="s_email")
                    s_password = st.text_input("Password (min 8 chars)", type="password", key="s_pw")
                    if st.form_submit_button("Create account", width="stretch"):
                        _signup(s_email, s_password)
                st.caption("New accounts join the shared demo organization.")

    st.stop()


user = st.session_state["user"]

with st.sidebar:
    st.html('<div class="fp-brand"><span class="fp-mark">F</span> FinPilot</div>')
    page = st.radio(
        "Workspace",
        ["Overview", "CFO Chat", "Scenario planner", "Import data"],
        key="workspace_page",
    )
    st.divider()
    with st.container(key="fp_account"):
        st.caption(f"Organization {user['organizationId']} · {user['role']}")
        st.html(f'<p class="fp-account-email">{escape(user["email"])}</p>')
        st.button("Log out", on_click=_clear_session, width="stretch")


VALID_TYPES = {"inflow", "outflow"}
REQUIRED_COLUMNS = {"date", "amount", "type", "category"}


def validate_import_df(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """
    Pure function: validates an uploaded transactions dataframe against the
    same rules the Node API enforces (kept in sync deliberately — this is a
    client-side pre-check, not a replacement for server-side validation,
    which still runs on every row when it's actually posted).

    Returns (valid_rows_df, list_of_error_messages_for_invalid_rows).
    """
    errors = []
    missing_cols = REQUIRED_COLUMNS - set(df.columns)
    if missing_cols:
        errors.append(f"Missing required column(s): {', '.join(sorted(missing_cols))}")
        return df.iloc[0:0], errors

    valid_mask = pd.Series(True, index=df.index)

    dates_parsed = pd.to_datetime(df["date"], errors="coerce")
    bad_dates = dates_parsed.isna()
    for idx in df.index[bad_dates]:
        errors.append(f"Row {idx + 2}: invalid date '{df.loc[idx, 'date']}'")
    valid_mask &= ~bad_dates

    amounts_numeric = pd.to_numeric(df["amount"], errors="coerce")
    bad_amounts = amounts_numeric.isna() | (amounts_numeric <= 0)
    for idx in df.index[bad_amounts]:
        errors.append(f"Row {idx + 2}: amount must be a positive number, got '{df.loc[idx, 'amount']}'")
    valid_mask &= ~bad_amounts

    bad_types = ~df["type"].isin(VALID_TYPES)
    for idx in df.index[bad_types]:
        errors.append(f"Row {idx + 2}: type must be 'inflow' or 'outflow', got '{df.loc[idx, 'type']}'")
    valid_mask &= ~bad_types

    bad_category = df["category"].isna() | (df["category"].astype(str).str.strip() == "")
    for idx in df.index[bad_category]:
        errors.append(f"Row {idx + 2}: category is required")
    valid_mask &= ~bad_category

    return df[valid_mask], errors


if page == "Overview":
    cashflow, cash_error = get("/api/cfo/cashflow")
    runway, runway_error = get("/api/cfo/runway")
    period = (
        f"Reporting period · {cashflow['period_start']} to {cashflow['period_end']}"
        if cashflow and cashflow.get("period_start") and cashflow.get("period_end")
        else "Cash flow, runway, and unusual activity across your organization."
    )
    page_heading("Financial overview", period)

    with st.container(key="fp_kpis"):
        inflows, outflows, net, runway_card = st.columns(4, gap="small")
        for column, label, field in (
            (inflows, "Cash in", "inflows"),
            (outflows, "Cash out", "outflows"),
            (net, "Net cash flow", "net_cashflow"),
        ):
            column.metric(label, f"{cashflow[field]:,.0f}" if cashflow else "—")
        runway_months = runway.get("runway_months") if runway else None
        runway_card.metric(
            "Runway",
            f"{runway_months:g} months" if runway_months is not None else ("No limit shown" if runway else "—"),
        )
    if cash_error:
        st.error(f"Could not load cash flow: {cash_error}")

    forecast_column, spending_column = st.columns([1.35, 1], gap="medium")
    with forecast_column, st.container(key="fp_forecast", border=True):
        st.subheader("Cash flow outlook")
        forecast, forecast_error = get("/api/cfo/forecast")
        if forecast_error:
            st.error(f"Could not load forecast: {forecast_error}")
        elif forecast:
            forecast_df = pd.DataFrame(forecast["forecast"])
            if not forecast_df.empty:
                forecast_df["week_start"] = pd.to_datetime(forecast_df["week_start"])
                st.line_chart(
                    forecast_df, x="week_start", y="predicted_net_cashflow",
                    x_label="Week starting", y_label="Projected net cash flow", color="#256a58", height=260,
                )
            st.caption(forecast["explanation"])
            backtest = forecast.get("backtest", {})
            if backtest.get("comparison"):
                with st.expander("Check forecast accuracy"):
                    bt_df = pd.DataFrame(backtest["comparison"]).rename(columns={
                        "actual_net_cashflow": "Actual", "predicted_net_cashflow": "Predicted",
                    })
                    bt_df["week_start"] = pd.to_datetime(bt_df["week_start"])
                    st.line_chart(bt_df, x="week_start", y=["Actual", "Predicted"], x_label="Week starting")
                    mae = backtest.get("mean_absolute_error")
                    if mae is not None:
                        st.caption(f"Mean absolute error · {mae:,.2f}")

    with spending_column, st.container(key="fp_spend", border=True):
        st.subheader("Spending breakdown")
        categories = cashflow.get("outflow_by_category", {}) if cashflow else {}
        if categories:
            cat_df = pd.DataFrame(categories.items(), columns=["Category", "Amount"]).sort_values(
                "Amount", ascending=False,
            )
            st.bar_chart(
                cat_df, x="Category", y="Amount", x_label="", y_label="Spend",
                color="#256a58", horizontal=True, sort=False, height=260,
            )
        else:
            st.caption("No spending breakdown available for this period.")
        if cashflow:
            with st.expander("Cash flow details"):
                st.write(cashflow["explanation"])

    risk_column, runway_column = st.columns([1.35, 1], gap="medium")
    with risk_column, st.container(key="fp_risk", border=True):
        st.subheader("Unusual activity")
        risk, risk_error = get("/api/cfo/risk")
        if risk_error:
            st.error(f"Could not load risk data: {risk_error}")
        elif risk:
            st.write(risk["explanation"])
            for label, key, fields in (
                ("Unusual outflows", "outflow_spikes", ["date", "category", "amount", "reason"]),
                ("Inflow gaps", "inflow_gaps", ["month", "actual_inflow", "trailing_average_inflow", "reason"]),
            ):
                if risk[key]:
                    with st.expander(label):
                        st.dataframe(pd.DataFrame(risk[key])[fields], hide_index=True)

    with runway_column, st.container(key="fp_runway", border=True):
        st.subheader("Runway details")
        if runway_error:
            st.error(f"Could not load runway: {runway_error}")
        elif runway:
            st.write(runway["explanation"])
            st.button(
                "Model a scenario",
                on_click=st.session_state.update,
                kwargs={"workspace_page": "Scenario planner"},
            )


if page == "CFO Chat":
    page_heading("CFO Chat", "Ask a question about your organization’s financial activity.")
    history = st.session_state.setdefault("chat_history", [])
    conversation, prompts_column = st.columns([2.65, 1], gap="medium")
    with prompts_column, st.container(key="fp_prompts", border=True):
        st.subheader("Suggested questions")
        prompts = (
            "How is cash flow this month?",
            "How many months of runway do we have?",
            "What does the next few weeks’ forecast look like?",
            "Are there any unusual transactions I should review?",
        )
        selected_prompt = None
        for index, prompt in enumerate(prompts):
            if st.button(prompt, key=f"fp_prompt_{index}", width="stretch"):
                selected_prompt = prompt
        if history:
            st.divider()
            st.button("New chat", on_click=history.clear, width="stretch")

    with conversation, st.container(key="fp_conversation", border=True):
        if not history:
            st.html("""
                <div class="fp-chat-empty">
                  <span class="fp-mark">F</span>
                  <h2>What’s on your mind?</h2>
                  <p>Ask about cash flow, runway, forecasts, or unusual transactions.</p>
                </div>
            """)
        for message in history:
            avatar = ":material/insights:" if message["role"] == "assistant" else ":material/person:"
            with st.chat_message(message["role"], avatar=avatar):
                if message["role"] == "user":
                    st.html(f'<p class="fp-message-text">{escape(message["content"])}</p>')
                elif message.get("error"):
                    st.error(message["content"])
                else:
                    st.markdown(message["content"])
                    agents = message.get("agents_used") or []
                    if agents or message.get("reasoning"):
                        with st.expander("How this answer was produced"):
                            if agents:
                                st.caption("Agents used · " + ", ".join(agents))
                            if message.get("reasoning"):
                                st.caption(message["reasoning"])
                            if agents and message.get("is_fallback"):
                                st.caption("Direct summary from the finance agents")
        question = st.chat_input("Ask about your finances", key="cfo_question") or selected_prompt
        if question and (question := question.strip()):
            history.append({"role": "user", "content": question})
            with st.chat_message("user", avatar=":material/person:"):
                st.html(f'<p class="fp-message-text">{escape(question)}</p>')
            with st.chat_message("assistant", avatar=":material/insights:"):
                with st.spinner("Reviewing your financial data…"):
                    result, err = post("/api/cfo/ask", {"question": question})
            if err:
                history.append({
                    "role": "assistant",
                    "content": f"Could not reach the CFO agent. Please try again. {err}",
                    "error": True,
                })
            else:
                history.append({
                    "role": "assistant",
                    "content": result["answer"],
                    "agents_used": result["agents_used"],
                    "reasoning": result["reasoning"],
                    "is_fallback": result.get("is_fallback", False),
                })
            st.rerun()


if page == "Scenario planner":
    page_heading("Cash runway planner", "See how a new hire and a late customer payment could affect your cash buffer.")
    baseline, err = get("/api/cfo/scenario/baseline")
    if err:
        st.error(f"Could not load the baseline: {err}")
    else:
        st.subheader("Scenario assumptions")
        st.caption(
            f"Baseline defaults use recorded cash through {baseline['as_of']} and net cash "
            f"movement from {baseline['period_start']} through {baseline['as_of']}. "
            "Enter all amounts in the same currency as your transactions."
        )
        if not baseline["transaction_count"]:
            st.info("There are no recent transactions. Enter your own cash assumptions to run a scenario.")

        with st.form("scenario_assumptions", border=True):
            current, change = st.columns(2)
            with current:
                opening_cash = st.number_input("Starting cash", value=float(baseline["opening_cash"]), step=100.0, format="%.2f")
                monthly_net = st.number_input(
                    "Regular net cash flow per 30 days",
                    value=float(baseline["monthly_net"]),
                    step=100.0,
                    format="%.2f",
                    help="Enter a negative amount for net outflow. Exclude the one-time payment below.",
                )
                cash_floor = st.number_input("Minimum cash buffer", value=0.0, step=100.0, format="%.2f")
                horizon = st.number_input("Projection length in days", min_value=1, max_value=365, value=90)
            with change:
                hire_cost = st.number_input("Monthly cost of new hire", min_value=0.0, value=8000.0, step=100.0, format="%.2f")
                payment_amount = st.number_input(
                    "Expected one-time customer payment", min_value=0.0, value=25000.0, step=100.0, format="%.2f",
                    help="Illustrative amount. Replace it with the invoice you want to model.",
                )
                due_in = st.number_input("Payment due in days", min_value=1, max_value=365, value=15)
                delay = st.number_input("Days payment is late", min_value=0, max_value=365, value=30)
            submitted = st.form_submit_button("Compare scenarios", type="primary")

        if submitted:
            st.session_state.pop("scenario_result", None)
            with st.spinner("Projecting daily cash balances…"):
                result, err = post("/api/cfo/scenario", {
                    "opening_cash": opening_cash,
                    "monthly_net": monthly_net,
                    "monthly_hire_cost": hire_cost,
                    "payment_amount": payment_amount,
                    "due_in_days": due_in,
                    "delay_days": delay,
                    "cash_floor": cash_floor,
                    "horizon_days": horizon,
                })
            if err:
                st.error(f"Could not calculate the scenario: {err}")
            else:
                st.session_state.scenario_result = result

        result = st.session_state.get("scenario_result")
        if result:
            st.subheader("Baseline vs. scenario")
            ending = result["projection"][-1]
            baseline_card, scenario_card, floor_card = st.columns(3)
            baseline_card.metric("Baseline ending cash", f"{ending['baseline']:,.2f}")
            scenario_card.metric(
                "Scenario ending cash", f"{ending['scenario']:,.2f}",
                delta=f"{ending['scenario'] - ending['baseline']:+,.2f} vs. baseline",
            )
            floor_card.metric("Scenario first below buffer", result["first_below_floor"]["scenario"] or "No breach")
            projection = pd.DataFrame(result["projection"]).rename(columns={"baseline": "Baseline", "scenario": "Scenario"})
            projection["date"] = pd.to_datetime(projection["date"])
            projection["Minimum buffer"] = result["cash_floor"]
            st.line_chart(
                projection, x="date", y=["Baseline", "Scenario", "Minimum buffer"],
                x_label="Date", y_label="Cash balance", color=["#18745e", "#ac602b", "#4975a4"],
            )
            st.write(result["summary"])
            if result["cfo_explanation"]:
                with st.expander("CFO interpretation", expanded=True):
                    st.write(result["cfo_explanation"])
            with st.expander("Calculation and daily balances"):
                st.caption(
                    "Daily balances start with opening cash and add one-thirtieth of regular net cash flow "
                    "each day. The scenario also deducts one-thirtieth of the monthly hire cost each day, "
                    "starting tomorrow. Each path adds the expected payment once on its scheduled date."
                )
                st.caption(
                    f"Baseline payment date {result['baseline_payment_date']} · "
                    f"Scenario payment date {result['scenario_payment_date']}"
                )
                st.dataframe(projection, hide_index=True)


# ---------------------------------------------------------------------------
# Import Data tab — imports always land in the logged-in user's own
# organization. There is no org selector here; organization creation is an
# admin-only, separate action (see SETUP.md for the bootstrap script).
# ---------------------------------------------------------------------------
if page == "Import data":
    page_heading("Import transactions", "Upload a CSV and review valid rows before adding them to your organization.")
    st.caption(
        f"Upload a CSV to add transactions to your organization (ID {user['organizationId']}). "
        "Required columns: date, amount, type (inflow/outflow), category. Description is optional."
    )

    with st.expander("Show expected CSV format"):
        st.code(
            "date,amount,type,category,description\n"
            "2026-01-05,50000,inflow,revenue,Client payment\n"
            "2026-01-10,15000,outflow,rent,Office rent",
            language="csv",
        )

    uploaded_file = st.file_uploader("Choose a CSV file", type=["csv"])

    if uploaded_file is not None:
        try:
            raw_df = pd.read_csv(uploaded_file)
        except Exception as e:
            st.error(f"Could not read this file as CSV: {e}")
            raw_df = None

        if raw_df is not None:
            valid_df, errors = validate_import_df(raw_df)

            st.write(f"**{len(valid_df)} of {len(raw_df)} rows are valid.**")

            if errors:
                with st.expander(f"⚠️ {len(errors)} row(s) will be skipped — click to see why"):
                    for e in errors:
                        st.text(e)

            if not valid_df.empty:
                st.dataframe(valid_df.head(20))
                if len(valid_df) > 20:
                    st.caption(f"...and {len(valid_df) - 20} more rows")

                st.warning(
                    f"This will add {len(valid_df)} transaction(s) to your organization "
                    f"(ID {user['organizationId']}). This does not overwrite existing data — it adds to it."
                )

                if st.button(f"Import {len(valid_df)} transactions", type="primary"):
                    progress = st.progress(0, text="Starting import...")
                    succeeded = 0
                    failed = []

                    for i, (_, row) in enumerate(valid_df.iterrows()):
                        # No org_id in this payload at all — Node derives it
                        # from the JWT. Even if something upstream injected
                        # one, routes/transactions.js on the server ignores it.
                        payload = {
                            "date": str(pd.to_datetime(row["date"]).date()),
                            "amount": float(row["amount"]),
                            "type": row["type"],
                            "category": str(row["category"]),
                        }
                        if "description" in row and pd.notna(row.get("description")):
                            payload["description"] = str(row["description"])

                        _, err = post("/api/transactions", payload)
                        if err:
                            failed.append((i + 2, err))
                        else:
                            succeeded += 1

                        progress.progress(
                            (i + 1) / len(valid_df),
                            text=f"Imported {i + 1} of {len(valid_df)}...",
                        )

                    progress.empty()
                    st.success(f"Imported {succeeded} of {len(valid_df)} transactions successfully.")
                    if failed:
                        with st.expander(f"⚠️ {len(failed)} row(s) failed during import"):
                            for row_num, err in failed:
                                st.text(f"Row {row_num}: {err}")
