"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { axisScale, tickTexts } from "../lib/chartScale";
import { known } from "../lib/periodChange";

export type ChangeLine = { name: string; color: string; dashed?: boolean; values: (number | null)[]; digits: number; points: boolean;
  gaps: (string | null)[] };  // what stands on the line, in words, where a percentage would mislead or a number is missing
type Props = {
  label: string; labels: string[]; values: (number | null)[]; color: string; en: boolean;
  full: string[]; short: string[];  // each value as text: with its unit, and just the digits for narrow columns
  units: string;  // what those digits are in, said under the chart when they stand alone
  percent: boolean;  // the values are percentages, so the axis says so
  tagged: boolean; changes: ChangeLine[]; at: number | null; onPick: (at: number | null) => void;
  tall?: boolean;  // fills the box it is in, instead of a card's fixed height
};

const AXIS = 20;
const ems = (text: string) => [...text].reduce((w, c) => w + (/[.,\s]/.test(c) ? 0.3 : /[%mM]/.test(c) ? 0.9 : 0.62), 0);  // in ems
// On a line, a number goes below a point its neighbors are above, where the line isn't.
const dips = (vs: (number | null)[], i: number) => { const near = [vs[i - 1], vs[i + 1]].filter(known); return near.length > 0 && near.reduce((a, b) => a + b, 0) / near.length > (vs[i] as number); };
const crisp = (y: number) => Math.round(y - 0.5) + 0.5;  // a 1px line on whole pixels
const halo = { paintOrder: "stroke", stroke: "#fff", strokeWidth: 3, strokeLinejoin: "round" } as const;

export const LineKey = ({ color, dashed }: { color: string; dashed?: boolean }) => <svg width="16" height="8" aria-hidden="true" className="shrink-0"><line x1="0" x2="16" y1="4" y2="4" stroke={color} strokeWidth="2" strokeDasharray={dashed ? "4 3" : undefined} /></svg>;

/** Columns by period, from zero, so a height reads as a size. The changes from a year or a quarter before are lines in
 * a strip of their own above them: a second scale over the columns would suggest crossings that mean nothing. A finger
 * or the pointer picks a period and the card around it shows the reading, so nothing covers the drawing. The dotted
 * lines are the columns' scale and stay under the strip, where only zero is marked. */
