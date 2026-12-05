"""
FastAPI entry point — exposes the 5 agents over HTTP.

Only the Node API should ever call this service (see ALLOWED_ORIGINS in
.env) — Streamlit talks to Node, Node talks here. This keeps one clear
entry point into the whole system.
"""

import json
import os
from datetime import date, timedelta
from decimal import Decimal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agents.cashflow_agent import compute_cashflow, fetch_transactions, run_cashflow_agent
from agents.cfo_chat_agent import generate_gemini_answer, run_cfo_chat_agent
from agents.forecast_agent import run_forecast_agent
from agents.risk_agent import run_risk_agent
from agents.runway_agent import fetch_all_time_balance, fetch_latest_transaction_date, run_runway_agent
from agents.scenario_planner import project_cash, summarize_projection
from db.session import get_session
from guardrails.output_schema import (
    CashflowResponse,
    ChatResponse,
    ForecastResponse,
    RiskResponse,
    RunwayResponse,
    validate_output,
)

load_dotenv()

app = FastAPI(title="FinPilot Agent Service")

allowed_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:4000").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    org_id: int
    question: str


class ScenarioRequest(BaseModel):
    org_id: int
    opening_cash: Decimal = Field(max_digits=15, decimal_places=2)
    monthly_net: Decimal = Field(max_digits=15, decimal_places=2)
    monthly_hire_cost: Decimal = Field(ge=0, max_digits=15, decimal_places=2)
    payment_amount: Decimal = Field(ge=0, max_digits=15, decimal_places=2)
    due_in_days: int = Field(ge=1, le=365)
    delay_days: int = Field(ge=0, le=365)
    cash_floor: Decimal = Field(max_digits=15, decimal_places=2)
    horizon_days: int = Field(ge=1, le=365)


@app.get("/scenario/baseline")
def scenario_baseline(org_id: int, session: Session = Depends(get_session)):
    as_of = fetch_latest_transaction_date(session, org_id)
    start = as_of - timedelta(days=29)
    transactions = fetch_transactions(session, org_id, start, as_of)
    return {
        "as_of": as_of.isoformat(),
        "period_start": start.isoformat(),
        "opening_cash": fetch_all_time_balance(session, org_id),
        "monthly_net": compute_cashflow(transactions, period_days=30)["net_cashflow"],
        "transaction_count": len(transactions),
    }


@app.post("/scenario")
def scenario(request: ScenarioRequest, session: Session = Depends(get_session)):
    result = project_cash(
        as_of=fetch_latest_transaction_date(session, request.org_id),
        opening_cash=request.opening_cash,
        daily_net=request.monthly_net / 30,
        monthly_hire_cost=request.monthly_hire_cost,
        payment_amount=request.payment_amount,
        due_in_days=request.due_in_days,
        delay_days=request.delay_days,
        cash_floor=request.cash_floor,
        horizon_days=request.horizon_days,
    )
    summary = summarize_projection(result)
    facts = {key: value for key, value in result.items() if key != "projection"}
    facts["ending_cash"] = result["projection"][-1]
    facts["monthly_hire_cost"] = float(request.monthly_hire_cost)
    facts["payment_amount"] = float(request.payment_amount)
    explanation = generate_gemini_answer(
        "Explain these computed cash scenario results in two short sentences. Use only the "
        "provided figures and dates. Discuss the payment timing and cash floor when relevant. "
        "Avoid a hiring recommendation or implying that the projection is certain.\n"
        f"{json.dumps(facts, sort_keys=True)}"
    )
    return {**result, "summary": summary, "cfo_explanation": explanation}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/cashflow")
def cashflow(
    org_id: int,
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    session: Session = Depends(get_session),
):
    if end is None:
        end = fetch_latest_transaction_date(session, org_id)
    if start is None:
        start = end.replace(day=1)

    result = run_cashflow_agent(session, org_id, start, end)
    return validate_output(CashflowResponse, result)


@app.get("/runway")
def runway(org_id: int, session: Session = Depends(get_session)):
    result = run_runway_agent(session, org_id)
    return validate_output(RunwayResponse, result)


@app.get("/forecast")
def forecast(org_id: int, weeks_ahead: int = 6, session: Session = Depends(get_session)):
    result = run_forecast_agent(session, org_id, weeks_ahead=weeks_ahead)
    return validate_output(ForecastResponse, result)


@app.get("/risk")
def risk(org_id: int, session: Session = Depends(get_session)):
    result = run_risk_agent(session, org_id)
    return validate_output(RiskResponse, result)


@app.post("/chat")
def chat(request: ChatRequest, session: Session = Depends(get_session)):
    try:
        return run_cfo_chat_agent(session, request.org_id, request.question)
    except Exception as e:
        # An unexpected agent failure should surface as a clear 500, not a
        # half-formed or fabricated answer — this is part of the
        # hallucination guardrail too.
        raise HTTPException(status_code=500, detail=f"Chat agent failed: {str(e)}")
