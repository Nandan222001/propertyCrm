import React from 'react';
import { fmtINR } from '../../utils';

const money = (v) => `₹${fmtINR(Math.round(Number(v) * 100) / 100)}`;
const dateLabel = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });

/**
 * What a payment scheme works out to on a plot, laid out the way a brochure does:
 * the price, what is paid at booking, the discount, and the dated instalments.
 */
export function PlanBreakdown({ quote }) {
  if (!quote) return null;
  const lines = quote.schedule || [];
  return (
    <div className="plan-breakdown">
      <dl className="plan-summary">
        <div><dt>Plot price{Number(quote.premium_amount) > 0 ? ' (base)' : ''}</dt><dd>{money(quote.base_price ?? quote.price)}</dd></div>
        {Number(quote.allotment_amount) > 0 && <div><dt>Allotment (paid at booking)</dt><dd>{money(quote.allotment_amount)}</dd></div>}
        {Number(quote.fees_considered) > 0 && <div><dt>Application + enrollment fee (paid earlier)</dt><dd>− {money(quote.fees_considered)}</dd></div>}
        <div><dt>Balance to pay{Number(quote.fees_considered) > 0 ? ' (after the fees)' : ''}</dt><dd>{money(Math.max(Number(quote.balance) - Number(quote.fees_considered || 0), 0))}</dd></div>
        {Number(quote.discount_percent) > 0 && quote.discount_base != null && (
          <div><dt>Discount applies on</dt><dd>{money(quote.discount_base)}</dd></div>
        )}
        {Number(quote.discount_amount) > 0 && <div className="good"><dt>Discount ({Number(quote.discount_percent)}% of {Number(quote.fees_considered) > 0 ? 'the balance after the allotment and fees' : 'the balance after the allotment'})</dt><dd>− {money(quote.discount_amount)}</dd></div>}
        {Number(quote.premium_amount) > 0 && <div><dt>Premium charges (included in the total)</dt><dd>+ {money(quote.premium_amount)}</dd></div>}
        <div className="total"><dt>Total payable</dt><dd>{money(quote.total_payable)}</dd></div>
      </dl>
      <p className="muted-text plan-count">Complete payment schedule · {lines.length} payments</p>
      <div className="table-scroll plan-schedule-scroll">
        <table className="data-table plan-schedule">
          <thead><tr><th>#</th><th>PAYMENT</th><th>DUE</th><th>AMOUNT</th></tr></thead>
          <tbody>
            {lines.map((line) => (
              <tr key={line.sequence}><td>{line.sequence}</td><td>{line.label}</td><td>{dateLabel(line.due_date)}</td><td><b>{money(line.amount)}</b></td></tr>
            ))}
          </tbody>
          <tfoot>
            <tr><td colSpan={3}><b>Total payable</b></td><td><b>{money(quote.total_payable)}</b></td></tr>
          </tfoot>
        </table>
      </div>
    </div>
  );
}