export default function PeriodChart({ label, labels, values, color, en, full, short, units, percent, tagged, changes, at, onPick, tall }: Props) {
  const box = useRef<HTMLDivElement>(null), [area, setArea] = useState({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const read = () => setArea({ w: el.clientWidth, h: el.clientHeight });
    read();
    const watch = new ResizeObserver(read);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  // A touch keeps its reading until one lands outside the chart.
  const picked = at != null, clear = useRef(onPick);
  useEffect(() => { clear.current = onPick; }, [onPick]);
  useEffect(() => {
    if (!picked) return;
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) clear.current(null); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [picked]);
  const n = labels.length, { w, h } = area;
  const strip = changes.length ? (tall ? Math.max(76, (h - AXIS) * 0.34) : 80) : 0, base = h - AXIS;
  const { lo, hi, ticks } = axisScale(values.filter(known), Math.max(2, Math.min(5, Math.round((base - strip) / 38))));
  const moves = changes.flatMap(c => c.values.filter(known));
  let from = Math.min(...moves), to = Math.max(...moves);
  const least = Math.max(1, Math.max(Math.abs(from), Math.abs(to)) * 0.2);  // 20.5% to 20.1% is not a fall
  if (to - from < least) { const mid = (from + to) / 2; from = mid - least / 2; to = mid + least / 2; }
  // The numbers of both scales share a gutter as wide as the widest of them, and the columns get the rest.
  const marks = tickTexts(ticks, en, percent), still = from < 0 && to > 0 ? (changes[0].points ? (en ? "0 pp" : "0 p.p.") : "0%") : "", small = tall ? 11 : 10;
  const left = Math.ceil(Math.max(...[...marks, still].map(ems)) * small * 1.05) + 6;
  const step = (w - left) / Math.max(n, 1), x = (i: number) => left + (i + 0.5) * step;
  const size = tall && step >= 56 ? 12.5 : 10, width = (text: string) => ems(text) * size, widest = (texts: string[]) => Math.max(0, ...texts.map(width));

  // Values lie flat where they fit the column, with the unit if there is room for it, and stand upright where they don't.
  const texts = widest(full) <= step - 3 ? full : short, upright = widest(texts) > step - 2;
  const room = tagged ? (upright ? widest(texts) + 9 : size + 5) : 6;
  const top = strip + room, bottom = base - (lo < 0 && tagged ? room : 1);
  const y = (v: number) => top + (hi - v) / (hi - lo) * (bottom - top);

  const cy = (v: number) => size + 7 + (to - v) / (to - from) * (strip - 2 * (size + 7));
  const locale = en ? "en-US" : "pt-BR";
  const say = (c: ChangeLine, v: number | null, points: string) => !known(v) ? "" : `${new Intl.NumberFormat(locale, { signDisplay: "exceptZero", minimumFractionDigits: c.digits, maximumFractionDigits: c.digits }).format(v)}${c.points ? points : "%"}`;
  const moved = (points: string) => changes.map(c => c.values.map((v, i) => known(v) ? say(c, v, points) : c.gaps[i] ?? ""));
  // Text at either end stays inside the drawing, and clear of the gutter unless it is below it.
  const within = (i: number, text: string, em = size, start = left) => Math.max(start + ems(text) * em / 2, Math.min(w - ems(text) * em / 2, x(i)));
  // Every change carries its unit. Where they don't all fit side by side, the newest, the highest and the lowest keep
  // their numbers first, then the others from the newest back; the way of writing them that keeps the most wins.
  const spelled = moved(en ? " pp" : " p.p."), tight = moved("pp"), where = (v: number) => changes.map(c => c.values.indexOf(v)).find(i => i >= 0) ?? -1;
  const order = [...new Set([...labels.map((_, i) => i).filter(i => changes.some(c => c.gaps[i] && !known(c.values[i]))), Math.max(...changes.map(c => c.values.findLastIndex(known))), where(Math.max(...moves)), where(Math.min(...moves)), ...labels.map((_, i) => n - 1 - i)])];
  const { said, font, kept } = ([[spelled, size], [spelled, size - 1], [tight, size], [tight, size - 1]] as [string[][], number][]).map(([said, font]) => {
    const kept = new Map<number, [number, number]>();  // each period's number, from its left to its right
    for (const i of order) {
      const text = said.map(t => t[i] ?? "").reduce((a, b) => ems(b) > ems(a) ? b : a, ""), middle = within(i, text, font), half = ems(text) * font / 2;
      if (text && [...kept.values()].every(([l, r]) => middle - half > r + 1 || middle + half < l - 1)) kept.set(i, [middle - half, middle + half]);
    }
    return { said, font, kept };
  }).reduce((best, form) => form.kept.size > best.kept.size ? form : best);

  const runs = (vs: (number | null)[], scale: (v: number) => number) => vs.reduce<string[][]>((acc, v, i) => {
    if (known(v)) acc[acc.length - 1].push(`${x(i).toFixed(1)},${scale(v).toFixed(1)}`);
    else if (acc[acc.length - 1].length) acc.push([]);
    return acc;
  }, [[]]).filter(r => r.length > 1);
  // Where the line has no number it goes on in dots, straight to the next one, so it isn't cut and claims no height there.
  const level = (vs: (number | null)[], i: number) => {
    const before = vs.findLastIndex((v, j) => j <= i && known(v)), after = vs.findIndex((v, j) => j >= i && known(v)), a = vs[before] ?? vs[after]!, b = vs[after] ?? a;
    return cy(a) + (before >= 0 && after > before ? (cy(b) - cy(a)) * (i - before) / (after - before) : 0);
  };
  const spot = (c: ChangeLine | undefined, i: number) => c && (known(c.values[i]) ? cy(c.values[i]!) : c.gaps[i] ? level(c.values, i) : undefined);
  // Two lines: what belongs to the lower one goes below it, and what belongs to the upper one above.
  const under = (k: number, i: number) => { const mine = spot(changes[k], i)!, other = spot(changes[1 - k], i); return other == null ? null : mine > other || (mine === other && k === 1); };
  const bridges = (c: ChangeLine) => labels.flatMap((_, i) => i && (known(c.values[i]) || c.gaps[i]) && (known(c.values[i - 1]) || c.gaps[i - 1]) && !(known(c.values[i]) && known(c.values[i - 1])) ? [i] : []);
  const pick = (e: React.PointerEvent) => {
    const r = box.current?.getBoundingClientRect();
    if (r && n) onPick(Math.max(0, Math.min(n - 1, Math.floor((e.clientX - r.left - left) / step))));
  };
  const skip = Math.max(1, Math.ceil((Math.max(...labels.map(ems)) * 12 + 5) / step));
  const muted = (i: number) => at != null && at !== i;

  return <>
    <div ref={box} role="img" aria-label={label} className={`relative select-none ${tall ? "mt-4 min-h-[180px] flex-1 touch-none" : "mt-3 touch-pan-y"}`} style={tall ? undefined : { height: 150 + AXIS + (changes.length ? 80 : 0) + (tagged && upright ? 20 : 0) }}
      onPointerDown={pick} onPointerMove={pick} onPointerCancel={() => onPick(null)} onPointerLeave={e => { if (e.pointerType === "mouse") onPick(null); }}>
      {w > 0 && <svg width={w} height={h} className="absolute inset-0 tabular-nums" aria-hidden="true" fontSize={size} fontWeight={500}>
        {ticks.map((t, i) => <g key={i}>
          <line x1={left} x2={w} y1={crisp(y(t))} y2={crisp(y(t))} stroke={t ? "#dcdce5" : "#d0d0d8"} strokeDasharray={t ? "2 3" : undefined} />
          <text x={left - 6} y={y(t) + 3.5} textAnchor="end" fontSize={small} fontWeight={400} fill="#70707d">{marks[i]}</text>
        </g>)}
        {still && <><line x1={left} x2={w} y1={crisp(cy(0))} y2={crisp(cy(0))} stroke="#e4e4ea" /><text x={left - 6} y={cy(0) + 3.5} textAnchor="end" fontSize={small} fontWeight={400} fill="#70707d">{still}</text></>}
        {at != null && <line x1={x(at)} x2={x(at)} y1={0} y2={base} stroke="#c4c4cc" />}
        {/* On white, so no line shows through a faded column. */}
        {values.map((v, i) => { if (!known(v)) return null;
          const bar = { x: x(i) - step * 0.31, width: step * 0.62, y: Math.min(y(0), y(v)), height: Math.max(Math.abs(y(0) - y(v)), 0.8), rx: Math.min(2, step * 0.1) };
          return <g key={i}><rect {...bar} fill="#fff" /><rect {...bar} fill={color} opacity={muted(i) ? 0.45 : 0.9} /></g>; })}
        {values.map((v, i) => !known(v) && <text key={i} x={x(i)} y={y(0) - 5} textAnchor="middle" fill="#70707d" style={halo}>{en ? "n/a" : "n/d"}</text>)}
        {tagged && values.map((v, i) => { if (!known(v)) return null;
          const under = v < 0, edge = y(v) + (under ? 4 : -4);
          return upright ? <text key={i} transform={`translate(${x(i) + 3.5} ${edge}) rotate(-90)`} textAnchor={under ? "end" : "start"} fill="#4a4a57" opacity={muted(i) ? 0.5 : 1} style={halo}>{texts[i]}</text>
            : <text key={i} x={within(i, texts[i])} y={under ? edge + size - 3 : edge} textAnchor="middle" fill="#4a4a57" opacity={muted(i) ? 0.5 : 1} style={halo}>{texts[i]}</text>; })}
        {changes.map((c, k) => <g key={c.name}>
          {runs(c.values, cy).map((run, j) => <polyline key={j} points={run.join(" ")} fill="none" stroke={c.color} strokeWidth={2} strokeLinejoin="round" strokeDasharray={c.dashed ? "4 3" : undefined} />)}
          {bridges(c).map(i => <line key={`gap-${i}`} x1={x(i - 1)} y1={level(c.values, i - 1)} x2={x(i)} y2={level(c.values, i)} stroke={c.color} strokeWidth={2} strokeLinecap="round" strokeDasharray="0.1 5" opacity={0.6} />)}
          {/* The word sits on the dots where it fits between the two points, and under them where it doesn't; said once for both lines. */}
          {c.values.map((v, i) => !known(v) && c.gaps[i] && kept.has(i) && !(k && !known(changes[0].values[i]) && changes[0].gaps[i] === c.gaps[i]) && <text key={`word-${i}`} x={within(i, said[k][i], font)} y={level(c.values, i) + (under(k, i) == null ? (ems(said[k][i]) * font < 2 * step - 16 ? 3.5 : size + 5) : under(k, i) ? size + 5 : -7)} textAnchor="middle" fontSize={font} fill="#70707d" style={{ ...halo, strokeWidth: 5 }}>{said[k][i]}</text>)}
          {c.values.map((v, i) => known(v) && <circle key={i} cx={x(i)} cy={cy(v)} r={at === i ? 4.5 : 3} fill={c.color} stroke="#fff" strokeWidth={1.5} />)}
        </g>)}
        {/* The numbers come after both lines, so neither line crosses them. */}
        {changes.map((c, k) => c.values.map((v, i) => { if (!known(v) || !kept.has(i)) return null;
            const below = under(k, i) ?? dips(c.values, i);
            return <text key={`${k}-${i}`} x={within(i, said[k][i], font)} y={cy(v) + (below ? size + 5 : -7)} textAnchor="middle" fontSize={font} fill="#4a4a57" style={halo}>{said[k][i]}</text>; }))}
        {labels.map((l, i) => (n - 1 - i) % skip === 0 && <text key={i} x={within(i, l, 12, 0)} y={h - 4} textAnchor="middle" fontSize={11} fontWeight={400} fill="#70707d">{l}</text>)}
      </svg>}
    </div>
    {(changes.length > 0 || (tagged && texts === short && units)) && <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-[#70707d]">
      {changes.map(c => <span key={c.name} className="inline-flex items-center gap-1.5"><LineKey color={c.color} dashed={c.dashed} />{c.name} ({c.points ? (en ? "pp" : "p.p.") : "%"})</span>)}
      {tagged && texts === short && units && <span>{en ? "Values in" : "Valores em"} {units}</span>}</p>}
    <div className="sr-only"><table><caption>{label}</caption><thead><tr><th>{en ? "Period" : "Período"}</th><th>{label}</th>{changes.map(c => <th key={c.name}>{c.name}</th>)}</tr></thead>
      <tbody>{labels.map((l, i) => <tr key={i}><td>{l}</td><td>{full[i]}</td>{changes.map((c, k) => <td key={c.name}>{spelled[k][i] || "—"}</td>)}</tr>)}</tbody></table></div>
  </>;
}
