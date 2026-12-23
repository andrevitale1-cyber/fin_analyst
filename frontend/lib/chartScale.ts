const STEPS = [1, 0.5, 0.25, 0.2, 0.1, 0.05, 0.025, 0.02, 0.01];  // of the power of ten above the range

/** A Y axis for columns, from zero: ticks on round numbers, in about as many intervals as asked. The columns keep the
 * height: the axis ends at the tallest one, and goes on to the next tick only when that one is close. */
export function axisScale(nums: number[], intervals: number): { lo: number; hi: number; ticks: number[] } {
  const lo = Math.min(0, ...nums), hi = Math.max(0, ...nums), range = hi - lo;
  if (!range) return { lo: 0, hi: 1, ticks: [0] };
  const above = 10 ** Math.ceil(Math.log10(range));
  const fits = STEPS.map(part => {
    const step = part * above;
    const count = (size: number) => { const next = Math.ceil(size / step - 1e-9); return next * step - size <= range * 0.1 ? next : next - 1; };
    return { step, down: count(-lo), up: count(hi) };
  });
  const off = (f: { down: number; up: number }) => Math.abs(f.down + f.up - intervals);
  const { step, down, up } = fits.reduce((best, f) => off(f) < off(best) ? f : best);
  return { lo: Math.min(lo, -down * step), hi: Math.max(hi, up * step), ticks: Array.from({ length: down + up + 1 }, (_, i) => (i - down) * step) };
}

const SCALES: [number, string, string][] = [[1e12, " tri", "T"], [1e9, " bi", "B"], [1e6, " mi", "M"], [1e3, " mil", "K"]];

/** The ticks as text, all in the scale of the largest and with the decimals the step needs. */
export function tickTexts(ticks: number[], en: boolean, percent = false): string[] {
  const max = Math.max(...ticks.map(Math.abs)), step = ticks.length > 1 ? ticks[1] - ticks[0] : 1;
  const [by, pt, name] = (!percent && SCALES.find(([size]) => size === 1e3 ? max >= 1e4 && step % size === 0 : max >= size * 0.9999)) || [1, "", ""];  // 7.500, not 7,5 mil
  let digits = 0;
  while (digits < 20 && Math.abs(Number((step / by).toFixed(digits)) * by / step - 1) > 1e-6) digits++;
  const number = new Intl.NumberFormat(en ? "en-US" : "pt-BR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return ticks.map(t => t ? number.format(t / by) + (percent ? "%" : en ? name : pt) : percent ? "0%" : "0");
}
