"use client";

import { useEffect, useRef, useState } from "react";

export type ChartPoint = { time: string; value: number | null; current?: boolean };
export type ChartSeries = { points: ChartPoint[]; color: string; name: string; format: (v: number | null) => string; tag?: (v: number | null) => string; kind: "line" | "bar" };

const date = (t: string) => t.slice(5, 7) === "12" ? t.slice(0, 4) : `${t.slice(5, 7)}/${t.slice(0, 4)}`;

/** Yearly history as a line or as columns. Columns carry their values; on the line, a finger or the pointer over
 * the chart shows the year and the value of the point beneath it. With two series each gets its own scale.
 * With labels (small charts by quarter) they name each point, columns carry their values only up to four and a line
 * gets its highest and lowest values beside it, so a small move doesn't read as a big one. A tall one fills the flex
 * column it is in. */
export default function HistoryChart({ series, mean, median, label, labels, en, tall }: { series: ChartSeries[]; mean?: number | null; median?: number | null; label: string; labels?: string[]; en: boolean; tall?: boolean }) {
  const box = useRef<HTMLDivElement>(null), [at, setAt] = useState<number | null>(null), [{ width, height }, setSize] = useState({ width: 330, height: 150 });
  useEffect(() => {
    if (!box.current) return;
    const seen = new ResizeObserver(([e]) => setSize({ width: e.contentRect.width || 330, height: e.contentRect.height || 150 }));
    seen.observe(box.current);
    return () => seen.disconnect();
  }, []);
  const times = series[0]?.points.map(p => p.time) ?? [], n = times.length;
  // The last point can be today's value rather than a year end: it reads as today.
  const when = (i: number) => labels?.[i] ?? (series[0]?.points[i]?.current ? (en ? "Today" : "Hoje") : date(times[i]));
  const H = tall ? height : 150, px = tall && width > 480 ? 12 : 10, top = series.some(s => s.kind === "bar") ? 18 : 8, bottom = series.some(s => s.kind === "bar" && s.points.some(p => (p.value ?? 0) < 0)) ? 14 : 4, inner = H - top - bottom;
  // Each series keeps zero in view when it has columns, so a bar's height reads as its size.
  const scales = series.map(s => {
    const vs = s.points.map(p => p.value).filter((v): v is number => v != null && Number.isFinite(v));
    let lo = vs.length ? Math.min(...vs) : 0, hi = vs.length ? Math.max(...vs) : 1;
    if (s.kind === "bar") { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    if (hi === lo) { hi += 1; lo -= s.kind === "bar" ? 0 : 1; }
    return Object.assign((v: number) => top + (hi - v) / (hi - lo) * inner, { lo, hi, empty: vs.length === 0 });
  });
  const dual = series.length > 1;
  // A line breaks where a year has no value, so a missing year is never drawn as if it had one.
  const runs = (points: ChartPoint[], k: number) => points.reduce<string[][]>((acc, p, i) => {
    if (p.value == null || !Number.isFinite(p.value)) { if (acc[acc.length - 1].length) acc.push([]); return acc; }
    acc[acc.length - 1].push(`${x(i).toFixed(2)},${scales[k](p.value).toFixed(2)}`);
    return acc;
  }, [[]]).filter(r => r.length);
  const x = (i: number) => n <= 1 ? 50 : (i + 0.5) / n * 100;
  const pick = (clientX: number) => {
    const r = box.current?.getBoundingClientRect();
    if (!r || !n) return;
    setAt(Math.max(0, Math.min(n - 1, Math.floor((clientX - r.left) / r.width * n))));
  };
  // Texts wider than a column show on every second one, or third, counting back from the newest, so they never overlap.
  const every = (texts: string[], px: number) => Math.max(1, Math.ceil((Math.max(...texts.map(t => [...t].reduce((w, c) => w + (/[\s.,/]/.test(c) ? 0.3 : 0.63) * px, 0))) + 3) * n / width));
  const names = labels ?? times.map((_, i) => when(i)), nameStep = labels ? Math.ceil(n / 5) : every(names, 12);
  const single = series.length === 1 && series[0].kind === "line";
  const lineMean = mean != null && single ? scales[0](mean) : null, lineMedian = median != null && single ? scales[0](median) : null;
  // The reading box sits at the bottom when the points it reads are in the upper half, so it never hides them.
  const highest = at == null ? H : Math.min(...series.map((s, k) => s.points[at]?.value != null && Number.isFinite(s.points[at].value) ? scales[k](s.points[at].value as number) : H));
  // Two series keep their own scales, written outside the plot: the first one's on the left, the second's on the right.
  const newest = series.map(s => s.points.findLastIndex(p => p.value != null));
  const gutter = (k: number) => dual || (labels && single) ? <div aria-hidden="true" className={`relative w-11 shrink-0 text-[10px] font-medium tabular-nums leading-none ${k ? "text-left" : "text-right"}`} style={{ height: H }}>
    {!scales[k].empty && [scales[k].hi, scales[k].lo].map((v, j) => <span key={j} className={`absolute ${k ? "left-1" : "right-1"}`} style={{ top: j ? H - bottom - 10 : top - 4, color: dual ? series[k].color : "#70707d" }}>{(series[k].tag ?? series[k].format)(v)}</span>)}
  </div> : null;
  return <div className={tall ? "flex flex-1 flex-col" : undefined}>
    <div className={`mt-3 flex ${tall ? "min-h-48 flex-1" : ""}`}>
    {gutter(0)}
    <div className="flex min-w-0 flex-1 flex-col">
    <div ref={box} className={`relative touch-pan-y select-none ${tall ? "flex-1" : ""}`} style={tall ? undefined : { height: H }}
      onPointerDown={e => pick(e.clientX)} onPointerMove={e => pick(e.clientX)} onPointerLeave={e => { if (e.pointerType === "mouse") setAt(null); }}
      role="img" aria-label={label}>
      <svg viewBox={`0 0 100 ${H}`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full" aria-hidden="true">
        {series.map((s, k) => s.kind === "bar" && s.points.map((p, i) => {
          if (p.value == null) return null;
          const zero = scales[k](0), y = scales[k](p.value), w = 100 / n * (series.length > 1 ? 0.5 : 0.62);
          return <rect key={`${k}-${i}`} x={x(i) - w / 2} width={w} y={Math.min(zero, y)} height={Math.max(Math.abs(zero - y), 0.8)} rx="0.6" fill={s.color} opacity={at == null || at === i ? 0.9 : 0.45} />;
        }))}
        {lineMean != null && <line x1="0" x2="100" y1={lineMean} y2={lineMean} stroke="#b9bfe9" strokeWidth="1" strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />}
        {lineMedian != null && <line x1="0" x2="100" y1={lineMedian} y2={lineMedian} stroke="#e0a145" strokeWidth="1" strokeDasharray="1 3" vectorEffect="non-scaling-stroke" />}
        {series.map((s, k) => s.kind === "line" && runs(s.points, k).map((run, j) => <polyline key={`${k}-${j}`} points={run.join(" ")} fill="none" stroke={s.color} strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />))}
        {at != null && <line x1={x(at)} x2={x(at)} y1="0" y2={H} stroke="#c4c4cc" strokeWidth="1" vectorEffect="non-scaling-stroke" />}
      </svg>
      {/* Dots and labels are HTML, so the stretched drawing doesn't squash them. */}
      {series.map((s, k) => s.kind === "line" && at != null && s.points[at]?.value != null && <span key={`dot-${k}`} aria-hidden="true" className="pointer-events-none absolute h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white" style={{ left: `${x(at)}%`, top: scales[k](s.points[at].value as number), background: s.color }} />)}
      {series.map((s, k) => {
        if (s.kind !== "bar") return null;
        const text = s.tag ?? s.format, step = labels ? 1 : every(s.points.map(p => text(p.value)), px);
        return s.points.map((p, i) => p.value == null || (labels && n > 4) || (n - 1 - i) % step ? null : <span key={`lbl-${k}-${i}`} aria-hidden="true"
        className="pointer-events-none absolute -translate-x-1/2 whitespace-nowrap font-medium tabular-nums leading-none text-[#4a4a57]"
        style={{ left: `${x(i)}%`, top: p.value >= 0 ? scales[k](p.value) - px - 2 : scales[k](p.value) + 2, fontSize: px }}>{text(p.value)}</span>);
      })}
      {labels && single && newest[0] >= 0 && <span aria-hidden="true" className="pointer-events-none absolute h-2 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full" style={{ left: `${x(newest[0])}%`, top: scales[0](series[0].points[newest[0]].value as number), background: series[0].color }} />}
      {/* A year with no neighbor on either side gets a dot, since a line needs two points to show. */}
      {series.map((s, k) => s.kind === "line" && s.points.map((p, i) => {
        const has = (j: number) => s.points[j]?.value != null && Number.isFinite(s.points[j].value);
        return has(i) && !has(i - 1) && !has(i + 1) ? <span key={`solo-${k}-${i}`} aria-hidden="true" className="pointer-events-none absolute h-1.5 w-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full" style={{ left: `${x(i)}%`, top: scales[k](p.value as number), background: s.color }} /> : null;
      }))}
      {at != null && <div className={`pointer-events-none absolute z-10 -translate-x-1/2 whitespace-nowrap rounded-lg bg-[#1e1e2a] px-2 py-1 text-[11px] leading-4 text-white shadow ${highest < H / 2 ? "bottom-0" : "top-0"}`}
        style={{ left: `${Math.max(14, Math.min(86, x(at)))}%` }}>
        <span className="block font-medium">{when(at)}</span>
        {series.map(s => <span key={s.name} className="block tabular-nums">{series.length > 1 ? `${s.name}: ` : ""}{(labels && s.tag ? s.tag : s.format)(s.points[at]?.value ?? null)}</span>)}
      </div>}
    </div>
    <p aria-hidden="true" className={`relative mt-1 h-4 tabular-nums text-[#70707d] ${labels ? "text-[11px]" : "text-xs"}`}>{names.map((l, i) => (n - 1 - i) % nameStep === 0 && <span key={i} className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: `${x(i)}%` }}>{l}</span>)}</p>
    </div>
    {dual && gutter(1)}
    </div>
    <table className="sr-only"><caption>{label}</caption><thead><tr><th>{labels ? (en ? "Period" : "Período") : en ? "Year" : "Ano"}</th>{series.map(s => <th key={s.name}>{s.name}</th>)}</tr></thead>
      <tbody>{times.map((t, i) => <tr key={t}><td>{when(i)}</td>{series.map(s => <td key={s.name}>{s.format(s.points[i]?.value ?? null)}</td>)}</tr>)}</tbody></table>
  </div>;
}
