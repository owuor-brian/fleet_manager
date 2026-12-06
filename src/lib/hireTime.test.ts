import { describe, expect, test } from 'vitest';
import { daysChargedAt, formatDuration, HOUR_MS, summariseHire } from './hireTime';

const start = new Date('2026-12-01T06:00:00Z'); // 09:00 Nairobi
const at = (h: number, m = 0) => new Date(start.getTime() + h * HOUR_MS + m * 60_000);
const RATE = 400_000;

describe('daysChargedAt (grace at final return only)', () => {
  test.each([
    [0, 30, 1],
    [23, 0, 1],
    [24, 0, 1],
    [25, 59, 1],
    [26, 0, 2], // exactly at paid_until + grace: Overdue, so charged
    [26, 1, 2],
    [49, 59, 2],
    [50, 1, 3],
  ])('%i h %i m -> %i day(s)', (h, m, days) => {
    expect(daysChargedAt(start, at(h, m), 120)).toBe(days);
  });
});

describe('summariseHire', () => {
  const base = { startAt: start, dailyRateMinor: RATE, graceMinutes: 120 };

  test('active with credit', () => {
    const s = summariseHire({ ...base, totalPaidMinor: 600_000 }, at(5));
    expect(s.state).toBe('active');
    expect(s.paidDays).toBe(1);
    expect(s.creditMinor).toBe(200_000);
    expect(s.paidUntil).toEqual(at(24));
    expect(formatDuration(s.msToPaidUntil)).toBe('19 h 0 m');
  });

  test('due back shows grace left and no extra charge yet', () => {
    const s = summariseHire({ ...base, totalPaidMinor: RATE }, at(24, 40));
    expect(s.state).toBe('due_back');
    expect(formatDuration(s.graceMsLeft)).toBe('1 h 20 m');
    expect(s.balanceMinor).toBe(0);
  });

  test('overdue owes the next day, counted from paid_until', () => {
    const s = summariseHire({ ...base, totalPaidMinor: RATE }, at(26, 30));
    expect(s.state).toBe('overdue');
    expect(s.balanceMinor).toBe(RATE);
    expect(formatDuration(s.msToPaidUntil)).toBe('−2 h 30 m');
  });

  test('paying a 2nd day while due back gives 24-48 h, not 26-50 h', () => {
    const s = summariseHire({ ...base, totalPaidMinor: 2 * RATE }, at(25));
    expect(s.paidUntil).toEqual(at(48));
    expect(s.state).toBe('active');
  });

  test('returned uses the recorded days charged', () => {
    const s = summariseHire({ ...base, totalPaidMinor: 3 * RATE, returnedAt: at(30), daysCharged: 2 }, at(100));
    expect(s.state).toBe('returned');
    expect(s.balanceMinor).toBe(-RATE);
  });

  test('no payment yet is due back immediately', () => {
    expect(summariseHire({ ...base, totalPaidMinor: 0 }, at(0, 5)).state).toBe('due_back');
  });
});

test('formatDuration', () => {
  expect(formatDuration(2 * 24 * HOUR_MS + 5 * HOUR_MS + 59 * 60_000)).toBe('2 d 5 h');
  expect(formatDuration(12 * 60_000)).toBe('12 m');
  expect(formatDuration(-25 * HOUR_MS)).toBe('−1 d 1 h');
});
