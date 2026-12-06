// Rental time rules (FR-T1 to FR-T6). Mirrors public.days_charged_at,
// public.paid_days and the state column of public.hire_summary.
// The database is the source of truth; this copy drives the live countdown.

export const HOUR_MS = 60 * 60 * 1000;
export const DAY_MS = 24 * HOUR_MS;

export type HireState = 'active' | 'due_back' | 'overdue' | 'returned';

export interface HireTimeInput {
  startAt: Date;
  dailyRateMinor: number;
  totalPaidMinor: number;
  graceMinutes: number;
  returnedAt?: Date | null;
  daysCharged?: number | null;
}

export interface HireTimeSummary {
  paidDays: number;
  paidUntil: Date;
  creditMinor: number;
  state: HireState;
  /** Positive while paid time remains, negative once it has run out. */
  msToPaidUntil: number;
  /** Grace left while Due back; 0 otherwise. */
  graceMsLeft: number;
  daysChargedSoFar: number;
  /** Returned: positive = client owes, negative = credit due back.
   *  Open: what is owed if the vehicle is returned now. */
  balanceMinor: number;
}

export function paidDays(totalPaidMinor: number, dailyRateMinor: number): number {
  if (dailyRateMinor <= 0) throw new Error('Daily rate must be positive');
  return Math.floor(Math.max(totalPaidMinor, 0) / dailyRateMinor);
}

export function paidUntil(startAt: Date, days: number): Date {
  return new Date(startAt.getTime() + days * DAY_MS);
}

/** Days charged at final return. The grace is subtracted once, here only. */
export function daysChargedAt(startAt: Date, returnedAt: Date, graceMinutes: number): number {
  const elapsed = returnedAt.getTime() - startAt.getTime() - graceMinutes * 60_000;
  return Math.max(1, Math.floor(elapsed / DAY_MS) + 1);
}

export function hireState(
  paidUntilAt: Date,
  graceMinutes: number,
  now: Date,
  returnedAt?: Date | null,
): HireState {
  if (returnedAt) return 'returned';
  const t = now.getTime();
  if (t < paidUntilAt.getTime()) return 'active';
  if (t < paidUntilAt.getTime() + graceMinutes * 60_000) return 'due_back';
  return 'overdue';
}

export function summariseHire(input: HireTimeInput, now: Date = new Date()): HireTimeSummary {
  const days = paidDays(input.totalPaidMinor, input.dailyRateMinor);
  const until = paidUntil(input.startAt, days);
  const state = hireState(until, input.graceMinutes, now, input.returnedAt);
  const charged =
    input.daysCharged ?? daysChargedAt(input.startAt, input.returnedAt ?? now, input.graceMinutes);
  const msToPaidUntil = until.getTime() - now.getTime();
  return {
    paidDays: days,
    paidUntil: until,
    creditMinor: Math.max(input.totalPaidMinor, 0) - days * input.dailyRateMinor,
    state,
    msToPaidUntil,
    graceMsLeft: state === 'due_back' ? input.graceMinutes * 60_000 + msToPaidUntil : 0,
    daysChargedSoFar: charged,
    balanceMinor: charged * input.dailyRateMinor - input.totalPaidMinor,
  };
}

/** "2 d 5 h", "5 h 20 m", "12 m"; negative values get a leading minus. */
export function formatDuration(ms: number): string {
  const sign = ms < 0 ? '−' : '';
  let mins = Math.floor(Math.abs(ms) / 60_000);
  const d = Math.floor(mins / 1440);
  mins -= d * 1440;
  const h = Math.floor(mins / 60);
  const m = mins - h * 60;
  if (d > 0) return `${sign}${d} d ${h} h`;
  if (h > 0) return `${sign}${h} h ${m} m`;
  return `${sign}${m} m`;
}

export const STATE_LABEL: Record<HireState, string> = {
  active: 'Active',
  due_back: 'Due back',
  overdue: 'Overdue',
  returned: 'Returned',
};
