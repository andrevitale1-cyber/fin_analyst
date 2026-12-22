export type Kind = "m" | "pct" | "x";
export type Reading = { end: string; value: number | null | undefined };
/** `change` is what the reader sees: a percentage, percentage points for margins and yields, or a plain difference when a
 * percentage would mislead. `yearly` is the compound rate (CAGR) for percentages and the average a year for points and
 * turns, over the real time between the two dates, `years`: below one, it is an annualized rate. */
export type Variation = { diff: number; unit: "%" | "pp" | "x" | "value"; change: number; yearly: number | null; years: number; why: "zero" | "crossed" | "season" | null; deeper: boolean };

// Money going out: shown below zero in the table, but a bigger outflow reads as growth.
const SPENT = ["capex", "taxes"];
const DEBTS = ["debt", "debtWithLeases", "netDebt", "netDebtEbitda"], NEUTRAL = [...SPENT, "da", "payout"];

// Fiscal years of 52 or 53 weeks end a few days apart: a span that close to whole years counts as whole.
const yearsBetween = (from: string, to: string) => {
  const years = (Date.parse(to) - Date.parse(from)) / (365.25 * 864e5), whole = Math.round(years);
  return Math.abs(years - whole) < 0.03 ? whole : years;
};

/** How a metric went from the older reading to the newer one; null when either has no value. Single quarters get a yearly
 * rate only a whole number of years apart (1Q to 1Q), or the season of the year would pass for growth. */
export function variation(id: string, kind: Kind, older: Reading, newer: Reading, quarterly = false): Variation | null {
  const v = compare(id, kind, older, newer);
  return v && quarterly && v.yearly != null && !Number.isInteger(v.years) ? { ...v, yearly: null, why: "season" } : v;
}

function compare(id: string, kind: Kind, older: Reading, newer: Reading): Variation | null {
  const a = older.value, b = newer.value;
  if (a == null || b == null || !Number.isFinite(a) || !Number.isFinite(b)) return null;
  const diff = b - a, years = yearsBetween(older.end, newer.end), plain = { diff, change: diff, yearly: null, years, why: null, deeper: false };
  const average = years > 0 ? diff / years : null;
  if (kind === "pct") return { ...plain, yearly: average, unit: "pp" };
  if (id === "netDebtEbitda") return { ...plain, yearly: average, unit: "x" };
  // From zero, or across it, there is no meaningful percentage: the difference stands in.
  if (a === 0) return { ...plain, unit: "value", why: "zero" };
  if (a * b < 0) return { ...plain, unit: "value", why: "crossed" };
  const ratio = b / a, deeper = a < 0 && !SPENT.includes(id);
  return { diff, years, unit: "%", change: (ratio - 1) * 100, yearly: !deeper && ratio > 0 && years > 0 ? (ratio ** (1 / years) - 1) * 100 : null, why: null, deeper };
}

/** Good news, bad news or neither, with debt read the other way, as in the table's own colors. */
export const mood = (id: string, diff: number) => !diff || NEUTRAL.includes(id) ? 0 : Math.sign(diff) * (DEBTS.includes(id) ? -1 : 1);
