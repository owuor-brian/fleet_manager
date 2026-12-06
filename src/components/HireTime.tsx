import { formatDuration, summariseHire, type HireTimeSummary } from '../lib/hireTime';
import type { HireSummary } from '../lib/types';

export function summarise(h: HireSummary, now: Date): HireTimeSummary {
  return summariseHire(
    {
      startAt: new Date(h.start_at),
      dailyRateMinor: h.daily_rate_minor,
      totalPaidMinor: h.total_paid_minor,
      graceMinutes: h.grace_minutes,
      returnedAt: h.returned_at ? new Date(h.returned_at) : null,
      daysCharged: h.days_charged,
    },
    now,
  );
}

/** One-line description of where the hire stands right now (FR-T5). */
export function TimeLeft({ s }: { s: HireTimeSummary }) {
  switch (s.state) {
    case 'active':
      return <span className="num">{formatDuration(s.msToPaidUntil)} left</span>;
    case 'due_back':
      return <span className="num text-amber-700">Due back, {formatDuration(s.graceMsLeft)} of grace left</span>;
    case 'overdue':
      return <span className="num text-red-700">Overdue by {formatDuration(-s.msToPaidUntil)}</span>;
    case 'returned':
      return <span>Returned</span>;
  }
}
