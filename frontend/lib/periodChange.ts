export type Value = number | null | undefined;
export const known = (v: Value): v is number => v != null && Number.isFinite(v);

/** How a number moved since an earlier period: in points when it is already a percentage, in percent otherwise. From
 * zero or a loss, or into a loss, a percentage would mislead, so there is none. */
export function change(now: Value, before: Value, points: boolean): number | null {
  if (!known(now) || !known(before)) return null;
  return points ? now - before : before > 0 && now >= 0 ? (now / before - 1) * 100 : null;
}

/** Why there is no percentage: a loss now, a loss before that is over, or a number that is missing. */
export type Gap = "loss" | "turned" | "none";
export const gap = (now: Value, before: Value): Gap => !known(now) || !known(before) || before === 0 && now >= 0 ? "none" : now < 0 ? "loss" : "turned";

export type Row = { end: string; ttm?: boolean };
const DAYS = { yoy: [350, 380], qoq: [70, 125] };  // retailers close quarters of 12 and 16 weeks

/** The row of the same period a year before, or of the quarter before. The last twelve months have neither. */
export function earlier<T extends Row>(rows: T[], row: T, back: "yoy" | "qoq"): T | undefined {
  const [min, max] = DAYS[back];
  return row.ttm ? undefined : rows.find(r => { const gap = (Date.parse(row.end) - Date.parse(r.end)) / 864e5; return !r.ttm && gap >= min && gap <= max; });
}

type Compared<K extends string> = Partial<Record<K, Value>> & { yearAgo?: Partial<Record<K, Value>>; newBasis?: string[] };

/** The number of a year before to compare with: the one this period's own filing states, when the company restated that
 * year (it sold a business, or changed how it accounts), or the one that year was filed with. None when the filing
 * changed basis and no filing gives that year on it, which comes as a null: the two don't compare. */
export function yearBefore<K extends string>(row: Compared<K>, before: Partial<Record<K, Value>> | undefined, id: K): Value {
  const own = row.yearAgo?.[id];
  return before && own === null ? null : before && known(own) ? own : before?.[id];
}

/** Whether a quarter is on another basis than the one before it: its filing restates the year before, or says that it
 * doesn't compare, by more than 3% (a point, for a percentage), and the filing of the quarter before didn't. The server
 * says so itself (newBasis) where the plan doesn't show the year before. */
export function newBasis<K extends string>(rows: (Row & Compared<K>)[], row: Row & Compared<K>, id: K, points = false): boolean {
  const moved = (r: Row & Compared<K>) => {
    if (r.newBasis) return r.newBasis.includes(id);
    const own = r.yearAgo?.[id], filed = earlier(rows, r, "yoy")?.[id];
    return own === null || known(own) && known(filed) && Math.abs(own - filed) > (points ? 1 : 0.03 * Math.max(Math.abs(own), Math.abs(filed)));
  };
  const before = earlier(rows, row, "qoq");
  return !!before && moved(row) && !moved(before);
}

/** Whether that choice moves the change by more than a point, so the chart says what it compares with. */
export function restated(now: Value, used: Value, filed: Value, points: boolean): boolean {
  if (used === filed) return false;
  const a = change(now, used, points), b = change(now, filed, points);
  return a !== null && (b === null || Math.abs(a - b) > 1);
}

/** Where a chart begins: at its first period with one of the year before to compare with, so the YoY line runs along
 * every column. The periods before it are only what it is compared with. When fewer than four would be left, it begins
 * at the first number instead. */
export function firstShown(values: Value[], compared: boolean[]): number {
  const from = compared.indexOf(true);
  return from >= 0 && values.length - from >= 4 ? from : Math.max(0, values.findIndex(known));
}

/** The rows with an empty one for every period missing between two of them, so a gap shows instead of closing. */
export function everyPeriod<T extends Row & { fiscalYear?: number; fiscalQuarter?: number }>(rows: T[], quarterly: boolean): (T | Row & { fiscalYear?: number; fiscalQuarter?: number; gap: true })[] {
  const length = quarterly ? 365.25 / 4 : 365.25;
  return rows.flatMap((row, i) => {
    const before = rows[i - 1], start = before ? Date.parse(before.end) : 0, gap = before ? (Date.parse(row.end) - start) / 864e5 : 0;
    // A retailer's longest quarter has 17 weeks, and a year that changes its last month is not a missing one.
    const missing = gap > (quarterly ? 125 : 550) ? Math.round(gap / length) - 1 : 0;
    return [...Array.from({ length: missing }, (_, k) => {
      const end = new Date(start + (k + 1) * gap / (missing + 1) * 864e5).toISOString().slice(0, 10), { fiscalYear: year, fiscalQuarter: quarter } = before;
      const at = year && quarter ? year * 4 + quarter + k : 0;  // the quarters go on counting from the row before
      return { end, gap: true as const, ...(quarterly && at ? { fiscalYear: Math.floor(at / 4), fiscalQuarter: at % 4 + 1 } : {}) };
    }), row];
  });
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
