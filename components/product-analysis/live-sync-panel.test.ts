// Regression test for a real bug: in a timezone ahead of UTC (e.g. IST),
// toISODate() used to go through Date.toISOString() — which converts to
// UTC first — so picking Oct 2 (local midnight) produced "2026-10-01",
// one day earlier than what was actually clicked. Force a non-UTC
// timezone here so the bug would actually reproduce if it came back;
// this must run before any Date is constructed below.
process.env.TZ = 'Asia/Kolkata';

import { describe, expect, it } from 'vitest';
import { toISODate, fromISODate } from './live-sync-panel';

describe('toISODate', () => {
  it('keeps the exact local calendar day picked, not the UTC day', () => {
    // Local midnight Oct 2 2026 IST — what the Calendar component hands
    // back for a clicked day.
    const picked = new Date(2026, 9, 2);
    expect(toISODate(picked)).toBe('2026-10-02');
  });

  it('does not roll November 19 back to November 18', () => {
    const picked = new Date(2026, 10, 19);
    expect(toISODate(picked)).toBe('2026-11-19');
  });

  it('pads single-digit months and days', () => {
    expect(toISODate(new Date(2026, 0, 5))).toBe('2026-01-05');
  });
});

describe('fromISODate', () => {
  it('parses "YYYY-MM-DD" as a local calendar day, not UTC midnight', () => {
    const d = fromISODate('2026-10-02')!;
    expect(d.getFullYear()).toBe(2026);
    expect(d.getMonth()).toBe(9);
    expect(d.getDate()).toBe(2);
  });

  it('round-trips through toISODate unchanged', () => {
    expect(toISODate(fromISODate('2026-11-19')!)).toBe('2026-11-19');
  });

  it('returns undefined for null/empty input', () => {
    expect(fromISODate(null)).toBeUndefined();
    expect(fromISODate('')).toBeUndefined();
  });
});
