import { api, type LeverageFigures } from "../lib/api";
import { dateLong, money } from "../lib/format";
import { useData } from "../lib/hooks";
import { InfoTip } from "./ui";

/** Own accounts on margin: what is borrowed, what it costs, and how far a margin call is. Amounts in the loan's currency. */
export function LeveragePanel({ pid }: { pid: number }) {
  const q = useData(() => api.leverage(pid), `leverage-${pid}`);
  const d = q.data;
  if (!d || !d.configured) return null;
  const ccy = d.currency ?? "USD";
  const f: LeverageFigures | null | undefined = d.now ?? d.snapshot?.metrics;
  const m = (v: number | null | undefined, dec = 0) => (v == null ? "–" : money(v, ccy, { decimals: dec }));
  const n = (v: number | null | undefined, dec = 1, unit = "%") => (v == null ? "–" : `${v.toFixed(dec)}${unit}`);
  const t = d.loan_terms;
  const rows: [string, string, string][] = f ? [
    ["Equity", m(f.equity), "Market value plus cash (negative cash is the loan)."],
    ["Market value", m(f.market_value), d.price_date ? `Holdings at the close of ${dateLong(d.price_date)}.` : "Holdings at the latest close."],
    ["Loan", m(f.loan), f.cash_as_of ? `From the broker snapshot of ${dateLong(f.cash_as_of)}. Trades, interest and deposits since then are not in it.` : "From the latest broker snapshot."],
    ["Leverage", f.leverage == null ? "–" : `${f.leverage.toFixed(2)}x`, "Market value divided by equity."],
    ["Monthly interest", m(f.monthly_interest), "Loan x annual rate / 12."],
    ["Annual interest", m(f.annual_interest), "Loan x annual rate."],
    ["Break-even return", n(f.breakeven_return_pct), "The yearly return the holdings need just to pay the interest: annual interest / market value."],
    ["Margin-call distance", f.margin_call_drop_pct == null ? "–" : `${f.margin_call_drop_pct.toFixed(1)}% drop`,
      "How far the market value can fall before the excess liquidity is gone: excess / (market value x (1 - maintenance ratio)). The maintenance ratio comes from the latest broker snapshot."],
  ] : [];
  return (
    <section className="mt-12" aria-label="Leverage">
      <h2 className="text-base font-semibold">Margin loan</h2>
      <p className="mt-1 max-w-[72ch] text-xs text-faint">
        Performance on this page is stock performance only. This panel is the only place the loan shows: in {ccy}, with cash from the broker snapshot of {d.snapshot ? dateLong(d.snapshot.date) : "–"}.
      </p>
      {(d.missing_prices?.length ?? 0) > 0 && <p className="mt-2 text-xs text-loss">No price for {d.missing_prices!.join(", ")}: left out of the market value.</p>}
      <dl className="mt-4 grid max-w-[72ch] grid-cols-2 gap-x-8 gap-y-3 text-sm sm:grid-cols-4">
        {rows.map(([k, v, tip]) => (
          <div key={k}><dt className="flex items-center gap-1 text-xs text-muted">{k}<InfoTip text={tip} /></dt><dd className="num mt-0.5 text-text">{v}</dd></div>
        ))}
      </dl>
      {t && (
        <p className="mt-4 max-w-[72ch] text-xs text-muted">
          {t.lender}: {t.benchmark} {t.benchmark_rate_pct.toFixed(2)}% + {t.spread_pct.toFixed(2)}% = {t.rate_pct.toFixed(2)}% a year, variable, charged {t.charged}.
          {t.repay_by ? ` Repay by ${dateLong(t.repay_by)}.` : ""} Late rate {t.late_rate_pct.toFixed(2)}%.{t.fees_note ? ` ${t.fees_note}` : ""}
        </p>
      )}
      {d.snapshots.length > 0 && (
        <table className="mt-5 w-full max-w-[72ch] text-sm">
          <thead><tr className="text-left text-xs text-muted"><th className="py-1 font-medium">Broker snapshot</th><th className="py-1 text-right font-medium">Equity</th>
            <th className="py-1 text-right font-medium">Market value</th><th className="py-1 text-right font-medium">Cash</th><th className="py-1 pl-4 font-medium">Money in or out since</th></tr></thead>
          <tbody>{d.snapshots.map((s) => (
            <tr key={s.id} className="border-t border-line">
              <td className="py-1.5">{dateLong(s.date)}</td>
              <td className="num py-1.5 text-right">{m(s.net_liquidation)}</td>
              <td className="num py-1.5 text-right">{m(s.market_value)}</td>
              <td className="num py-1.5 text-right">{s.cash == null ? "worked out" : m(s.cash)}</td>
              <td className="py-1.5 pl-4 text-xs text-faint">{s.flows_known ? "Entered" : "Unknown"}</td>
            </tr>))}</tbody>
        </table>
      )}
      {d.snapshots.length > 1 && <p className="mt-2 max-w-[72ch] text-xs text-faint">Equity between snapshots is not a return: deposits and withdrawals in between are unknown. Add them in Trades to compare.</p>}
    </section>
  );
}
