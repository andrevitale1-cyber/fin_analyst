"use client";

import { useRef, useState } from "react";

export type ChartPoint = { time: string; value: number | null };
export type ChartSeries = { points: ChartPoint[]; color: string; name: string; format: (v: number | null) => string; kind: "line" | "bar" };

const date = (t: string) => t.slice(5, 7) === "12" ? t.slice(0, 4) : `${t.slice(5, 7)}/${t.slice(0, 4)}`;

/** Yearly history as a line or as columns. Columns carry their values; on the line, a finger or the pointer over
 * the chart shows the year and the value of the point beneath it. With two series each gets its own scale. */
export default function HistoryChart({ series, mean, label, en }: { series: ChartSeries[]; mean?: number | null; label: string; en: boolean }) {
  const box = useRef<HTMLDivElement>(null), [at, setAt] = useState<number | null>(null);
  const times = series[0]?.points.map(p => p.time) ?? [], n = times.length;
  const H = 150, top = series.some(s => s.kind === "bar") ? 18 : 8, bottom = 4, inner = H - top - bottom;
  // Each series keeps zero in view when it has columns, so a bar's height reads as its size.
  const scales = series.map(s => {
    const vs = s.points.map(p => p.value).filter((v): v is number => v != null && Number.isFinite(v));
    let lo = vs.length ? Math.min(...vs) : 0, hi = vs.length ? Math.max(...vs) : 1;
    if (s.kind === "bar") { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    if (hi === lo) { hi += 1; lo -= s.kind === "bar" ? 0 : 1; }
    return Object.assign((v: number) => top + (hi - v) / (hi - lo) * inner, { lo, hi });
  });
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
  const ticks = (n <= 6 ? times.map((_, i) => i) : [0, 0.25, 0.5, 0.75, 1].map(f => Math.round(f * (n - 1)))).filter((v, i, a) => a.indexOf(v) === i);
  const lineMean = mean != null && series.length === 1 && series[0].kind === "line" ? scales[0](mean) : null;
  return <div>
    <div ref={box} className="relative mt-3 touch-pan-y select-none" style={{ height: H }}
      onPointerDown={e => pick(e.clientX)} onPointerMove={e => pick(e.clientX)} onPointerLeave={e => { if (e.pointerType === "mouse") setAt(null); }}
      role="img" aria-label={label}>
      <svg viewBox={`0 0 100 ${H}`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full" aria-hidden="true">
        {series.map((s, k) => s.kind === "bar" && s.points.map((p, i) => {
          if (p.value == null) return null;
          const zero = scales[k](0), y = scales[k](p.value), w = 100 / n * (series.length > 1 ? 0.5 : 0.62);
          return <rect key={`${k}-${i}`} x={x(i) - w / 2} width={w} y={Math.min(zero, y)} height={Math.max(Math.abs(zero - y), 0.8)} rx="0.6" fill={s.color} opacity={at == null || at === i ? 0.9 : 0.45} />;
        }))}
        {lineMean != null && <line x1="0" x2="100" y1={lineMean} y2={lineMean} stroke="#b9bfe9" strokeWidth="1" strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />}
        {series.map((s, k) => s.kind === "line" && runs(s.points, k).map((run, j) => <polyline key={`${k}-${j}`} points={run.join(" ")} fill="none" stroke={s.color} strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />))}
        {at != null && <line x1={x(at)} x2={x(at)} y1="0" y2={H} stroke="#c4c4cc" strokeWidth="1" vectorEffect="non-scaling-stroke" />}
      </svg>
      {/* Dots and labels are HTML, so the stretched drawing doesn't squash them. */}
      {series.map((s, k) => s.kind === "line" && at != null && s.points[at]?.value != null && <span key={`dot-${k}`} aria-hidden="true" className="pointer-events-none absolute h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white" style={{ left: `${x(at)}%`, top: scales[k](s.points[at].value as number), background: s.color }} />)}
      {series.map((s, k) => s.kind === "bar" && s.points.map((p, i) => p.value == null ? null : <span key={`lbl-${k}-${i}`} aria-hidden="true"
        className="pointer-events-none absolute -translate-x-1/2 whitespace-nowrap text-[10px] font-medium tabular-nums leading-none text-[#4a4a57]"
        style={{ left: `${x(i)}%`, top: p.value >= 0 ? scales[k](p.value) - 12 : scales[k](p.value) + 2 }}>{s.format(p.value)}</span>))}
      {/* Two series keep their own scales: the first one's runs down the left edge, the second's down the right. */}
      {series.length > 1 && series.slice(0, 2).map((s, k) => [scales[k].hi, scales[k].lo].map((v, j) => <span key={`axis-${k}-${j}`} aria-hidden="true"
        className={`pointer-events-none absolute text-[10px] font-medium tabular-nums leading-none ${k ? "right-0" : "left-0"}`}
        style={{ top: j ? H - bottom - 10 : 0, color: s.color }}>{s.format(v)}</span>))}
      {at != null && <div className="pointer-events-none absolute top-0 z-10 -translate-x-1/2 rounded-lg bg-[#1e1e2a] px-2 py-1 text-[11px] leading-4 text-white shadow"
        style={{ left: `${Math.max(14, Math.min(86, x(at)))}%` }}>
        <span className="block font-medium">{date(times[at])}</span>
        {series.map(s => <span key={s.name} className="block tabular-nums">{series.length > 1 ? `${s.name}: ` : ""}{s.format(s.points[at]?.value ?? null)}</span>)}
      </div>}
    </div>
    <p aria-hidden="true" className="mt-1 flex justify-between text-xs tabular-nums text-[#70707d]">{ticks.map(i => <span key={i}>{date(times[i])}</span>)}</p>
    <table className="sr-only"><caption>{label}</caption><thead><tr><th>{en ? "Year" : "Ano"}</th>{series.map(s => <th key={s.name}>{s.name}</th>)}</tr></thead>
      <tbody>{times.map((t, i) => <tr key={t}><td>{date(t)}</td>{series.map(s => <td key={s.name}>{s.format(s.points[i]?.value ?? null)}</td>)}</tr>)}</tbody></table>
  </div>;
}
