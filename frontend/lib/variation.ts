export type Kind = "m" | "pct" | "x";
export type Reading = { end: string; value: number | null | undefined };
/** `change` is what the reader sees: a percentage, percentage points for margins and yields, or a plain difference when a
 * percentage would mislead. `yearly` is the compound rate, for spans longer than a year. */
export type Variation = { diff: number; unit: "%" | "pp" | "x" | "value"; change: number; yearly: number | null; why: "zero" | "crossed" | null; deeper: boolean };

// Money going out: shown below zero in the table, but a bigger outflow reads as growth.
const SPENT = ["capex", "taxes"];
const DEBTS = ["debt", "debtWithLeases", "netDebt", "netDebtEbitda"], NEUTRAL = [...SPENT, "da", "payout"];

/** How a metric went from the older reading to the newer one; null when either has no value. */
export function variation(id: string, kind: Kind, older: Reading, newer: Reading): Variation | null {
  const a = older.value, b = newer.value;
  if (a == null || b == null || !Number.isFinite(a) || !Number.isFinite(b)) return null;
  const diff = b - a, plain = { diff, change: diff, yearly: null, why: null, deeper: false };
  if (kind === "pct") return { ...plain, unit: "pp" };
  if (id === "netDebtEbitda") return { ...plain, unit: "x" };
  // From zero, or across it, there is no meaningful percentage: the difference stands in.
  if (a === 0) return { ...plain, unit: "value", why: "zero" };
  if (a * b < 0) return { ...plain, unit: "value", why: "crossed" };
  const ratio = b / a, years = (Date.parse(newer.end) - Date.parse(older.end)) / (365.25 * 864e5), deeper = a < 0 && !SPENT.includes(id);
  return { diff, unit: "%", change: (ratio - 1) * 100, yearly: !deeper && ratio > 0 && years > 1.1 ? (ratio ** (1 / years) - 1) * 100 : null, why: null, deeper };
}

/** Good news, bad news or neither, with debt read the other way, as in the table's own colors. */
export const mood = (id: string, diff: number) => !diff || NEUTRAL.includes(id) ? 0 : Math.sign(diff) * (DEBTS.includes(id) ? -1 : 1);
