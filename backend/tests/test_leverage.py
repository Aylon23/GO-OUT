import datetime as dt
import io

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app import leverage, services
from app.main import app
from app.models import Portfolio, Recommendation, Transaction, TxType
from tests.conftest import frame

DAYS = [dt.date(2026, 11, 2) + dt.timedelta(days=i) for i in range(30) if (dt.date(2026, 11, 2) + dt.timedelta(days=i)).weekday() < 5]


def test_the_figures_match_the_broker_screen():
    # 2026-11-30: market value 76,471.84, net value 28,293, maintenance 19,119.82, EFFR 3.88% + 6.5%
    f = leverage.metrics(76471.84, 28293 - 76471.84, 0.0, 3.88 + 6.5, 19119.82 / 76471.84)
    assert f["loan"] == pytest.approx(48178.84) and f["equity"] == pytest.approx(28293)
    assert f["leverage"] == pytest.approx(2.70, abs=0.005)
    assert f["annual_interest"] == pytest.approx(48178.84 * 0.1038) and f["monthly_interest"] == pytest.approx(416.75, abs=0.01)
    assert f["breakeven_return_pct"] == pytest.approx(6.54, abs=0.01)
    assert f["excess_liquidity"] == pytest.approx(9173.18, abs=0.01)  # the broker shows 9,173.59
    assert f["margin_call_drop_pct"] == pytest.approx(16.0, abs=0.05)
    assert leverage.metrics(1000, 500, 0.0, 10, 0.25)["loan"] == 0  # no loan when cash is positive


def test_own_account_with_loan_and_snapshots(session, fake):
    services.bump_revision()
    for t, px in (("AVGO", 318.81), ("SPY", 600), ("QQQ", 655.86), ("ILS=X", 3.2)):
        fake.frames[t] = frame([(d.isoformat(), px) for d in DAYS])
    c = TestClient(app)
    p = c.post("/api/portfolios", json={"name": "Aylon — Personal", "kind": "own", "broker": "Excellence", "account": "1"}).json()
    assert p["kind"] == "own" and c.post("/api/portfolios", json={"name": "X", "kind": "boss"}).status_code == 400
    pid = p["id"]
    csv = "ticker,quantity,avg_price,currency\nAVGO,43,332.78,USD\nQQQ,18,660.20,USD\n"
    assert c.post(f"/api/holdings/import?commit=true&portfolio={pid}&as_of={DAYS[-1]}", files={"file": ("h.csv", io.BytesIO(csv.encode()), "text/csv")}).status_code == 200
    assert c.get(f"/api/portfolios/{pid}/leverage").json()["configured"] is False
    c.put(f"/api/portfolios/{pid}/margin", json={"lender": "Excellence", "benchmark_rate_pct": 3.88, "spread_pct": 6.5})
    mv = 43 * 318.81 + 18 * 655.86
    r = c.post(f"/api/portfolios/{pid}/snapshots", json={"date": DAYS[-1].isoformat(), "net_liquidation": 10000, "market_value": mv,
                                                        "maint_margin": 0.25 * mv, "cash_ils": -2283.9})
    assert r.status_code == 200
    lv = c.get(f"/api/portfolios/{pid}/leverage").json()
    assert lv["snapshot"]["cash_derived"] and lv["snapshot"]["cash"] == pytest.approx(10000 - mv)
    # cash worked out from the net value already holds the shekel balance: it is not counted twice
    assert lv["now"]["equity"] == pytest.approx(10000) and lv["now"]["leverage"] == pytest.approx(mv / 10000)
    assert lv["loan_terms"]["rate_pct"] == pytest.approx(10.38) and lv["snapshots"][0]["flows_known"] is False
    from app.models import AuditEntry
    assert {"margin", "snapshot"} <= {e.action for e in session.exec(select(AuditEntry)).all()}


def test_own_account_trades_never_become_suggested_calls(session, fake):
    from app import history_import

    services.bump_revision()
    fake.frames["NVDA"] = frame([(d.isoformat(), 150) for d in DAYS])
    session.add(Portfolio(id=2, name="Keren"))
    session.add(Portfolio(id=3, name="Mine", kind="own"))
    session.commit()
    for pid in (2, 3):
        session.add(Transaction(portfolio_id=pid, ticker="NVDA", type=TxType.BUY, date=DAYS[3], quantity=5, price=150, origin="history"))
    session.commit()
    history_import.infer_calls(session)
    assert session.exec(select(Recommendation)).all() == []  # Keren alone is not two portfolios
    session.get(Portfolio, 3).kind = "advisory"
    session.commit()
    history_import.infer_calls(session)
    assert len(session.exec(select(Recommendation)).all()) == 1
