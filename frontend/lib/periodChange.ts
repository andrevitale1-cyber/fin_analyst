export type Value = number | null | undefined;
export const known = (v: Value): v is number => v != null && Number.isFinite(v);

/** How a number moved since an earlier period: in points when it is already a percentage, in percent otherwise. From
 * zero or a loss, or into a loss, a percentage would mislead, so there is none. */
export function change(now: Value, before: Value, points: boolean): number | null {
  if (!known(now) || !known(before)) return null;
  return points ? now - before : before > 0 && now >= 0 ? (now / before - 1) * 100 : null;
}

export type Row = { end: string; ttm?: boolean };
const DAYS = { yoy: [350, 380], qoq: [70, 125] };  // retailers close quarters of 12 and 16 weeks

/** The row of the same period a year before, or of the quarter before. The last twelve months have neither. */
export function earlier<T extends Row>(rows: T[], row: T, back: "yoy" | "qoq"): T | undefined {
  const [min, max] = DAYS[back];
  return row.ttm ? undefined : rows.find(r => { const gap = (Date.parse(row.end) - Date.parse(r.end)) / 864e5; return !r.ttm && gap >= min && gap <= max; });
}

/** Weeks in the shortest and the longest quarter, when they differ enough to move a quarter on quarter change. */
export function unevenQuarters(rows: Row[]): [number, number] | null {
  const weeks = rows.flatMap(r => { const b = earlier(rows, r, "qoq"); return b ? [Math.round((Date.parse(r.end) - Date.parse(b.end)) / 6048e5)] : []; });
  const min = Math.min(...weeks), max = Math.max(...weeks);
  return weeks.length && max - min >= 2 ? [min, max] : null;
}

const SCALES: [number, string, string][] = [[1e12, "trilhões", "trillions"], [1e9, "bilhões", "billions"], [1e6, "milhões", "millions"], [1e3, "milhares", "thousands"]];

/** The values of one chart in a common scale, short enough to sit on narrow columns, and the name of that scale. No
 * more decimals than the numbers have: 2.5 billion stays 2.5. */
export function shortValues(values: Value[], en: boolean): { texts: string[]; scale: string } {
  const max = Math.max(0, ...values.filter(known).map(Math.abs));
  const [by, pt, name] = SCALES.find(([size]) => max >= (size === 1e3 ? 1e5 : size)) ?? [1, "", ""];
  const cap = by === 1 || max / by < 10 ? 2 : max / by < 100 ? 1 : 0;
  const digits = [0, 1, 2].find(d => d >= cap || values.every(v => !known(v) || Math.abs(Number((v / by).toFixed(d)) - v / by) < 1e-9))!;
  const locale = en ? "en-US" : "pt-BR";
  return { texts: values.map(v => known(v) ? new Intl.NumberFormat(locale, { minimumFractionDigits: digits, maximumFractionDigits: v && Math.abs(v / by) < 1 ? 2 : digits }).format(v / by) : ""), scale: en ? name : pt };
}
