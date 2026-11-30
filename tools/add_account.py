"""Add an account (a portfolio with a margin loan and broker snapshots) from a JSON file. Asks before writing.

    .venv\\Scripts\\python tools\\add_account.py data\\private\\aylon_personal.json

The JSON file holds your own account data, so keep it in data\\private\\ (never committed to git).
What it does, after showing a preview and the sanity checks and getting your "yes":
1. creates the portfolio (kind, broker, account number, note);
2. imports the current holdings at the broker's average price (opening positions, the same import as a holdings
   list: performance starts from that day's market value, the cost basis stays the broker's average);
3. saves the margin loan terms and the broker snapshots.
Every write goes through the app's own routes, so it is checked and lands in the audit log. Delete the portfolio in
the app to undo it all.
"""
import io
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def checks(d: dict) -> list[str]:
    h, v = d["holdings"], d.get("validation") or {}
    mv = sum(x["quantity"] * x["last"] for x in h if x.get("last") is not None)
    cost = sum(x["quantity"] * x["avg_price"] for x in h)
    out = [f"Sum of shares x last price: {mv:,.2f}"]
    if v.get("market_value"):
        gap = (mv / v["market_value"] - 1) * 100
        out.append(f"  broker market value {v['market_value']:,.2f}: gap {gap:+.2f}% ({'OK' if abs(gap) <= 0.1 else 'CHECK'}, limit 0.1%)")
    out.append(f"Sum of shares x avg price (cost): {cost:,.2f}")
    out.append(f"Unrealized from these: {mv - cost:,.2f}")
    if v.get("unrealized") is not None:
        out.append(f"  broker unrealized {v['unrealized']:,.2f}: gap {mv - cost - v['unrealized']:+,.2f}")
    if v.get("net_liquidation") and v.get("market_value"):
        out.append(f"Cash worked out = net value - market value = {v['net_liquidation'] - v['market_value']:,.2f}")
        out.append(f"Leverage = market value / net value = {v['market_value'] / v['net_liquidation']:.2f}x")
    return out


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    d = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    p = d["portfolio"]
    print(f"Portfolio: {p['name']} ({p.get('kind', 'advisory')}), broker {p.get('broker', '')}, account {p.get('account', '')}")
    print(f"Holdings as of {d['as_of']}:")
    for x in d["holdings"]:
        print(f"  {x['symbol']:<6} {x['quantity']:>8g} @ avg {x['avg_price']:>9.2f}" + (f", last {x['last']:.2f}" if x.get("last") else ""))
    print("\nSanity checks:")
    for line in checks(d):
        print("  " + line)
    if d.get("margin"):
        m = d["margin"]
        print(f"\nMargin loan: {m.get('lender', '')}, {m.get('benchmark', 'EFFR')} {m['benchmark_rate_pct']}% + {m['spread_pct']}% = "
              f"{m['benchmark_rate_pct'] + m['spread_pct']:.2f}% a year")
    print(f"Snapshots: {', '.join(s['date'] for s in d.get('snapshots', []))}")
    if input("\nWrite this into the app? Type yes: ").strip().lower() != "yes":
        sys.exit("Nothing written.")

    sys.path.insert(0, str(ROOT / "backend"))
    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app)
    names = {x["name"].strip().lower() for x in c.get("/api/portfolios").json()}
    if p["name"].strip().lower() in names:
        sys.exit(f"A portfolio named {p['name']} already exists. Nothing written.")
    r = c.post("/api/portfolios", json={k: p.get(k) for k in ("name", "note", "aliases", "kind", "broker", "account") if p.get(k) is not None})
    r.raise_for_status()
    pid = r.json()["id"]
    csv = "ticker,quantity,avg_price,currency\n" + "".join(f"{x['symbol']},{x['quantity']},{x['avg_price']},{x.get('currency', 'USD')}\n" for x in d["holdings"])
    r = c.post(f"/api/holdings/import?commit=true&portfolio={pid}&as_of={d['as_of']}", files={"file": ("holdings.csv", io.BytesIO(csv.encode()), "text/csv")})
    r.raise_for_status()
    print(f"Holdings imported: {r.json().get('imported')}")
    if d.get("margin"):
        c.put(f"/api/portfolios/{pid}/margin", json=d["margin"]).raise_for_status()
    for s in d.get("snapshots", []):
        c.post(f"/api/portfolios/{pid}/snapshots", json=s).raise_for_status()
    lv = c.get(f"/api/portfolios/{pid}/leverage").json()
    now = lv.get("now") or {}
    print("\nIn the app now (latest close, cash from the latest snapshot):")
    for k in ("equity", "market_value", "loan", "leverage", "monthly_interest", "annual_interest", "breakeven_return_pct", "margin_call_drop_pct"):
        v = now.get(k)
        print(f"  {k:<22} {v:,.2f}" if isinstance(v, (int, float)) else f"  {k:<22} -")
    print(f"\nDone. Open the app and pick {p['name']}.")


if __name__ == "__main__":
    main()
