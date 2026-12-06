import datetime as dt

import pytest

from app import services
from app.models import Transaction, TxType
from tests.conftest import frame

D = [dt.date(2026, 11, 2) + dt.timedelta(days=i) for i in range(10)]


def test_a_loss_taken_on_a_sale_stays_in_the_percentage(session, fake):
    services.bump_revision()
    fake.frames["ILS=X"] = frame([(d.isoformat(), 3.3) for d in D])
    for t in ("SPY", "QQQ"):
        fake.frames[t] = frame([(d.isoformat(), 100) for d in D])
    fake.frames["WIN"] = frame([(d.isoformat(), 120) for d in D])  # bought at 100, now 120
    fake.frames["LOSE"] = frame([(d.isoformat(), 60) for d in D])  # bought at 100, sold at 60
    for t in ("WIN", "LOSE"):
        session.add(Transaction(portfolio_id=1, ticker=t, type=TxType.BUY, date=D[0], quantity=10, price=100, currency="USD"))
    session.commit()
    before = services.cost_summary(services.Context(session, 1))
    assert before["total_gain_pct"] == pytest.approx((200 - 400) / 2000)  # -10%
    session.add(Transaction(portfolio_id=1, ticker="LOSE", type=TxType.SELL, date=D[5], quantity=10, price=60, currency="USD"))
    session.commit()
    services.bump_revision()
    after = services.cost_summary(services.Context(session, 1))
    assert after["gain_pct"] == pytest.approx(0.20)  # open positions alone look fine...
    assert after["realized"] == pytest.approx(-400) and after["sold_cost"] == pytest.approx(1000)
    assert after["total_gain_pct"] == pytest.approx(before["total_gain_pct"])  # ...but selling the loser changes nothing
