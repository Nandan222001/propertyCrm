import { useEffect, useMemo, useState } from 'react';
import { api, hasSession } from '../api';
import { pageCache } from '../utils/pageCache';

/** "2026-03-02" -> a local Date (null when it is not a date). */
const toDate = (iso) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''));
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : null;
};

/**
 * The application fee + enrollment fee received with applications (step 1 of a booking). Both count as collection,
 * neither is part of any booking's payments, and a cancelled application stops counting. `fees` is
 * `[{ date, amount }]` (for the chart), `total` their sum, with `applicationTotal` and `enrollmentTotal` split out.
 * Offline preview has no applications, so it returns nothing.
 */
export function useEnrollmentFees(project = 'All projects') {
  const [rows, setRows] = useState(() => pageCache.get('enrollment-fees') ?? []);

  useEffect(() => {
    if (!hasSession()) return undefined;
    let alive = true;
    const load = async () => {
      try {
        const all = [];
        for (let page = 1; page <= 50; page += 1) {
          const response = await api.applications.list({ page, page_size: 200 });
          all.push(...(response.data || []));
          if (!response.meta?.has_next) break;
        }
        if (alive) setRows(pageCache.set('enrollment-fees', all));
      } catch { /* keep what we had: the totals simply exclude enrollment until it loads */ }
    };
    load();
    window.addEventListener('erp:applications-changed', load);
    return () => { alive = false; window.removeEventListener('erp:applications-changed', load); };
  }, []);

  return useMemo(() => {
    const live = rows.filter((a) => a.status !== 'CANCELLED' && (project === 'All projects' || a.project_name === project));
    const sum = (key) => live.reduce((t, a) => t + Number(a[key] || 0), 0);
    const applicationTotal = sum('application_fee');
    const enrollmentTotal = sum('enrollment_fee');
    // Both fees are money received: `total` is their sum, `fees` the same by date (for the chart).
    const fees = live
      .map((a) => ({ date: toDate(a.received_on), amount: Number(a.application_fee || 0) + Number(a.enrollment_fee || 0) }))
      .filter((f) => f.date && f.amount > 0);
    const total = applicationTotal + enrollmentTotal;
    // The fees of an allotted application already sit inside its booking's paid amount (`credited`); `uncredited` is the
    // rest (still-open applications), which no booking holds. Add `uncredited` - not `total` - to the bookings' paid.
    const credited = live.reduce((t, a) => t + Number(a.credited_amount || 0), 0);
    return { fees, total, credited, uncredited: Math.max(total - credited, 0), applicationTotal, enrollmentTotal, applications: live.length };
  }, [rows, project]);
}
