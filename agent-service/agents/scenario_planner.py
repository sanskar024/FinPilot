"""Daily cash projections for a baseline and a hiring/payment-delay scenario."""

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")


def project_cash(
    as_of: date,
    opening_cash: Decimal,
    daily_net: Decimal,
    monthly_hire_cost: Decimal,
    payment_amount: Decimal,
    due_in_days: int,
    delay_days: int,
    cash_floor: Decimal,
    horizon_days: int,
) -> dict:
    """Apply a one-time receipt and prorate hire cost over 30-day months."""
    received_in_days = due_in_days + delay_days
    rows = []
    minima = {}
    first_below = {"baseline": None, "scenario": None}

    for day in range(horizon_days + 1):
        day_date = (as_of + timedelta(days=day)).isoformat()
        regular_cash = opening_cash + daily_net * day
        baseline = regular_cash + (payment_amount if day >= due_in_days else 0)
        scenario = regular_cash - monthly_hire_cost * day / 30
        if day >= received_in_days:
            scenario += payment_amount
        balances = {
            "baseline": baseline.quantize(CENT, rounding=ROUND_HALF_UP),
            "scenario": scenario.quantize(CENT, rounding=ROUND_HALF_UP),
        }
        for name, balance in balances.items():
            minima[name] = min(minima.get(name, balance), balance)
            if balance < cash_floor and first_below[name] is None:
                first_below[name] = day_date
        rows.append({"date": day_date, **{name: float(value) for name, value in balances.items()}})

    return {
        "projection": rows,
        "cash_floor": float(cash_floor),
        "baseline_payment_date": (as_of + timedelta(days=due_in_days)).isoformat(),
        "scenario_payment_date": (as_of + timedelta(days=received_in_days)).isoformat(),
        "minimum_cash": {name: float(value) for name, value in minima.items()},
        "first_below_floor": first_below,
    }


def summarize_projection(result: dict) -> str:
    last = result["projection"][-1]
    parts = []
    for name in ("baseline", "scenario"):
        first = result["first_below_floor"][name]
        floor_result = f"first falls below the floor on {first}" if first else "stays at or above the floor"
        parts.append(
            f"The {name} {floor_result}, reaches a low of {result['minimum_cash'][name]:,.2f}, "
            f"and ends at {last[name]:,.2f} on {last['date']}."
        )
    return " ".join(parts)
