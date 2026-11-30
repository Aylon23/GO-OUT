"""Leverage on an account with a margin loan: what is borrowed, what it costs, and how far a margin call is.

Inputs:
- the positions held now (from the transactions) at the latest close: the market value;
- the latest account snapshot from the broker: cash (negative = the loan), the maintenance margin and the
  excess liquidity at that moment;
- the loan terms (benchmark rate + spread).

Equity now = market value now + cash from the snapshot. Cash moves with trades, interest and deposits after the
snapshot, so the panel says how old the cash figure is. Amounts are in the loan's currency (USD): this panel is
about the loan, and it never mixes currencies with the rest of the screen.

Performance elsewhere stays stock performance only (unlevered); this panel is the only place leverage shows.
"""
from __future__ import annotations

import datetime as dt
import json

from sqlmodel import Session, select

from .models import AccountSnapshot, MarginLoan, Portfolio


def latest_snapshot(session: Session, pid: int) -> AccountSnapshot | None:
    return session.exec(select(AccountSnapshot).where(AccountSnapshot.portfolio_id == pid)
                        .order_by(AccountSnapshot.date.desc(), AccountSnapshot.id.desc())).first()


def snapshots(session: Session, pid: int) -> list[dict]:
    rows = session.exec(select(AccountSnapshot).where(AccountSnapshot.portfolio_id == pid).order_by(AccountSnapshot.date)).all()
    out = []
    for r in rows:
        d = r.model_dump()
        d["date"] = r.date.isoformat()
        d["holdings"] = json.loads(r.holdings or "[]")
        out.append(d)
    return out


def _ils_per_usd(session: Session) -> float | None:
    from .market.cache import NoPriceData, load_history

    try:
        return float(load_history(session, "ILS=X", fetch=False)["close"].iloc[-1])
    except (NoPriceData, IndexError, KeyError):
        return None


def market_value_now(session: Session, pid: int, currency: str = "USD") -> tuple[float | None, dt.date | None, list[str]]:
    """Positions held now at their latest close, in `currency`. Missing prices are listed, never guessed."""
    from . import services
    from .market.cache import NoPriceData, load_history

    ctx = services.Context(session, pid)
    if ctx.series is None:
        return None, None, []
    held = services.open_positions(ctx)
    rate = _ils_per_usd(session)
    total, last_day, missing = 0.0, None, []
    for t, q in held.items():
        try:
            c = load_history(session, t)["close"]
        except NoPriceData:
            missing.append(t)
            continue
        px, day = float(c.iloc[-1]), c.index[-1]
        ccy = "ILS" if t.endswith(".TA") else "USD"
        if ccy != currency:
            if rate is None:
                missing.append(t)
                continue
            px = px / rate if ccy == "ILS" else px * rate
        total += q * px
        last_day = day if last_day is None else max(last_day, day)
    return total, last_day, missing


def metrics(mv: float, cash: float, cash_ils_in_ccy: float, rate_pct: float | None, maint_ratio: float | None) -> dict:
    """One function for every leverage figure, so the same value shows everywhere."""
    loan = max(0.0, -(cash + cash_ils_in_ccy))
    equity = mv + cash + cash_ils_in_ccy
    out = {"market_value": mv, "loan": loan, "equity": equity,
           "leverage": mv / equity if equity > 0 else None,
           "rate_pct": rate_pct}
    if rate_pct is not None:
        annual = loan * rate_pct / 100
        out.update(annual_interest=annual, monthly_interest=annual / 12, breakeven_return_pct=annual / mv * 100 if mv else None)
    if maint_ratio is not None and mv > 0:
        maint = maint_ratio * mv
        excess = equity - maint
        out.update(maint_ratio=maint_ratio, maint_margin=maint, excess_liquidity=excess,
                   margin_call_drop_pct=excess / (mv * (1 - maint_ratio)) * 100 if maint_ratio < 1 else None)
    return out


def payload(session: Session, pid: int) -> dict:
    p = session.get(Portfolio, pid)
    loan = session.get(MarginLoan, pid)
    snap = latest_snapshot(session, pid)
    base = {"portfolio_id": pid, "kind": (p.kind if p else "advisory") or "advisory", "broker": p.broker if p else "",
            "account": p.account if p else "", "configured": bool(loan or snap)}
    if not base["configured"]:
        return base
    ccy = (loan.currency if loan else None) or (snap.currency if snap else "USD")
    rate_pct = (loan.benchmark_rate_pct + loan.spread_pct) if loan else None
    mv_now, price_day, missing = market_value_now(session, pid, ccy)
    rate = _ils_per_usd(session)
    out = {**base, "currency": ccy, "snapshot": None, "now": None, "loan_terms": None, "missing_prices": missing,
           "price_date": price_day.isoformat() if price_day else None}
    if loan:
        out["loan_terms"] = {"lender": loan.lender, "benchmark": loan.benchmark, "benchmark_rate_pct": loan.benchmark_rate_pct,
                             "spread_pct": loan.spread_pct, "rate_pct": rate_pct, "late_rate_pct": loan.benchmark_rate_pct + loan.late_spread_pct,
                             "start": loan.start.isoformat() if loan.start else None, "end": loan.end.isoformat() if loan.end else None,
                             "repay_by": loan.repay_by.isoformat() if loan.repay_by else None, "charged": loan.charged,
                             "fees_note": loan.fees_note, "interest_log": json.loads(loan.interest_log or "[]")}
    if snap is None:
        return out
    ils = (snap.cash_ils or 0.0)
    ils_in = (ils / rate if ccy == "USD" else ils * rate) if (ils and rate) else 0.0
    cash = snap.cash if snap.cash is not None else ((snap.net_liquidation or 0) - (snap.market_value or 0))
    # a cash figure worked out from the net value already holds every balance: do not add the shekel balance again
    if snap.cash is None:
        ils_in = 0.0
    maint_ratio = (snap.maint_margin / snap.market_value) if snap.maint_margin and snap.market_value else None
    s = {"date": snap.date.isoformat(), "net_liquidation": snap.net_liquidation, "market_value": snap.market_value,
         "cash": cash, "cash_derived": snap.cash is None, "cash_ils": snap.cash_ils, "excess_liquidity": snap.excess_liquidity,
         "maint_margin": snap.maint_margin, "buying_power": snap.buying_power, "unrealized": snap.unrealized, "source": snap.source}
    if snap.market_value:
        s["metrics"] = metrics(snap.market_value, cash, ils_in, rate_pct, maint_ratio)
    out["snapshot"] = s
    if mv_now is not None:
        out["now"] = metrics(mv_now, cash, ils_in, rate_pct, maint_ratio)
        out["now"]["cash_as_of"] = snap.date.isoformat()
    return out
