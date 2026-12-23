"use client";

import { Fragment, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { useAuth, useUser } from "@clerk/nextjs";
import { useLocale } from "next-intl";
import { AlertTriangle, ArrowLeft, ChartColumn, Heart, BookOpen, Building2, CalendarDays, ChevronRight, ExternalLink, Globe2, Landmark, MapPin, Plus, ScrollText, Star, Table2, Columns3, UserRound, Users, Coins, DollarSign, Download, FileText, LayoutGrid, Loader2, Mic, Percent as PercentIcon, Sparkles, TrendingUp, X } from "lucide-react";
import { Avatar, Card, Money, Pill, message } from "./Portfolio";
import styles from "./AssetPage.module.css";
import AssetCharts from "./AssetCharts";
import CompanyLogo from "./CompanyLogo";
import { AssetSearch } from "./CompanySearch";
import HistoryChart from "./HistoryChart";
import { useCellRange, VariationBubble } from "./StatementVariation";
import TickerPicker from "./TickerPicker";
import { FULL_REPORTS_ENABLED, publishedReportForCompany } from "../lib/publishedReports";
import { reportMatches } from "../lib/reportMatch";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "https://api-finanalyzer.onrender.com";

type Saved<T> = { analysisId: number; createdAt: string; highlights: T } | null;
type ResultsHighlights = { score: number | null; points: string[]; verdict: string | null };
type CallHighlights = { tone: string | null; points: string[] };
type Quarter = { year: number; quarter: number; released: boolean; releaseUrl: string | null; results: Saved<ResultsHighlights>; call: Saved<CallHighlights> };
type Point = { time: string; close: number; total?: number };
type Metric = "marketCap" | "pe" | "pb" | "psr" | "pEbitda" | "pEbit" | "pFco" | "pFcl" | "evFcl" | "pAssets" | "evRevenue" | "evEbitda" | "evEbit" | "eps" | "bvps" | "dps" | "dividendYield" | "buybackYield" | "totalYield" | "dividendYield5y" | "payout" | "retainedEarnings" | "grossMargin" | "ebitdaMargin" | "ebitMargin" | "netMargin" | "daEbitda" | "rndRevenue" | "capexRevenue" | "capexDa" | "capexFco" | "sbcFco" | "ppeAssets" | "goodwillAssets" | "roe" | "roic" | "roa" | "cagrRevenue5y" | "cagrEbit5y" | "cagrProfit5y" | "cagrEps5y" | "cagrFco5y" | "netDebtEbitda" | "netDebtEquity" | "debtEquity" | "currentRatio" | "quickRatio" | "interestCoverage";
type Asset = {
  symbol: string;
  quote: { price: number | null; changePercent: number | null; currency: string; asOf: string | number | null; source: string | null; points: Point[] };
  multiples: Partial<Record<Metric, number | null>> & { source?: string };
  multiplesPending?: boolean;
  quarters: Quarter[];
};
type Profile = { name: string | null; sector: string | null; industry: string | null; website: string | null; about: string | null; source: { name: string; url: string | null } | null;
  founded?: number | null; headquarters?: string | null; employees?: number | null; ceo?: string | null; segment?: string | null; registrar?: string | null; country?: string | null; aboutPending?: boolean };
type StatementRow = { end: string; ttm?: boolean; fiscalYear?: number; fiscalQuarter?: number } & Partial<Record<"revenue" | "ebitda" | "ebitdaMargin" | "da" | "ebit" | "financialResult" | "taxes" | "discontinued" | "netIncome" | "netMargin" | "equity" | "roe" | "cash" | "debt" | "debtWithLeases" | "netDebtEbitda" | "operatingCash" | "freeCash" | "sbc" | "operatingCashLessSbc" | "freeCashLessSbc" | "capex" | "buyback" | "netDebt" | "eps" | "dividends" | "payout" | "dy", number | null>>;
type NewAnalysis = (company: { name: string; ticker: string; market: string }) => void;
type Job = { key: string; kind: "results" | "call" | "transcript" | "release" };
type Authorized = (path: string, init?: RequestInit) => Promise<Response>;
type Range = "1d" | "5d" | "30d" | "90d" | "180d" | "ytd" | "1y" | "5y" | "10y" | "max";
type Window = { change: number | null; from?: string; to?: string; range: Range; zoomed: boolean };

// Date-only points are days, not UTC midnights: read them in local time so they never land on the day before.
const toDate = (t: string) => new Date(/^\d{4}-\d{2}-\d{2}$/.test(t) ? `${t}T00:00:00` : t);
const RANGE_NAMES = (en: boolean): Record<Range, string> => ({ "1d": en ? "Today" : "Hoje", "5d": en ? "Last 5 days" : "Últimos 5 dias", "30d": en ? "Last 30 days" : "Últimos 30 dias", "90d": en ? "Last 90 days" : "Últimos 90 dias", ytd: en ? "Year to date" : "No ano", "1y": en ? "Last 12 months" : "Últimos 12 meses", "5y": en ? "Last 5 years" : "Últimos 5 anos", "180d": en ? "Last 6 months" : "Últimos 6 meses", "10y": en ? "Last 10 years" : "Últimos 10 anos", max: en ? "Whole history" : "Todo o histórico" });
const COLORS = ["#5266eb", "#f2b441", "#2bb3a3", "#e0628a", "#8b5cf6"];
const SECTION_IDS = ["sec-about", "sec-quote", "sec-multiples", "sec-table", "sec-charts", "sec-results", "sec-highlights", "sec-reports"];
const SUGGEST = ["IBOV", "CDI", "IFIX", "S&P 500", "IVVB11", "BOVA11", "SPY", "QQQ"];

// Price over the chosen period, like the brokers' charts: touch a point to see its date, price and the change from it
// to today; the strip below picks the window shown. With comparisons every line shows its change from the first day.
function PriceChart({ symbol, authorized, en, fallback, onWindow }: { symbol: string; authorized: Authorized; en: boolean; fallback: Point[]; onWindow: (w: Window) => void }) {
  const RANGES: [Range, string][] = [["30d", en ? "1M" : "1M"], ["90d", "3M"], ["180d", "6M"], ["ytd", en ? "YTD" : "Ano"], ["1y", en ? "1Y" : "1A"], ["5y", en ? "5Y" : "5A"], ["10y", en ? "10Y" : "10A"], ["max", en ? "Max" : "Máx."]];
  const [range, setRange] = useState<Range>("5y"), [cmp, setCmp] = useState<string[]>([]), [comparing, setComparing] = useState(false);
  // Each answer keeps the request it came from, so the last period's line never stands in for the new one while it loads.
  const key = `${symbol}|${range}|${cmp.join(",")}`;
  const [loaded, setLoaded] = useState<{ key: string; series: { label: string; points: Point[] }[] | null; failed: boolean } | null>(null);
  const series = loaded?.key === key ? loaded.series : null, failed = loaded?.key === key && loaded.failed;
  // zoom = [from, to] as fractions of the loaded series, set with the strip under the chart; at = the point being read.
  // Both belong to the request they were set on, so a new period or comparison always opens whole.
  const [zoomed, setZoomed] = useState<{ key: string; z: [number, number] } | null>(null), [reading, setReading] = useState<{ key: string; i: number } | null>(null);
  // The quote that stands in while the history loads counts as its own view, so neither carries over when the history arrives.
  const view = `${key}|${series ? "history" : "quote"}`;
  const zoom = zoomed?.key === view ? zoomed.z : null, at = reading?.key === view ? reading.i : null;
  const setZoom = (z: [number, number] | null) => setZoomed(z && { key: view, z }), setAt = (i: number | null) => setReading(i === null ? null : { key: view, i });
  const box = useRef<HTMLDivElement>(null), strip = useRef<HTMLDivElement>(null), grab = useRef<{ edge: 0 | 1 | 2; start: number; zoom: [number, number] } | null>(null);
  const auth = useRef(authorized);
  useEffect(() => { auth.current = authorized; }, [authorized]);
  useEffect(() => {
    let live = true;
    auth.current(`/api/assets/${encodeURIComponent(symbol)}/history?range=${range}&compare=${encodeURIComponent(cmp.join(","))}`)
      .then(r => { if (!r.ok) throw new Error("history"); return r.json(); })
      .then(b => { if (live) { setLoaded({ key, series: b.series, failed: false }); } })
      .catch(() => { if (live) setLoaded({ key, series: null, failed: true }); });
    return () => { live = false; };
  }, [range, cmp, symbol, key]);
  const add = (name: string) => { const n = name.trim().toUpperCase(); if (!n || n === symbol || cmp.includes(n) || cmp.length >= 4) return; setCmp([...cmp, n]); };
  // The page's own quote covers the last twelve months, so it stands in only for that period while the history loads.
  const lines = series && !failed ? series : (cmp.length === 0 && range === "1y" && fallback.length > 1 ? [{ label: symbol, points: fallback }] : []);
  const pct = cmp.length > 0 && lines.length > 1;
  const z = zoom ?? [0, 1];
  // Any window keeps at least two points, so a short series never collapses to one and blanks the chart.
  const cut = (n: number) => { const b = Math.min(n - 1, Math.max(Math.round(z[0] * (n - 1)) + 1, Math.round(z[1] * (n - 1)))), a = Math.max(0, Math.min(Math.round(z[0] * (n - 1)), b - 1)); return [a, b] as const; };
  const data = lines.map(l => {
    // Returns count the payouts reinvested (total), the price line stays the traded price.
    const [a, b] = cut(l.points.length), pts = l.points.slice(a, b + 1), closes = pts.map(p => p.close), totals = pts.map(p => p.total ?? p.close), first = totals[0], last = totals[totals.length - 1];
    return { label: l.label, closes, totals, values: pct ? totals.map(v => (v / first - 1) * 100) : closes, change: totals.length > 1 ? (last / first - 1) * 100 : null, times: pts.map(p => p.time) };
  });
  const all = data.flatMap(d => d.values).filter(Number.isFinite), min = pct ? Math.min(0, ...all) : Math.min(...all), max = pct ? Math.max(0, ...all) : Math.max(...all), spanY = max - min || 1;
  const t0 = data[0]?.times[0], t1 = data[0]?.times[data[0].times.length - 1], mainChange = data[0]?.change ?? null;
  const report = useRef(onWindow);
  useEffect(() => { report.current = onWindow; }, [onWindow]);
  useEffect(() => { report.current({ change: mainChange, from: t0, to: t1, range, zoomed: !!zoom }); }, [mainChange, t0, t1, range, zoom]);
  const locale = en ? "en-US" : "pt-BR", n = data[0]?.values.length ?? 0;
  const H = window.innerWidth >= 1024 ? 320 : 220, y = (v: number) => 8 + (max - v) / spanY * (H - 16), x = (i: number) => n > 1 ? i / (n - 1) * 100 : 50;
  const years = t0 && t1 ? (toDate(t1).getTime() - toDate(t0).getTime()) / (365.25 * 864e5) : 0;
  const fmtDay = (t: string) => new Intl.DateTimeFormat(locale, { day: "2-digit", month: "2-digit", year: "numeric" }).format(toDate(t));
  const money = (v: number) => new Intl.NumberFormat(locale, { maximumFractionDigits: 2, minimumFractionDigits: 2 }).format(v);
  const percent = (v: number | null) => v == null || !Number.isFinite(v) ? "—" : `${v > 0 ? "+" : ""}${new Intl.NumberFormat(locale, { maximumFractionDigits: 1, minimumFractionDigits: 1 }).format(v)}%`;
  const axis = (v: number) => pct ? percent(v) : new Intl.NumberFormat(locale, { maximumFractionDigits: v >= 100 ? 0 : 2 }).format(v);
  // Year labels across a long window, month labels across a short one, as many as fit.
  const ticks: { i: number; label: string }[] = [];
  if (data[0] && n > 1) {
    const long = years > 2; let prev = "";
    data[0].times.forEach((t, i) => { const d = toDate(t), key = long ? String(d.getFullYear()) : `${String(d.getMonth() + 1).padStart(2, "0")}/${String(d.getFullYear()).slice(2)}`; if (prev && key !== prev) ticks.push({ i, label: key }); prev = key; });
  }
  const every = Math.max(1, Math.ceil(ticks.length / 5)), shown = ticks.filter((_, k) => k % every === 0);
  const pick = (clientX: number) => { const r = box.current?.getBoundingClientRect(); if (!r || n < 2) return; setAt(Math.max(0, Math.min(n - 1, Math.round((clientX - r.left) / r.width * (n - 1))))); };
  // The strip: drag either handle to move that edge, or the shaded window to slide it.
  const stripAt = (clientX: number) => { const r = strip.current!.getBoundingClientRect(); return Math.min(1, Math.max(0, (clientX - r.left) / r.width)); };
  const onStripMove = (e: React.PointerEvent) => {
    const g = grab.current; if (!g) return;
    const f = stripAt(e.clientX), d = f - g.start, [a, b] = g.zoom, gap = 0.03;
    if (g.edge === 0) setZoom([Math.min(Math.max(0, a + d), b - gap), b]);
    else if (g.edge === 1) setZoom([a, Math.max(Math.min(1, b + d), a + gap)]);
    else { const w = b - a, s = Math.min(Math.max(0, a + d), 1 - w); setZoom([s, s + w]); }
    setAt(null);
  };
  const full = lines[0]?.points ?? [], fv = full.map(p => p.close), fmin = Math.min(...fv), fspan = (Math.max(...fv) - fmin) || 1;
  const main = data[0], up = main && main.values[main.values.length - 1] >= main.values[0];
  const lineColor = (k: number) => pct ? COLORS[k % COLORS.length] : (up ? "#188a5a" : "#d03f3f");
  const chip = "inline-flex h-8 items-center gap-1.5 rounded-full border border-[#e6e6eb] px-3 text-sm";
  const dot = (k: number) => <span aria-hidden="true" className="h-2.5 w-2.5 rounded-full" style={{ background: COLORS[k % COLORS.length] }} />;
  const seg = "h-9 rounded-lg text-sm transition focus-visible:outline-2 focus-visible:outline-[#5266eb]";
  return <div className="mt-4">
    <button type="button" aria-expanded={comparing} onClick={() => setComparing(c => !c)} className="flex h-10 w-full items-center justify-center gap-2 rounded-xl bg-[#f4f4f7] text-sm font-medium text-[#4a4a57] transition hover:bg-[#ececf1] focus-visible:outline-2 focus-visible:outline-[#5266eb]">
      <Plus size={15} aria-hidden="true" />{en ? "Compare" : "Comparar"}{cmp.length ? ` · ${cmp.length}` : ""}
    </button>
    {comparing && <div className="mt-3 rounded-xl border border-[#ededf0] p-3">
      {cmp.length < 4 ? <TickerPicker id={`compare-${symbol}`} value="" onChange={add} authorized={authorized} en={en} anyTicker /> : <p className="text-xs text-[#70707d]">{en ? "Up to four comparisons." : "Até quatro comparações."}</p>}
      <p className="mt-3 text-xs font-medium text-[#70707d]">{en ? "Indexes" : "Índices"}</p>
      <div className="mt-1.5 flex flex-wrap gap-2">{SUGGEST.filter(s => s !== symbol && !cmp.includes(s)).map(s => <button key={s} type="button" disabled={cmp.length >= 4} onClick={() => add(s)} className={`${chip} text-[#4a4a57] hover:bg-[#f7f7f9] disabled:opacity-50`}>+ {s}</button>)}</div>
      {cmp.some(c => c === "IBOV" || c === "IFIX" || c === "S&P 500") && <p className="mt-2 text-xs text-[#70707d]">{en ? "Indexes follow the ETF that tracks them: IBOV by BOVA11, IFIX by XFIX11, S&P 500 by SPY." : "Os índices seguem o ETF que os replica: IBOV pelo BOVA11, IFIX pelo XFIX11 e S&P 500 pelo SPY."}</p>}
    </div>}
    {cmp.length > 0 && <div className="mt-3 flex flex-wrap gap-2">
      <span className={`${chip} text-[#4a4a57]`}>{dot(0)}<CompanyLogo small symbol={symbol} company={symbol} />{symbol}</span>
      {cmp.map((c, k) => <button key={c} type="button" onClick={() => setCmp(cmp.filter(v => v !== c))} aria-label={`${en ? "Remove" : "Remover"} ${c}`} className={`${chip} bg-[#e8ebfc] text-[#3b4bc8]`}>{dot(k + 1)}{c}<X size={14} aria-hidden="true" /></button>)}
    </div>}
    <div role="group" aria-label={en ? "Period" : "Período"} className="mt-3 grid grid-cols-4 gap-1 rounded-xl bg-[#f4f4f7] p-1 sm:grid-cols-8">
      {RANGES.map(([key, label]) => <button key={key} type="button" aria-pressed={range === key} onClick={() => setRange(key)} className={`${seg} ${range === key ? "bg-white font-medium text-[#3b4bc8] shadow-sm" : "text-[#70707d] hover:text-[#1e1e2a]"}`}>{label}</button>)}
    </div>
    {data.length > 0 && n > 1 ? <>
      <div className="mt-4 flex gap-2">
        <div ref={box} className="relative min-w-0 flex-1 cursor-crosshair touch-pan-y select-none" style={{ height: H }}
          onPointerDown={e => pick(e.clientX)} onPointerMove={e => { if (e.pointerType === "mouse" || e.buttons) pick(e.clientX); }} onPointerLeave={e => { if (e.pointerType === "mouse") setAt(null); }}
          role="img" aria-label={`${data.map(d => d.label).join(", ")}: ${fmtDay(t0!)} – ${fmtDay(t1!)}`}>
          <svg viewBox={`0 0 100 ${H}`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full" aria-hidden="true">
            {[0.25, 0.5, 0.75].map(f => <line key={f} x1="0" x2="100" y1={8 + f * (H - 16)} y2={8 + f * (H - 16)} stroke="#ededf0" strokeWidth="1" vectorEffect="non-scaling-stroke" />)}
            {shown.map(t => <line key={t.i} x1={x(t.i)} x2={x(t.i)} y1="0" y2={H} stroke="#f1f1f4" strokeWidth="1" vectorEffect="non-scaling-stroke" />)}
            {pct && <line x1="0" x2="100" y1={y(0)} y2={y(0)} stroke="#dcdce3" strokeWidth="1" strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />}
            {data.map((d, k) => <polyline key={d.label} points={d.values.map((v, i) => `${x(i).toFixed(3)},${y(v).toFixed(2)}`).join(" ")} fill="none" stroke={lineColor(k)} strokeWidth="1.75" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />)}
            {at != null && <line x1={x(at)} x2={x(at)} y1="0" y2={H} stroke="#9a9aa6" strokeWidth="1" strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />}
            {at != null && main && <line x1="0" x2="100" y1={y(main.values[at])} y2={y(main.values[at])} stroke="#c4c4cc" strokeWidth="1" strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />}
          </svg>
          {at != null && data.map((d, k) => Number.isFinite(d.values[at]) && <span key={d.label} aria-hidden="true" className="pointer-events-none absolute h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white" style={{ left: `${x(at)}%`, top: y(d.values[at]), background: lineColor(k) }} />)}
          {at != null && main && <div role="status" className="pointer-events-none absolute z-10 -translate-x-1/2 rounded-xl bg-[#1e1e2a] px-3 py-2 text-xs text-white shadow-lg" style={{ left: `${Math.max(22, Math.min(78, x(at)))}%`, top: Math.min(H - 70, Math.max(0, y(main.values[at]) - 80)) }}>
            <span className="block text-center font-medium tabular-nums">{fmtDay(main.times[at])}</span>
            {data.map((d, k) => { const then = d.closes[at], since = d.totals[at] ? (d.totals[d.totals.length - 1] / d.totals[at] - 1) * 100 : null; return <span key={d.label} className="mt-1 flex items-center gap-2 whitespace-nowrap tabular-nums">
              <span className="rounded px-1.5 py-0.5 text-[11px] font-semibold" style={{ background: `${lineColor(k)}33`, color: pct ? COLORS[k % COLORS.length] : "#7ee2b0" }}>{d.label}</span>
              {!pct || k === 0 ? <span>{money(then)}</span> : null}
              <span className={since != null && since < 0 ? "text-[#ff8f8f]" : "text-[#7ee2b0]"} title={en ? "Change from this day to the last one" : "Variação deste dia até o último"}>{percent(since)}</span>
            </span>; })}
            <span className="mt-1 block text-center text-[10px] text-[#b9b9c6]">{en ? "change to the last day" : "variação até o último dia"}</span>
          </div>}
        </div>
        <div aria-hidden="true" className="relative w-12 shrink-0 text-right text-[10px] tabular-nums text-[#9a9aa6]" style={{ height: H }}>
          {[0, 0.5, 1].map(f => <span key={f} className="absolute right-0 -translate-y-1/2" style={{ top: 8 + f * (H - 16) }}>{axis(max - f * spanY)}</span>)}
        </div>
      </div>
      <div aria-hidden="true" className="relative mr-14 mt-1 h-4 text-[10px] tabular-nums text-[#9a9aa6]">{shown.map(t => x(t.i) > 4 && x(t.i) < 96 && <span key={t.i} className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: `${x(t.i)}%` }}>{t.label}</span>)}</div>
      {full.length > 2 && <div ref={strip} className="relative mr-14 mt-3 h-12 touch-none select-none rounded-lg bg-[#f7f7f9]" onPointerMove={onStripMove} onPointerUp={() => { grab.current = null; }} onPointerCancel={() => { grab.current = null; }}>
        <svg viewBox="0 0 100 48" preserveAspectRatio="none" className="absolute inset-0 h-full w-full" aria-hidden="true">
          <polyline points={fv.map((v, i) => `${(i / (fv.length - 1) * 100).toFixed(3)},${(44 - (v - fmin) / fspan * 40).toFixed(2)}`).join(" ")} fill="none" stroke="#9a9aa6" strokeWidth="1" vectorEffect="non-scaling-stroke" />
        </svg>
        <div className="absolute inset-y-0 left-0 rounded-l-lg bg-white/70" style={{ width: `${z[0] * 100}%` }} />
        <div className="absolute inset-y-0 right-0 rounded-r-lg bg-white/70" style={{ width: `${(1 - z[1]) * 100}%` }} />
        <div className="absolute inset-y-0 cursor-grab border-y-2 border-[#5266eb]/40" style={{ left: `${z[0] * 100}%`, width: `${(z[1] - z[0]) * 100}%` }}
          onPointerDown={e => { e.currentTarget.setPointerCapture?.(e.pointerId); grab.current = { edge: 2, start: stripAt(e.clientX), zoom: [z[0], z[1]] }; }} onPointerMove={onStripMove} onPointerUp={() => { grab.current = null; }} />
        {([0, 1] as const).map(edge => <button key={edge} type="button" aria-label={edge ? (en ? "End of the window" : "Fim da janela") : (en ? "Start of the window" : "Início da janela")}
          className="absolute top-1/2 h-8 w-4 -translate-x-1/2 -translate-y-1/2 cursor-ew-resize rounded-full border border-[#c4c4cc] bg-white shadow focus-visible:outline-2 focus-visible:outline-[#5266eb]" style={{ left: `${z[edge] * 100}%` }}
          onPointerDown={e => { e.stopPropagation(); e.currentTarget.setPointerCapture?.(e.pointerId); grab.current = { edge, start: stripAt(e.clientX), zoom: [z[0], z[1]] }; }} onPointerMove={onStripMove} onPointerUp={() => { grab.current = null; }}
          onKeyDown={e => { const step = e.key === "ArrowLeft" ? -0.02 : e.key === "ArrowRight" ? 0.02 : 0; if (!step) return; e.preventDefault(); const nz: [number, number] = [z[0], z[1]]; nz[edge] = Math.min(1, Math.max(0, nz[edge] + step)); if (nz[1] - nz[0] >= 0.03) setZoom(nz); }} />)}
      </div>}
      {zoom && <button type="button" onClick={() => setZoom(null)} className="mt-2 rounded-full bg-[#e8ebfc] px-3 py-1 text-xs text-[#3b4bc8] hover:bg-[#dde2fa]">{en ? "Show the whole period" : "Ver o período todo"}</button>}
      <p className="mt-4 text-xs text-[#70707d]">{en ? "Returns include dividends reinvested." : "Os retornos incluem os dividendos reinvestidos."}</p>
      <div className="mt-2 grid grid-cols-2 gap-3">
        {([[en ? "Return in the period" : "Retorno no período", (d: typeof data[number]) => d.change], [en ? "Yearly return" : "Retorno anual", (d: typeof data[number]) => d.change != null && years >= 1 ? (Math.pow(1 + d.change / 100, 1 / years) - 1) * 100 : null]] as const).map(([title, value], j) => <div key={title} className="rounded-2xl bg-[#f7f7f9] p-4">
          <p className={`text-2xl font-semibold tabular-nums ${(value(data[0]) ?? 0) < 0 ? "text-[#b83535]" : j ? "text-[#1e1e2a]" : "text-[#188a5a]"}`}>{percent(value(data[0]))}</p>
          {years >= 1 && <p className="mt-1 text-xs text-[#70707d]">{en ? `${years.toFixed(years < 2 ? 1 : 0)} years` : `${new Intl.NumberFormat(locale, { maximumFractionDigits: years < 2 ? 1 : 0 }).format(years)} ${years < 2 ? "ano" : "anos"}`}</p>}
          <p className="text-sm font-medium text-[#1e1e2a]">{title}</p>
          <div className="mt-2 flex flex-wrap gap-1.5">{data.map((d, k) => <span key={d.label} className="inline-flex items-center gap-1 rounded-md bg-white px-2 py-1 text-[11px] font-semibold tabular-nums text-[#4a4a57]">{pct && dot(k)}{d.label}{k > 0 && <span className="font-normal">{percent(value(d))}</span>}</span>)}</div>
        </div>)}
      </div>
    </> : <p className="mt-4 flex items-center justify-center rounded-xl bg-[#f7f7f9] text-sm text-[#70707d]" style={{ height: H }}>{failed ? (en ? "Could not load the chart." : "Não foi possível carregar o gráfico.") : (en ? "Loading…" : "Carregando…")}</p>}
  </div>;
}

// Multiples: every figure is a button; the selected one opens its quarterly history over the page.
const MULTIPLE_KIND: Record<Metric, "x" | "pct" | "money" | "num"> = { marketCap: "money", pe: "x", pb: "x", psr: "x", pEbitda: "x", pEbit: "x", pFco: "x", pFcl: "x", evFcl: "x", pAssets: "x", evRevenue: "x", evEbitda: "x", evEbit: "x", eps: "num", bvps: "num", dps: "num", dividendYield: "pct", buybackYield: "pct", totalYield: "pct", dividendYield5y: "pct", payout: "pct", retainedEarnings: "money", grossMargin: "pct", ebitdaMargin: "pct", ebitMargin: "pct", netMargin: "pct", daEbitda: "pct", rndRevenue: "pct", capexRevenue: "pct", capexDa: "pct", capexFco: "pct", sbcFco: "pct", ppeAssets: "pct", goodwillAssets: "pct", roe: "pct", roic: "pct", roa: "pct", cagrRevenue5y: "pct", cagrEbit5y: "pct", cagrProfit5y: "pct", cagrEps5y: "pct", cagrFco5y: "pct", netDebtEbitda: "x", netDebtEquity: "x", debtEquity: "x", currentRatio: "num", quickRatio: "num", interestCoverage: "x" };
const NAMES = (en: boolean): Record<Metric, string> => ({ marketCap: en ? "Market value" : "Valor de mercado", pe: en ? "P/E" : "P/L", pb: en ? "P/B" : "P/VPA", psr: en ? "P/Sales" : "P/Receita", pEbitda: en ? "P/EBITDA" : "P/EBITDA", pEbit: en ? "P/EBIT" : "P/EBIT", pFco: en ? "P/OCF" : "P/FCO", pFcl: en ? "P/FCF" : "P/FCL", evFcl: en ? "EV/FCF" : "EV/FCL", pAssets: en ? "P/Assets" : "P/Ativo", evRevenue: en ? "EV/Sales" : "EV/Receita", evEbitda: en ? "EV/EBITDA" : "EV/EBITDA", evEbit: en ? "EV/EBIT" : "EV/EBIT", eps: en ? "EPS" : "LPA", bvps: en ? "Book value/share" : "VPA", dps: en ? "Dividend per share" : "Dividendo por ação", dividendYield: en ? "Dividend yield" : "Dividend yield", buybackYield: en ? "Buyback yield" : "Buyback yield", totalYield: en ? "Total yield" : "Total yield", dividendYield5y: en ? "Dividend yield 5y" : "Dividend yield 5 anos", payout: en ? "Payout" : "Payout", retainedEarnings: en ? "Retained earnings" : "Lucros retidos", grossMargin: en ? "Gross margin" : "Margem bruta", ebitdaMargin: en ? "EBITDA margin" : "Margem EBITDA", ebitMargin: en ? "EBIT margin" : "Margem EBIT", netMargin: en ? "Net margin" : "Margem líquida", daEbitda: en ? "D&A/EBITDA" : "D&A/EBITDA", rndRevenue: en ? "R&D/Sales" : "P&D/Receita", capexRevenue: en ? "Capex/Sales" : "Capex/Receita", capexDa: en ? "Capex/D&A" : "Capex/D&A", capexFco: en ? "Capex/OCF" : "Capex/FCO", sbcFco: en ? "SBC/OCF" : "SBC/FCO", ppeAssets: en ? "% Fixed assets" : "% Imobilizado", goodwillAssets: en ? "% Goodwill" : "% Goodwill", roe: en ? "ROE" : "ROE", roic: en ? "ROIC" : "ROIC", roa: en ? "ROA" : "ROA", cagrRevenue5y: en ? "Revenue CAGR 5y" : "CAGR receita 5 anos", cagrEbit5y: en ? "EBIT CAGR 5y" : "CAGR lucro op. 5 anos", cagrProfit5y: en ? "Earnings CAGR 5y" : "CAGR lucro líq. 5 anos", cagrEps5y: en ? "EPS CAGR 5y" : "CAGR LPA 5 anos", cagrFco5y: en ? "OCF CAGR 5y" : "CAGR FCO 5 anos", netDebtEbitda: en ? "Net debt/EBITDA" : "Dív. líq./EBITDA", netDebtEquity: en ? "Net debt/Equity" : "Dív. líq./PL", debtEquity: en ? "Debt/Equity" : "Dívida/PL", currentRatio: en ? "Current ratio" : "Liquidez corrente", quickRatio: en ? "Quick ratio" : "Liquidez seca", interestCoverage: en ? "Interest coverage" : "Cobertura de juros" });
const HELP: Record<Metric, [string, string]> = {
  marketCap: ["Quanto a empresa vale pelo último preço negociado.", "What the company is worth at the last traded price."],
  pe: ["Preço dividido pelo lucro por ação diluído dos últimos 12 meses: quantos anos de lucro o mercado paga.", "Price over diluted earnings per share of the last 12 months: years of profit the market pays for."],
  pb: ["Preço dividido pelo patrimônio líquido por ação.", "Price over book value per share."],
  psr: ["Valor de mercado dividido pela receita líquida dos últimos 12 meses.", "Market value over net revenue of the last 12 months."],
  pEbitda: ["Valor de mercado dividido pelo EBITDA, como o P/L usando o EBITDA no lugar do lucro.", "Market value over EBITDA, like P/E with EBITDA in place of profit."],
  pEbit: ["Valor de mercado dividido pelo EBIT, o lucro operacional.", "Market value over EBIT, the operating profit."],
  pFco: ["Valor de mercado dividido pelo fluxo de caixa operacional.", "Market value over operating cash flow."],
  pFcl: ["Valor de mercado dividido pelo fluxo de caixa livre.", "Market value over free cash flow."],
  evFcl: ["Valor da firma (valor de mercado mais a dívida líquida) dividido pelo fluxo de caixa livre. Esse fluxo é o da firma, antes de pagar credores, então se compara melhor com o valor da firma do que com o preço.", "Enterprise value (market value plus net debt) over free cash flow. That cash flow is the firm's, before paying lenders, so it compares better with enterprise value than with price."],
  pAssets: ["Valor de mercado dividido pelo ativo total.", "Market value over total assets."],
  evRevenue: ["Valor da firma dividido pela receita líquida. Dívida sem leasing.", "Enterprise value over net revenue. Debt excludes leases."],
  evEbitda: ["Valor da firma dividido pelo EBITDA, a geração operacional de caixa. Dívida sem leasing.", "Enterprise value over EBITDA, the operating cash generation. Debt excludes leases."],
  evEbit: ["Valor da firma dividido pelo EBIT, o lucro operacional. Dívida sem leasing.", "Enterprise value over EBIT, the operating profit. Debt excludes leases."],
  eps: ["Lucro líquido por ação nos últimos 12 meses, diluído: conta as ações que opções, debêntures conversíveis e bônus de subscrição podem criar.", "Diluted net income per share over the last 12 months: counts the shares that options, convertibles and warrants can create."],
  bvps: ["Patrimônio líquido por ação.", "Book value per share."],
  dps: ["Proventos pagos por ação nos últimos 12 meses.", "Payouts per share over the last 12 months."],
  dividendYield: ["Proventos dos últimos 12 meses sobre o preço atual.", "Payouts of the last 12 months over the current price."],
  buybackYield: ["Recompras de ações dos últimos 12 meses sobre o valor de mercado.", "Share buybacks of the last 12 months over market value."],
  totalYield: ["Dividend yield somado ao buyback yield: o retorno total pago ao acionista.", "Dividend yield plus buyback yield: the total paid back to shareholders."],
  dividendYield5y: ["Média do dividend yield de cada um dos últimos 5 anos.", "Average dividend yield of each of the last 5 years."],
  payout: ["Parcela do lucro distribuída em proventos.", "Share of profit paid out to shareholders."],
  retainedEarnings: ["Reservas de lucros e lucros ou prejuízos acumulados no patrimônio.", "Earnings reserves and accumulated profit or loss in equity."],
  grossMargin: ["Quanto sobra da receita depois dos custos dos produtos e serviços.", "What is left of revenue after cost of goods and services."],
  ebitdaMargin: ["EBITDA sobre a receita líquida.", "EBITDA over net revenue."],
  ebitMargin: ["Lucro operacional sobre a receita líquida.", "Operating profit over net revenue."],
  netMargin: ["Lucro líquido sobre a receita líquida.", "Net income over net revenue."],
  daEbitda: ["Quanto do EBITDA é depreciação e amortização.", "How much of EBITDA is depreciation and amortization."],
  rndRevenue: ["Gasto com pesquisa e desenvolvimento sobre a receita. Só para empresas dos EUA, que informam essa linha.", "Research and development spending over revenue. US companies only, which report this line."],
  capexRevenue: ["Investimento em imobilizado e intangível sobre a receita.", "Investment in fixed and intangible assets over revenue."],
  capexDa: ["Investimento comparado à depreciação e amortização: acima de 100% a empresa investe mais do que desgasta.", "Investment against depreciation and amortization: above 100% the company invests more than it wears out."],
  capexFco: ["Parcela do fluxo de caixa operacional usada em investimento.", "Share of operating cash flow spent on investment."],
  sbcFco: ["Remuneração em ações sobre o fluxo de caixa operacional.", "Stock-based compensation over operating cash flow."],
  ppeAssets: ["Imobilizado sobre o ativo total.", "Fixed assets over total assets."],
  goodwillAssets: ["Ágio de aquisições (goodwill) sobre o ativo total.", "Goodwill from acquisitions over total assets."],
  roe: ["Lucro líquido sobre o patrimônio líquido.", "Net income over shareholders' equity."],
  roic: ["Retorno sobre o capital investido no negócio.", "Return on the capital invested in the business."],
  roa: ["Lucro líquido sobre o ativo total.", "Net income over total assets."],
  cagrRevenue5y: ["Crescimento anual composto da receita em 5 anos.", "Compound annual revenue growth over 5 years."],
  cagrEbit5y: ["Crescimento anual composto do lucro operacional (EBIT) em 5 anos.", "Compound annual growth of operating profit (EBIT) over 5 years."],
  cagrProfit5y: ["Crescimento anual composto do lucro líquido em 5 anos.", "Compound annual net income growth over 5 years."],
  cagrEps5y: ["Crescimento anual composto do lucro por ação em 5 anos.", "Compound annual growth of earnings per share over 5 years."],
  cagrFco5y: ["Crescimento anual composto do fluxo de caixa operacional em 5 anos.", "Compound annual growth of operating cash flow over 5 years."],
  netDebtEbitda: ["Anos de EBITDA necessários para quitar a dívida líquida, sem leasing.", "Years of EBITDA needed to repay net debt, excluding leases."],
  netDebtEquity: ["Dívida líquida, sem leasing, em proporção ao patrimônio líquido.", "Net debt, excluding leases, relative to shareholders' equity."],
  debtEquity: ["Dívida bruta, sem leasing, em proporção ao patrimônio líquido.", "Gross debt, excluding leases, relative to shareholders' equity."],
  currentRatio: ["Ativo circulante sobre o passivo circulante: capacidade de pagar as dívidas de curto prazo.", "Current assets over current liabilities: ability to pay short-term obligations."],
  quickRatio: ["Liquidez corrente sem os estoques.", "Current ratio without inventories."],
  interestCoverage: ["Lucro operacional sobre as despesas financeiras: quantas vezes o EBIT paga os juros.", "Operating profit over financial expenses: how many times EBIT pays the interest."],
};
const TABS: [string, string, string, typeof DollarSign, Metric[]][] = [
  ["valuation", "Valuation", "Valuation", DollarSign, ["marketCap", "pe", "pb", "psr", "pEbitda", "pEbit", "pFco", "pFcl", "evRevenue", "evEbitda", "evEbit", "evFcl", "pAssets", "eps", "bvps"]],
  ["dividends", "Proventos", "Dividends", Coins, ["dps", "dividendYield", "buybackYield", "totalYield", "dividendYield5y", "payout", "retainedEarnings"]],
  ["profit", "Lucratividade", "Profitability", PercentIcon, ["grossMargin", "ebitdaMargin", "ebitMargin", "netMargin", "daEbitda", "rndRevenue", "capexRevenue", "capexDa", "capexFco", "sbcFco", "ppeAssets", "goodwillAssets", "roe", "roic", "roa"]],
  ["growth", "Crescimento", "Growth", TrendingUp, ["cagrRevenue5y", "cagrEbit5y", "cagrProfit5y", "cagrEps5y", "cagrFco5y"]],
  ["debt", "Alavancagem", "Leverage", AlertTriangle, ["netDebtEbitda", "netDebtEquity", "debtEquity", "currentRatio", "quickRatio", "interestCoverage"]],
];

function formatMetric(id: Metric, v: number | null | undefined, en: boolean, currency: string) {
  const locale = en ? "en-US" : "pt-BR", kind = MULTIPLE_KIND[id];
  if (v == null || !Number.isFinite(v)) return "—";
  if (kind === "money") return new Intl.NumberFormat(locale, { style: "currency", currency, notation: "compact", maximumFractionDigits: 1 }).format(v);
  const digits = kind === "num" ? 2 : 1;
  return new Intl.NumberFormat(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v) + (kind === "x" ? "x" : kind === "pct" ? "%" : "");
}

function MultipleHistory({ symbol, id, name, authorized, en, currency }: { symbol: string; id: Metric; name: string; authorized: Authorized; en: boolean; currency: string }) {
  const [points, setPoints] = useState<{ time: string; value: number; current?: boolean }[] | null>(null), [failed, setFailed] = useState(false);
  const [kind, setKind] = useState<"line" | "bar">("bar");
  const auth = useRef(authorized);
  useEffect(() => { auth.current = authorized; }, [authorized]);
  useEffect(() => {
    let live = true, tries = 0, timer = 0;
    // CVM's annual filings are read in the background on a first visit: ask again while they are.
    const ask = () => auth.current(`/api/assets/${encodeURIComponent(symbol)}/multiples-history?metric=${id}`)
      .then(r => { if (!r.ok) throw new Error("multiples"); return r.json(); })
      .then(b => { if (!live) return; if (b.pending && ++tries <= 100) { timer = window.setTimeout(ask, 6000); return; } setPoints(b.points ?? []); })
      .catch(() => { if (live) setFailed(true); });
    ask();
    return () => { live = false; window.clearTimeout(timer); };
  }, [symbol, id]);
  const show = (v: number | null) => formatMetric(id, v, en, currency);
  // Money over a column drops the currency and the decimals that don't fit; the figures below keep both.
  const short = MULTIPLE_KIND[id] === "money" ? (v: number | null) => v == null ? "—" : new Intl.NumberFormat(en ? "en-US" : "pt-BR", { notation: "compact", maximumSignificantDigits: 3 }).format(v) : undefined;
  const values = (points ?? []).map(p => p.value), min = Math.min(...values), max = Math.max(...values), mean = values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
  const sorted = [...values].sort((a, b) => a - b), half = Math.floor(sorted.length / 2);
  const median = sorted.length ? (sorted.length % 2 ? sorted[half] : (sorted[half - 1] + sorted[half]) / 2) : null;
  const seg = "inline-flex h-7 items-center rounded-md px-2.5 text-xs transition focus-visible:outline-2 focus-visible:outline-[#5266eb]";
  return <div>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p className="text-sm text-[#70707d]">{en ? "Yearly history, last 10 years" : "Série histórica anual, últimos 10 anos"}</p>
      <div role="group" aria-label={en ? "Chart type" : "Tipo de gráfico"} className="inline-flex rounded-lg bg-[#f4f4f7] p-0.5">
        {(["line", "bar"] as const).map(k => <button key={k} type="button" aria-pressed={kind === k} onClick={() => setKind(k)} className={`${seg} ${kind === k ? "bg-white text-[#1e1e2a] shadow-sm" : "text-[#70707d]"}`}>{k === "line" ? (en ? "Line" : "Linha") : (en ? "Columns" : "Colunas")}</button>)}
      </div>
    </div>
    {failed ? <p className="mt-2 text-sm text-[#70707d]">{en ? "Could not load the history." : "Não foi possível carregar a série histórica."}</p>
      : !points ? <p className="mt-2 text-sm text-[#70707d]">{en ? "Loading…" : "Carregando…"}</p>
        : values.length < 2 ? <p className="mt-2 text-sm text-[#70707d]">{["dividendYield", "payout", "dps", "totalYield", "dividendYield5y"].includes(id) ? (en ? "This indicator shows today's value only for now." : "Por enquanto este indicador mostra só o valor de hoje.") : (en ? "Not enough history yet." : "Ainda não há histórico suficiente.")}</p>
          : <>
            <HistoryChart key={kind} en={en} mean={mean} median={median} label={`${name} ${en ? "history" : "série histórica"}`}
              series={[{ points, color: "#5266eb", name, format: show, tag: short, kind }]} />
            <dl className="mt-3 grid grid-cols-3 gap-x-4 gap-y-2 text-sm sm:grid-cols-5">{([[en ? "Current" : "Atual", values[values.length - 1]], [en ? "Minimum" : "Mínimo", min], [en ? "Average" : "Média", mean], [en ? "Median" : "Mediana", median], [en ? "Maximum" : "Máximo", max]] as [string, number | null][]).map(([label, v]) => <div key={label}><dt className="text-xs text-[#70707d]">{label}</dt><dd className="tabular-nums">{show(v)}</dd></div>)}</dl>
            <p className="mt-3 text-xs text-[#70707d]">{en ? "Each point uses that fiscal year's results and the closing price at its end; the last one is today's value. Touch or hover the chart to see each year." : "Cada ponto usa os resultados do ano fiscal e o preço de fechamento no fim dele; o último é o valor de hoje. Toque ou passe o dedo no gráfico para ver cada ano."}{kind === "line" ? (en ? " The dashed blue line is the average and the dotted orange one the median." : " A linha tracejada azul é a média, e a pontilhada laranja, a mediana.") : ""}</p>
          </>}
  </div>;
}

// Earnings per share and the year-end price as two lines, each on its own scale, so you can see whether the
// price followed the earnings. Both come on the same share basis as the P/E history.
function EpsPriceChart({ symbol, authorized, en, currency }: { symbol: string; authorized: Authorized; en: boolean; currency: string }) {
  const [points, setPoints] = useState<{ time: string; eps: number | null; price: number | null; current?: boolean }[] | null>(null), [failed, setFailed] = useState(false);
  const auth = useRef(authorized);
  useEffect(() => { auth.current = authorized; }, [authorized]);
  useEffect(() => {
    let live = true, tries = 0, timer = 0;
    const ask = () => auth.current(`/api/assets/${encodeURIComponent(symbol)}/eps-price`)
      .then(r => { if (!r.ok) throw new Error("eps"); return r.json(); })
      .then(b => { if (!live) return; if (b.pending && ++tries <= 100) { timer = window.setTimeout(ask, 6000); return; } setPoints(Array.isArray(b.points) ? b.points : []); })
      .catch(() => { if (live) setFailed(true); });
    ask();
    return () => { live = false; window.clearTimeout(timer); };
  }, [symbol]);
  const locale = en ? "en-US" : "pt-BR";
  const money = (v: number | null) => v == null || !Number.isFinite(v) ? "—" : new Intl.NumberFormat(locale, { style: "currency", currency: currency || "BRL", maximumFractionDigits: 2, minimumFractionDigits: 2 }).format(v);
  const eps = en ? "Diluted EPS" : "LPA diluído", price = en ? "Price" : "Cotação";
  return failed ? <p className="text-sm text-[#70707d]">{en ? "Could not load the chart." : "Não foi possível carregar o gráfico."}</p>
    : !points ? <p className="flex items-center gap-2 text-sm text-[#70707d]"><Loader2 size={16} className="animate-spin" aria-hidden="true" />{en ? "Loading…" : "Carregando…"}</p>
      : points.length < 2 ? <p className="text-sm text-[#70707d]">{en ? "Not enough history yet." : "Ainda não há histórico suficiente."}</p>
        : <YearLines en={en} label={en ? "Earnings per share and price, yearly" : "LPA e cotação, por ano"} times={points.map(p => p.time)} current={points.map(p => !!p.current)} format={money}
          lines={[{ name: eps, color: "#5266eb", values: points.map(p => p.eps) }, { name: price, color: "#e0457b", values: points.map(p => p.price) }]} />;
}

// Two yearly lines drawn like the quote chart: each on its own scale, the first one's on the left and the second
// one's on the right, in the line's color; touch or drag across to read both values of a year.
// A scale over a whole number of round steps that starts at zero or below, so the zero line shows.
function roundScale(values: number[], steps: number) {
  const lo = Math.min(0, ...values), hi = Math.max(0, ...values, lo + 1e-9);
  const round = (raw: number) => { const mag = 10 ** Math.floor(Math.log10(raw)); return ([1, 2, 2.5, 5, 10].find(f => f * mag >= raw * 0.9999) ?? 10) * mag; };
  let step = round((hi - lo) / steps), start = Math.floor(lo / step) * step;
  for (let i = 0; i < 4 && start + steps * step < hi; i++) { step = round(step * 1.01); start = Math.floor(lo / step) * step; }
  return { lo: start, hi: start + steps * step };
}

// A smooth line through every point that never overshoots between two years (monotone cubic).
function smooth(p: [number, number][]) {
  if (p.length < 3) return p.map(([a, b], i) => `${i ? "L" : "M"}${a.toFixed(2)},${b.toFixed(2)}`).join("");
  const d = p.slice(1).map(([a, b], i) => (b - p[i][1]) / (a - p[i][0]));
  // Slopes at each point: the harmonic mean of the two segments around it, flat at a peak or a trough.
  const m = p.map((_, i) => i === 0 ? d[0] : i === p.length - 1 ? d[i - 1] : d[i - 1] * d[i] <= 0 ? 0 : 2 * d[i - 1] * d[i] / (d[i - 1] + d[i]));
  return p.map(([a, b], i) => {
    if (!i) return `M${a.toFixed(2)},${b.toFixed(2)}`;
    const [a0, b0] = p[i - 1], h = (a - a0) / 3;
    return `C${(a0 + h).toFixed(2)},${(b0 + m[i - 1] * h).toFixed(2)} ${(a - h).toFixed(2)},${(b - m[i] * h).toFixed(2)} ${a.toFixed(2)},${b.toFixed(2)}`;
  }).join("");
}

function YearLines({ en, label, times, current, lines, format }: { en: boolean; label: string; times: string[]; current?: boolean[]; lines: { name: string; color: string; values: (number | null)[] }[]; format: (v: number | null) => string }) {
  const [at, setAt] = useState<number | null>(null), [width, setWidth] = useState(0), box = useRef<HTMLDivElement>(null);
  // A touch or click anywhere outside the plot clears the year being read.
  useEffect(() => {
    if (at == null) return;
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setAt(null); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [at]);
  // Drawn at the box's own width in pixels, so curves, dots and labels stay sharp on any screen.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const fit = () => setWidth(el.clientWidth);
    fit();
    const watch = new ResizeObserver(fit);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  const locale = en ? "en-US" : "pt-BR", n = times.length, H = 340;
  const data = lines.map(l => l.values.filter((a): a is number => a != null && Number.isFinite(a)));
  // Both scales share their grid lines: the number of steps that leaves the least empty room above and below the lines.
  const fit = (steps: number) => data.map(v => v.length ? roundScale(v, steps) : null);
  const room = (steps: number) => fit(steps).reduce((sum, sc, k) => { if (!sc) return sum; const lo = Math.min(0, ...data[k]), hi = Math.max(0, ...data[k]); return sum + (sc.hi - sc.lo) / ((hi - lo) || 1); }, 0);
  const STEPS = [4, 5, 6].reduce((best, s) => room(s) < room(best) - 1e-9 ? s : best, 5);
  const left = 46, right = 46, top = 10, bottom = 26, plotW = Math.max(1, width - left - right), plotH = H - top - bottom;
  const x = (i: number) => left + (n > 1 ? (i + 0.5) / n : 0.5) * plotW;
  const scales = fit(STEPS);
  const y = (k: number, v: number) => { const sc = scales[k]!; return top + (sc.hi - v) / ((sc.hi - sc.lo) || 1) * plotH; };
  // A line breaks where a year has no value.
  const runs = (vals: (number | null)[]) => { const out: number[][] = []; let cur: number[] = []; vals.forEach((v, i) => { if (v == null || !Number.isFinite(v)) { if (cur.length) out.push(cur); cur = []; } else cur.push(i); }); if (cur.length) out.push(cur); return out; };
  const axis = (v: number) => new Intl.NumberFormat(locale, { notation: Math.abs(v) >= 1e4 ? "compact" : "standard", maximumFractionDigits: Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 10 ? 1 : 2 }).format(Math.abs(v) < 1e-9 ? 0 : v);
  const short = (i: number) => current?.[i] ? (en ? "Last 12M" : "Últ. 12M") : String(toDate(times[i]).getFullYear());
  const long = (i: number) => current?.[i] ? (en ? "Last 12 months" : "Últimos 12 meses") : String(toDate(times[i]).getFullYear());
  const every = width && width < 420 && n > 6 ? 2 : 1;
  const pick = (clientX: number) => { const r = box.current?.getBoundingClientRect(); if (!r || !n) return; setAt(Math.max(0, Math.min(n - 1, Math.floor((clientX - r.left - left) / plotW * n)))); };
  const grid = Array.from({ length: STEPS + 1 }, (_, s) => s);
  return <div className="mt-2">
    <p className="flex flex-wrap justify-center gap-x-5 gap-y-1 text-xs text-[#4a4a57]">{lines.map(l => <span key={l.name} className="inline-flex items-center gap-1.5">
      <svg width="22" height="10" aria-hidden="true"><line x1="0" x2="22" y1="5" y2="5" stroke={l.color} strokeWidth="2" /><circle cx="11" cy="5" r="3.5" fill="#fff" stroke={l.color} strokeWidth="1.75" /></svg>{l.name}</span>)}</p>
    <div ref={box} className="relative mt-3 cursor-crosshair touch-pan-y select-none" style={{ height: H }} role="img" aria-label={label}
      onPointerDown={e => pick(e.clientX)} onPointerMove={e => { if (e.pointerType === "mouse" || e.buttons) pick(e.clientX); }} onPointerLeave={e => { if (e.pointerType === "mouse") setAt(null); }}>
      {width > 0 && <svg width={width} height={H} className="absolute inset-0" aria-hidden="true">
        {grid.map(s => { const gy = top + s / STEPS * plotH; return <g key={s}>
          <line x1={left} x2={left + plotW} y1={gy} y2={gy} stroke="#ededf0" strokeWidth="1" shapeRendering="crispEdges" />
          {lines.slice(0, 2).map((l, k) => scales[k] && <text key={l.name} x={k ? left + plotW + 6 : left - 6} y={gy} dy="0.32em" textAnchor={k ? "start" : "end"} fontSize="10.5" fill={l.color} className="tabular-nums">{axis(scales[k]!.hi - s / STEPS * (scales[k]!.hi - scales[k]!.lo))}</text>)}
        </g>; })}
        <line x1={left} x2={left} y1={top} y2={top + plotH} stroke="#dcdce3" strokeWidth="1" shapeRendering="crispEdges" />
        <line x1={left + plotW} x2={left + plotW} y1={top} y2={top + plotH} stroke="#dcdce3" strokeWidth="1" shapeRendering="crispEdges" />
        {times.map((t, i) => (n - 1 - i) % every === 0 && <text key={t} x={x(i)} y={H - 8} textAnchor="middle" fontSize="10.5" fill="#9a9aa6" className="tabular-nums">{short(i)}</text>)}
        {at != null && <line x1={x(at)} x2={x(at)} y1={top} y2={top + plotH} stroke="#9a9aa6" strokeWidth="1" strokeDasharray="3 3" />}
        {lines.map((l, k) => scales[k] && <g key={l.name}>
          {runs(l.values).filter(r => r.length > 1).map(r => <path key={r[0]} d={smooth(r.map(i => [x(i), y(k, l.values[i]!)]))} fill="none" stroke={l.color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />)}
          {l.values.map((v, i) => v != null && Number.isFinite(v) && <circle key={i} cx={x(i)} cy={y(k, v)} r={at === i ? 5 : 3.5} fill={at === i ? l.color : "#fff"} stroke={at === i ? "#fff" : l.color} strokeWidth={at === i ? 2 : 1.75} />)}
        </g>)}
      </svg>}
      {at != null && width > 0 && <div role="status" className="pointer-events-none absolute top-0 z-10 -translate-x-1/2 rounded-xl bg-[#1e1e2a] px-3 py-2 text-xs text-white shadow-lg" style={{ left: Math.max(left + 70, Math.min(left + plotW - 70, x(at))) }}>
        <span className="block text-center font-medium tabular-nums">{long(at)}</span>
        {lines.map(l => <span key={l.name} className="mt-1 flex items-center gap-2 whitespace-nowrap tabular-nums"><span aria-hidden="true" className="h-2 w-2 rounded-full" style={{ background: l.color }} />{l.name}: {format(l.values[at])}</span>)}
      </div>}
    </div>
    <table className="sr-only"><caption>{label}</caption><thead><tr><th scope="col">{en ? "Year" : "Ano"}</th>{lines.map(l => <th key={l.name} scope="col">{l.name}</th>)}</tr></thead>
      <tbody>{times.map((t, i) => <tr key={t}><th scope="row">{long(i)}</th>{lines.map(l => <td key={l.name}>{format(l.values[i])}</td>)}</tr>)}</tbody></table>
  </div>;
}

function MultipleSheet({ name, help, en, onClose, children }: { name: string; help: string; en: boolean; onClose: () => void; children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null), close = useRef(onClose);
  useEffect(() => { close.current = onClose; }, [onClose]);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null, overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    box.current?.focus();
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") close.current(); };
    window.addEventListener("keydown", key);
    return () => { window.removeEventListener("keydown", key); document.body.style.overflow = overflow; before?.focus?.(); };
  }, []);
  return <div className={styles.sheet}>
    <div className={styles.sheetBg} aria-hidden="true" onClick={() => close.current()} />
    <div ref={box} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="multiple-sheet-title" className={styles.sheetBox}>
      <div className={styles.grip} aria-hidden="true" />
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0"><h3 id="multiple-sheet-title" className="text-xl">{name}</h3><p className="mt-1 text-sm text-[#70707d]">{help}</p></div>
        <button type="button" onClick={() => close.current()} aria-label={en ? "Close" : "Fechar"} className={styles.close}><X size={18} aria-hidden="true" /></button>
      </div>
      <div className="mt-4">{children}</div>
    </div>
  </div>;
}

function MultiplesCard({ asset, symbol, authorized, en }: { asset: Asset; symbol: string; authorized: Authorized; en: boolean }) {
  const [tab, setTab] = useState("valuation"), [metric, setMetric] = useState<Metric | null>(null);
  const names = NAMES(en), current = TABS.find(t => t[0] === tab) ?? TABS[0];
  return <div>
    <div role="tablist" aria-label={en ? "Multiple groups" : "Grupos de múltiplos"} className="flex gap-1 overflow-x-auto rounded-xl bg-[#f4f4f7] p-1 no-scrollbar">
      {TABS.map(([id, pt, enName, Icon]) => { const on = tab === id; return <button key={id} type="button" role="tab" aria-selected={on} onClick={() => { setTab(id); setMetric(null); }} className={`inline-flex h-9 flex-1 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg px-3 text-sm transition focus-visible:outline-2 focus-visible:outline-[#5266eb] ${on ? "bg-white text-[#1e1e2a] shadow-sm" : "text-[#70707d] hover:text-[#1e1e2a]"}`}><Icon size={15} aria-hidden="true" className={on ? "text-[#5266eb]" : ""} />{en ? enName : pt}</button>; })}
    </div>
    <div role="tabpanel" className="mt-4 grid grid-cols-2 gap-2 sm:gap-3 lg:grid-cols-3 xl:grid-cols-4">
      {current[4].map(id => { const on = metric === id; return <button key={id} type="button" aria-pressed={on} onClick={() => setMetric(on ? null : id)} className={`group min-w-0 rounded-xl border p-3 text-left transition sm:p-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#5266eb] ${on ? "border-[#5266eb] bg-[#f5f6fe]" : "border-[#ededf0] bg-white hover:border-[#c9d0f7] hover:bg-[#fafbff]"}`}>
        <span className="flex items-start justify-between gap-2"><span className="min-w-0 text-lg leading-6 tabular-nums [overflow-wrap:anywhere] sm:text-2xl sm:leading-8">{formatMetric(id, asset.multiples[id], en, asset.quote.currency)}</span><TrendingUp size={16} aria-hidden="true" className={`mt-1 shrink-0 sm:mt-1.5 transition ${on ? "text-[#5266eb]" : "text-[#c4c4cc] group-hover:text-[#5266eb]"}`} /></span>
        <span className="mt-0.5 block text-[13px] font-medium leading-5 sm:mt-1 sm:text-sm">{names[id]}</span>
        <span className={`mt-1 block text-[11px] leading-4 text-[#70707d] sm:text-xs sm:leading-5 ${styles.help}`}>{HELP[id][en ? 1 : 0]}</span>
      </button>; })}
    </div>
    {asset.multiplesPending && <p className="mt-3 flex items-center gap-2 text-xs text-[#70707d]"><Loader2 size={14} className="animate-spin" aria-hidden="true" />{en ? "Reading the latest statements filed with CVM. The figures fill in on their own." : "Lendo os últimos balanços entregues à CVM. Os números aparecem sozinhos."}</p>}
    {metric && current[4].includes(metric) && <MultipleSheet name={names[metric]} help={HELP[metric][en ? 1 : 0]} en={en} onClose={() => setMetric(null)}><MultipleHistory key={metric} symbol={symbol} id={metric} name={names[metric]} authorized={authorized} en={en} currency={asset.quote.currency} /></MultipleSheet>}
  </div>;
}

type ReportItem = { id: string; company: string; company_name?: string | null; symbol?: string | null; period: string; scope?: string; kind: string; created_at: string; score?: number | null; is_public: boolean; url?: string };

// Full reports of this company that the account can already open: its own and the public library's. Each opens in the reports reader,
// and the last link opens the whole library, which left the side menu.
function ReportsSection({ symbol, authorized, en, locale }: { symbol: string; authorized: Authorized; en: boolean; locale: string }) {
  // The editorial edition is part of the app, so it shows even when the saved reports cannot be read.
  const published = publishedReportForCompany(symbol, locale) as ReportItem | undefined;
  const [got, setGot] = useState<{ symbol: string; items?: ReportItem[]; failed?: boolean } | null>(null);
  const own = got?.symbol === symbol ? got.items ?? null : null, failed = got?.symbol === symbol && !!got.failed;
  const auth = useRef(authorized);
  useEffect(() => { auth.current = authorized; }, [authorized]);
  useEffect(() => {
    let live = true;
    const editorial = publishedReportForCompany(symbol, locale);
    auth.current("/api/full-reports").then(r => { if (!r.ok) throw new Error("reports"); return r.json(); }).then(body => {
      if (!live) return;
      // Like the library: a public company overview gives way to the editorial edition of the same company.
      setGot({ symbol, items: ((body.reports ?? []) as ReportItem[]).filter(item => reportMatches(symbol, [item.symbol, item.company, item.company_name])
        && item.id !== editorial?.id && !(editorial && item.is_public && item.scope === "company")) });
    }).catch(() => { if (live) setGot({ symbol, failed: true }); });
    return () => { live = false; };
  }, [symbol, locale]);
  const items = [...(published ? [published] : []), ...(own ?? [])];
  const date = (value: string) => { const d = toDate(value); return Number.isNaN(d.getTime()) ? value : new Intl.DateTimeFormat(en ? "en-US" : "pt-BR", { dateStyle: "medium" }).format(d); };
  const kind = (item: ReportItem) => item.scope === "company" ? (en ? "Company overview" : "Visão da empresa") : item.kind === "transcript" ? (en ? "Earnings call" : "Call") : (en ? "Quarterly report" : "Relatório do trimestre");
  const library = <a href={`/${locale}/dashboard/reports`} className="mt-3 inline-flex items-center gap-1 text-sm text-[#5266eb] hover:underline focus-visible:outline-2 focus-visible:outline-[#5266eb]">{en ? "See all full reports" : "Ver todos os relatórios completos"}<ChevronRight size={15} aria-hidden="true" /></a>;
  return <div>
    {items.length > 0 && <ul className="divide-y divide-[#ededf0] rounded-xl border border-[#ededf0]">{items.map(item => <li key={item.id}>
      <a href={item.url ?? `/${locale}/dashboard/reports?reportId=${encodeURIComponent(item.id)}`} className="flex items-center gap-3 px-4 py-3 text-sm transition hover:bg-[#f7f7f9] focus-visible:outline-2 focus-visible:outline-[#5266eb]">
        <BookOpen size={16} aria-hidden="true" className="shrink-0 text-[#70707d]" />
        <span className="min-w-0 flex-1"><span className="block truncate font-medium">{item.company_name || item.company} · {kind(item)}</span>
          <span className="mt-0.5 block text-xs text-[#70707d]">{item.scope === "company" ? "" : `${item.period} · `}{date(item.created_at)} · {item.is_public ? (en ? "Public library" : "Biblioteca pública") : (en ? "Yours" : "Seu")}</span></span>
        {item.score != null && <span className="shrink-0"><AiScore value={item.score} en={en} /></span>}
        <ChevronRight size={16} aria-hidden="true" className="shrink-0 text-[#70707d]" />
      </a>
    </li>)}</ul>}
    {failed ? <p className={`text-sm text-[#70707d] ${items.length ? "mt-3" : ""}`}>{en ? "Could not load your saved full reports." : "Não foi possível carregar os seus relatórios completos salvos."}</p>
      : !own ? <p className={`flex items-center gap-2 text-sm text-[#70707d] ${items.length ? "mt-3" : ""}`}><Loader2 size={16} className="animate-spin" aria-hidden="true" />{en ? "Loading…" : "Carregando…"}</p>
      : items.length === 0 && <p className="text-sm text-[#70707d]">{en ? `No full report of ${symbol} yet.` : `Ainda não há relatório completo de ${symbol}.`}</p>}
    {library}
  </div>;
}

// The AI's score of a quarter's results, as a plain badge: stars are kept for the users' own ratings.
function AiScore({ value, en }: { value: number; en: boolean }) {
  return <span className="rounded-full bg-[#e8ebfc] px-2 py-0.5 text-xs text-[#3b4bc8]">{en ? "AI score" : "Nota da IA"} {value}/5</span>;
}

type RatingState = { average: number | null; count: number; mine: number | null };

// What the people using FinAnalyser think of the company: the average of their 1 to 5 stars, and the user's own vote.
function UserRating({ symbol, authorized, en }: { symbol: string; authorized: Authorized; en: boolean }) {
  const [state, setState] = useState<RatingState | null>(null), [busy, setBusy] = useState(false), [error, setError] = useState(""), [hover, setHover] = useState(0), [loadFailed, setLoadFailed] = useState(false);
  const path = `/api/assets/${encodeURIComponent(symbol)}/rating`;
  useEffect(() => {
    let live = true;
    authorized(path).then(r => r.ok ? r.json() : Promise.reject(new Error("rating"))).then(body => { if (live) setState(body); }).catch(() => { if (live) setLoadFailed(true); });
    return () => { live = false; };
  }, [authorized, path]);
  const send = (stars: number | null) => {
    setBusy(true); setError("");
    authorized(path, stars == null ? { method: "DELETE" } : { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ stars }) })
      .then(r => r.ok ? r.json() : Promise.reject(new Error("rating"))).then(setState)
      .catch(() => setError(en ? "Could not save your rating. Try again." : "Não foi possível salvar sua nota. Tente de novo."))
      .finally(() => setBusy(false));
  };
  const locale = en ? "en-US" : "pt-BR", shown = hover || state?.mine || 0;
  return <div className="px-3 py-1 text-center">
    {state && state.count > 0 && state.average != null
      ? <><Stars value={state.average} en={en} size={16} /><span className="mt-0.5 block text-[11px] text-[#70707d]">{en ? "Users' rating" : "Nota dos usuários"} · {state.count.toLocaleString(locale)} {state.count === 1 ? (en ? "vote" : "voto") : (en ? "votes" : "votos")}</span></>
      : <span className="block text-[11px] text-[#70707d]">{state ? (en ? "No user has rated it yet" : "Nenhum usuário avaliou ainda") : loadFailed ? (en ? "Could not load the ratings right now." : "Não foi possível carregar as notas agora.") : (en ? "Loading ratings…" : "Carregando notas…")}</span>}
    <div className="mt-1 flex items-center justify-center gap-2">
      <span className="text-[11px] text-[#70707d]">{en ? "Your rating" : "Sua nota"}</span>
      <div role="radiogroup" aria-label={en ? "Your rating" : "Sua nota"} className="inline-flex" onMouseLeave={() => setHover(0)}>
        {[1, 2, 3, 4, 5].map(n => <button key={n} type="button" role="radio" aria-checked={state?.mine === n} aria-label={`${n} ${n === 1 ? (en ? "star" : "estrela") : (en ? "stars" : "estrelas")}`} disabled={busy || !state}
          onMouseEnter={() => setHover(n)} onFocus={() => setHover(n)} onBlur={() => setHover(0)} onClick={() => send(n)}
          className="grid h-8 w-8 place-items-center rounded-md transition hover:bg-[#fff7e6] disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-[#5266eb]">
          <Star size={18} className={n <= shown ? "text-[#f2b441]" : "text-[#d9d9e0]"} fill={n <= shown ? "#f2b441" : "none"} aria-hidden="true" />
        </button>)}
      </div>
      {state?.mine != null && <button type="button" disabled={busy} onClick={() => send(null)} className="text-[11px] text-[#5266eb] hover:underline disabled:opacity-60">{en ? "Remove" : "Remover"}</button>}
    </div>
    {error && <p role="alert" className="mt-1 text-[11px] text-[#a12b2b]">{error}</p>}
  </div>;
}

// A 0 to 5 average as five stars, filled in halves; the number stays for screen readers and a quick read.
export function Stars({ value, en, size = 14, label = true }: { value: number | null | undefined; en: boolean; size?: number; label?: boolean }) {
  if (value == null || !Number.isFinite(value)) return null;
  const score = Math.max(0, Math.min(5, value)), rounded = Math.round(score * 2) / 2;
  return <span className="inline-flex items-center gap-1" title={`${en ? "Score" : "Nota"} ${score.toLocaleString(en ? "en-US" : "pt-BR")}/5`}>
    <span className="sr-only">{en ? "Score" : "Nota"} {score}/5</span>
    <span aria-hidden="true" className="inline-flex">{[0, 1, 2, 3, 4].map(i => { const fill = Math.max(0, Math.min(1, rounded - i));
      return <span key={i} className="relative inline-block" style={{ width: size, height: size }}>
        <Star size={size} className="absolute inset-0 text-[#d9d9e0]" />
        {fill > 0 && <span className="absolute inset-y-0 left-0 overflow-hidden" style={{ width: `${fill * 100}%` }}><Star size={size} className="text-[#f2b441]" fill="#f2b441" /></span>}
      </span>; })}</span>
    {label && <span aria-hidden="true" className="text-xs tabular-nums text-[#4a4a57]">{score.toLocaleString(en ? "en-US" : "pt-BR", { maximumFractionDigits: 1 })}</span>}
  </span>;
}

// What the company does, the facts an investor looks up first, and what users rate it.
// "MICROSOFT CORP" reads as "Microsoft": registry names come in capitals with the legal suffix.
export function displayName(name: string | null | undefined) {
  const raw = (name || "").trim();
  if (!raw || raw !== raw.toUpperCase()) return raw;
  const words = raw.split(/\s+/);
  while (words.length > 1 && /^(CORP\.?|CORPORATION|INC\.?|CO\.?|LTD\.?|PLC|S\.?A\.?|S\/A|N\.?V\.?|AG|SE)$/.test(words[words.length - 1])) words.pop();
  return words.map(w => w.length <= 2 || /[.&/]/.test(w) ? w : w[0] + w.slice(1).toLowerCase()).join(" ");
}

// What the company does, the facts an investor looks up first, what users rate it and whether it is a favorite.
// Market value, founding, country and the rest, each in its own card under the About card.
function aboutFacts(profile: Profile | null | undefined, en: boolean, marketCap: number | null | undefined, currency: string) {
  const locale = en ? "en-US" : "pt-BR", year = new Date().getFullYear();
  const facts: [typeof Landmark, string, string, string | null][] = [];
  if (marketCap != null && Number.isFinite(marketCap)) facts.push([DollarSign, new Intl.NumberFormat(locale, { style: "currency", currency, notation: "compact", maximumFractionDigits: 1 }).format(marketCap), en ? "Market value" : "Valor de mercado", new Intl.DateTimeFormat(locale, { day: "2-digit", month: "2-digit", year: "numeric" }).format(new Date())]);
  if (profile?.segment) facts.push([Landmark, profile.segment, en ? "Listing" : "Segmento de listagem", null]);
  if (profile?.founded) facts.push([CalendarDays, String(profile.founded), en ? "Founded" : "Fundação", year > profile.founded ? (en ? `${year - profile.founded} years ago` : `há ${year - profile.founded} anos`) : null]);
  if (profile?.headquarters) facts.push([MapPin, profile.headquarters, en ? "Headquarters" : "Sede", null]);
  if (profile?.registrar) facts.push([ScrollText, profile.registrar, en ? "Share registrar" : "Escriturador", null]);
  if (profile?.employees) facts.push([Users, new Intl.NumberFormat(locale).format(profile.employees), en ? "Employees" : "Funcionários", null]);
  if (profile?.ceo) facts.push([UserRound, profile.ceo, "CEO", null]);
  if (profile?.country) facts.splice(Math.min(3, facts.length), 0, [Globe2, profile.country, en ? "Country" : "País", null]);
  return facts;
}

function AboutFacts({ profile, en, marketCap, currency }: { profile: Profile | null | undefined; en: boolean; marketCap: number | null | undefined; currency: string }) {
  const facts = profile === undefined ? [] : aboutFacts(profile, en, marketCap, currency);
  if (!facts.length) return null;
  return <ul aria-label={en ? "Company facts" : "Dados da empresa"} className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">{facts.map(([Icon, value, label, sub]) => <li key={label} className="min-w-0 rounded-2xl border border-[#ededf0] bg-white p-4 shadow-[0_1px_2px_rgba(20,20,40,0.04)]">
    <span aria-hidden="true" className="grid h-8 w-8 place-items-center rounded-lg bg-[#f3f4fe] text-[#5266eb]"><Icon size={16} /></span>
    <span className="mt-2 block text-base font-medium leading-6 [overflow-wrap:anywhere] sm:text-lg">{value}</span>
    <span className="block text-xs leading-5 text-[#70707d]">{label}{sub ? ` · ${sub}` : ""}</span>
  </li>)}</ul>;
}

function About({ symbol, profile, en, rating, favorite }: { symbol: string; profile: Profile | null | undefined; en: boolean; rating: ReactNode; favorite: ReactNode }) {
  const [more, setMore] = useState(false);
  if (profile === undefined) return <p className="flex items-center gap-2 text-sm text-[#70707d]"><Loader2 size={16} className="animate-spin" aria-hidden="true" />{en ? "Loading…" : "Carregando…"}</p>;
  const name = displayName(profile?.name) || symbol;
  const kinds = [profile?.sector, profile?.industry && profile.industry !== profile.sector ? profile.industry : null].filter(Boolean) as string[];
  const filings = /^([A-Z]{4}|B3SA)\d{1,2}$/.test(symbol) ? null : `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${encodeURIComponent(symbol)}&type=10-K`;
  const link = "inline-flex items-center gap-1 text-sm font-medium text-[#5266eb] hover:underline focus-visible:outline-2 focus-visible:outline-[#5266eb]";
  const paragraphs = (profile?.about || "").split(/\n+/).filter(Boolean), long = (profile?.about || "").length > 420;
  return <div>
    <div className="flex flex-col items-center text-center">
      <span className="grid h-[72px] w-[72px] place-items-center rounded-2xl border border-[#ededf0] bg-white shadow-sm"><CompanyLogo symbol={symbol} company={profile?.name || symbol} className="h-12 w-12" /></span>
      <h3 className="mt-3 text-2xl font-semibold tracking-tight text-[#1e1e2a] sm:text-[28px]">{name}</h3>
      <div className="mt-3 flex flex-wrap items-center justify-center gap-2">{favorite}{rating}</div>
      {kinds.length > 0 && <p className="mt-3 text-[15px] font-medium text-[#5266eb]">{kinds.join(" · ")}</p>}
      {(profile?.website || filings) && <div className="mt-2 flex flex-wrap justify-center gap-x-5 gap-y-1">
        {profile?.website && <a href={profile.website} target="_blank" rel="noopener noreferrer" className={link}><Globe2 size={14} aria-hidden="true" />{en ? "Website" : "Site"}</a>}
        {filings && <a href={filings} target="_blank" rel="noopener noreferrer" className={link}><ScrollText size={14} aria-hidden="true" />SEC</a>}
      </div>}
    </div>
    {paragraphs.length > 0 ? <div className="mx-auto mt-5 max-w-2xl text-center">
      <div className={`space-y-3 text-sm leading-6 text-[#2c2c38] ${long && !more ? "line-clamp-6" : ""}`}>{paragraphs.map((p, i) => <p key={i}>{p}</p>)}</div>
      {long && <button type="button" onClick={() => setMore(m => !m)} aria-expanded={more} className="mt-2 text-sm text-[#5266eb] hover:underline focus-visible:outline-2 focus-visible:outline-[#5266eb]">{more ? (en ? "Show less" : "Ver menos") : (en ? "Read more" : "Ver tudo")}</button>}
      {profile?.source && <p className="mt-2 text-xs text-[#70707d]">{en ? "Source" : "Fonte"}: {profile.source.url?.startsWith("https://") ? <a href={profile.source.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-[#5266eb] hover:underline">{profile.source.name}<ExternalLink size={11} aria-hidden="true" /></a> : profile.source.name}</p>}
    </div> : <p className="mt-5 text-center text-sm text-[#70707d]">{en ? "No description of this company is available right now." : "Ainda não há uma descrição desta empresa disponível."}</p>}
    {profile?.aboutPending && <p className="mt-2 flex items-center justify-center gap-2 text-xs text-[#70707d]"><Loader2 size={13} className="animate-spin" aria-hidden="true" />{en ? "Writing a fuller description of the business and its segments…" : "Escrevendo uma descrição mais completa do negócio e dos segmentos…"}</p>}
  </div>;
}

// Marks the company as a favorite; the Home page shows favorites first.
function FavoriteButton({ symbol, name, authorized, en }: { symbol: string; name: string; authorized: Authorized; en: boolean }) {
  const [on, setOn] = useState<boolean | null>(null), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const path = `/api/assets/${encodeURIComponent(symbol)}/favorite`;
  useEffect(() => {
    let live = true;
    authorized(path).then(r => r.ok ? r.json() : Promise.reject(new Error("favorite"))).then(b => { if (live) setOn(!!b.favorite); }).catch(() => { if (live) setError(en ? "Could not load" : "Não carregou"); });
    return () => { live = false; };
  }, [authorized, path, en]);
  const toggle = () => {
    setBusy(true); setError("");
    authorized(path, on ? { method: "DELETE" } : { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) })
      .then(r => r.ok ? r.json() : Promise.reject(new Error("favorite"))).then(() => setOn(!on))
      .catch(() => setError(en ? "Could not save. Try again." : "Não foi possível salvar. Tente de novo."))
      .finally(() => setBusy(false));
  };
  return <span className="inline-flex flex-col items-center">
    <button type="button" onClick={toggle} disabled={busy || on === null} aria-pressed={!!on}
      className={`inline-flex h-10 items-center gap-2 rounded-xl px-3 text-sm font-medium transition disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#5266eb] ${on ? "text-[#7a5200] hover:bg-[#fff7e6]" : "text-[#1e1e2a] hover:bg-[#f4f4f7]"}`}>
      <Heart size={16} aria-hidden="true" className={on ? "text-[#e0457b]" : "text-[#70707d]"} fill={on ? "#e0457b" : "none"} />{on ? (en ? "Favorite" : "Favorita") : (en ? "Add to favorites" : "Favoritar")}
    </button>
    {error && <span role="alert" className="mt-1 text-[11px] text-[#a12b2b]">{error}</span>}
  </span>;
}

// Results by year (with the last twelve months) or by quarter, in millions, like the statements tables investors read.
// Each group of columns has its own color: results, D&A and cash flow, balance sheet, payouts.
const GROUP_COLOR = { result: "text-[#1f8a4c]", cash: "text-[#3b5bdb]", balance: "text-[#c2452d]", payout: "text-[#a86b00]" } as const;
const COLUMNS: [keyof StatementRow, string, string, "m" | "pct" | "x", keyof typeof GROUP_COLOR][] = [
  ["revenue", "Receita líq.", "Net revenue", "m", "result"], ["ebitda", "EBITDA", "EBITDA", "m", "result"], ["ebitdaMargin", "Mrg. EBITDA", "EBITDA mrg.", "pct", "result"],
  ["da", "D&A", "D&A", "m", "cash"], ["ebit", "EBIT", "EBIT", "m", "result"], ["financialResult", "Res. fin.", "Fin. result", "m", "result"],
  ["taxes", "Impostos", "Taxes", "m", "result"], ["discontinued", "Op. desc.", "Discont. ops", "m", "result"], ["netIncome", "Lucro líq.", "Net income", "m", "result"],
  ["netMargin", "Mrg. líq.", "Net mrg.", "pct", "result"], ["eps", "LPA dil.", "Diluted EPS", "x", "result"], ["equity", "Patrimônio", "Equity", "m", "balance"], ["roe", "ROE", "ROE", "pct", "balance"],
  ["cash", "Caixa & inv.", "Cash & inv.", "m", "balance"], ["debt", "Dívida", "Debt", "m", "balance"], ["debtWithLeases", "Dívida c/ leasing", "Debt incl. leases", "m", "balance"],
  ["netDebt", "Dív. líq.", "Net debt", "m", "balance"], ["netDebtEbitda", "DL/EBITDA", "ND/EBITDA", "x", "balance"],
  ["operatingCash", "FCO", "OCF", "m", "cash"], ["operatingCashLessSbc", "FCO aj.", "OCF ex-SBC", "m", "cash"], ["capex", "Capex", "Capex", "m", "cash"],
  ["freeCash", "FCL", "FCF", "m", "cash"], ["freeCashLessSbc", "FCL aj.", "FCF ex-SBC", "m", "cash"],
  ["buyback", "Recompra", "Buybacks", "m", "payout"], ["dividends", "Proventos", "Dividends", "m", "payout"], ["payout", "Payout", "Payout", "pct", "payout"], ["dy", "DY", "DY", "pct", "payout"],
];

const COUNT_KEY = "finanalyser.statements.periods";
const COUNT_OPTIONS: Record<"annual" | "quarterly", number[]> = { annual: [3, 5, 10, 0], quarterly: [4, 8, 12, 20, 0] };
const HIDDEN_KEY = "finanalyser.statements.hiddenColumns", DEFAULT_HIDDEN = ["debtWithLeases"];

function StatementsTable({ symbol, authorized, en, onUpgrade }: { symbol: string; authorized: Authorized; en: boolean; onUpgrade?: () => void }) {
  const [period, setPeriod] = useState<"annual" | "quarterly">("annual"), [choosing, setChoosing] = useState(false);
  // How many years or quarters a Premium reader shows, kept in this browser; 0 shows every one there is.
  const [count, setCount] = useState<Record<"annual" | "quarterly", number>>(() => {
    try { const kept = JSON.parse(window.localStorage.getItem(COUNT_KEY) || "null"); if (kept && typeof kept.annual === "number" && typeof kept.quarterly === "number") return kept; } catch { /* nothing kept */ }
    return { annual: 0, quarterly: 12 };
  });
  const keepCount = (n: number) => { const next = { ...count, [period]: n }; setCount(next); try { window.localStorage.setItem(COUNT_KEY, JSON.stringify(next)); } catch { /* private mode */ } };
  // The columns each reader hid, kept in this browser; debt with leases starts hidden.
  const [hidden, setHidden] = useState<string[]>(() => {
    try { const kept = JSON.parse(window.localStorage.getItem(HIDDEN_KEY) || "null"); return Array.isArray(kept) ? kept : DEFAULT_HIDDEN; } catch { return DEFAULT_HIDDEN; }
  });
  const keep = (next: string[]) => { setHidden(next); try { window.localStorage.setItem(HIDDEN_KEY, JSON.stringify(next)); } catch { /* private mode: the choice lasts this visit */ } };
  const [got, setGot] = useState<{ key: string; rows: StatementRow[]; currency: string; pending: boolean; failed?: boolean; stalled?: boolean; partial?: boolean; limited?: { shown: number; total: number } } | null>(null);
  const key = `${symbol}:${period}`;
  useEffect(() => {
    let live = true, tries = 0, timer = 0;
    const ask = () => authorized(`/api/assets/${encodeURIComponent(symbol)}/statements?period=${period}`).then(r => r.ok ? r.json() : Promise.reject(new Error("statements")))
      .then(body => { if (!live) return;
        // CVM's archives are read in the background: ask again, for up to about ten minutes, then say it is taking long.
        const again = !!body.pending && ++tries <= 100;
        setGot({ key, rows: Array.isArray(body.rows) ? body.rows : [], currency: body.currency || "BRL", pending: again, stalled: !!body.pending && !again, partial: !!body.partial, limited: body.limited || undefined });
        if (again) timer = window.setTimeout(ask, 6000); })
      .catch(() => { if (live) setGot({ key, rows: [], currency: "BRL", pending: false, failed: true }); });
    ask();
    return () => { live = false; window.clearTimeout(timer); };
  }, [authorized, symbol, period, key]);
  const data = got?.key === key ? got : null, locale = en ? "en-US" : "pt-BR";
  // The free plan's rows come already cut by the server; Premium picks how many periods to see, the newest kept.
  const full = data ? data.rows.filter(r => !r.ttm) : [], wanted = data?.limited ? 0 : count[period];
  const rows = data ? (wanted ? [...full.slice(-wanted), ...data.rows.filter(r => r.ttm)] : data.rows) : [];
  // Share-based compensation (RBA) is paid in shares, not cash: the adjusted columns take it out of the cash flows,
  // showing what owners keep after dilution. They show for every company whose statements carry the line.
  const hasSbc = !!data?.rows.some(r => r.sbc != null);
  const offered = COLUMNS.filter(([id]) => hasSbc || (id !== "operatingCashLessSbc" && id !== "freeCashLessSbc"));
  const columns = offered.filter(([id]) => !hidden.includes(id));
  const value = (row: StatementRow, id: keyof StatementRow) => {
    if (id === "operatingCashLessSbc" || id === "freeCashLessSbc") {
      const v = row[id === "operatingCashLessSbc" ? "operatingCash" : "freeCash"];
      return v != null && row.sbc != null ? v - row.sbc : null;  // a period without the line shows a dash, never the flow as if it had none
    }
    return row[id] as number | null | undefined;
  };
    // Months show the fiscal year's end, as companies like Microsoft close theirs in June.
  // Quarters go by the company's fiscal calendar, as in Latest results (Micron's 1T27 ends in December 2026); the
  // month the quarter ended shows beside it.
  const ended = (row: StatementRow) => `${row.end.slice(5, 7)}/${row.end.slice(2, 4)}`;
  const label = (row: StatementRow) => row.ttm ? `${ended(row)} ${en ? "LTM" : "12m"}` : period === "annual" ? `${row.end.slice(5, 7)}/${row.end.slice(0, 4)}`
    : row.fiscalQuarter && row.fiscalYear ? (en ? `Q${row.fiscalQuarter} ${String(row.fiscalYear).slice(2)}` : `${row.fiscalQuarter}T${String(row.fiscalYear).slice(2)}`) : ended(row);
  const cell = (v: number | null | undefined, kind: "m" | "pct" | "x") => v == null || !Number.isFinite(v) ? "—"
    : kind === "pct" ? `${new Intl.NumberFormat(locale, { maximumFractionDigits: 1, minimumFractionDigits: 1 }).format(v)}%`
    : kind === "x" ? new Intl.NumberFormat(locale, { maximumFractionDigits: 2, minimumFractionDigits: 2 }).format(v)
    : new Intl.NumberFormat(locale, { maximumFractionDigits: 0 }).format(v / 1e6);
  // Amounts in green when positive and red when negative; ratios stay neutral and turn red only below zero.
  // Debt reads the other way: debt is red, a net debt below zero (more cash than debt) is green, and net debt over
  // EBITDA goes from green (up to 2x, or net cash) through yellow (2 to 3x) and orange (3 to 5x) to red (above 5x).
  const tone = (v: number | null | undefined, kind: "m" | "pct" | "x", id?: keyof StatementRow) => {
    if (v == null || !Number.isFinite(v) || v === 0) return "text-[#70707d]";
    if (id === "debt" || id === "debtWithLeases" || id === "netDebt") return v > 0 ? "text-[#b83535]" : "text-[#1f8a4c]";
    if (id === "netDebtEbitda") return v <= 2 ? "text-[#1f8a4c]" : v <= 3 ? "text-[#a68a00]" : v <= 5 ? "text-[#d4650f]" : "text-[#b83535]";
    return v < 0 ? "text-[#b83535]" : kind === "m" ? "text-[#1f8a4c]" : "text-[#2c2c38]";
  };
  // Dragging over a column, or picking two of its periods, shows how much the metric changed between them.
  const rowIds = rows.map(r => `${key}:${r.end}${r.ttm ? ":ttm" : ""}`), { box, range, span, body, cellProps } = useCellRange(rowIds, columns.map(([id]) => id));
  const metric = columns.find(([id]) => id === range?.col);
  const reading = (i: number | undefined) => i === undefined || !metric ? null : { end: rows[i].end, label: label(rows[i]), value: value(rows[i], metric[0]) };
  const seg = "inline-flex h-8 items-center rounded-md px-3 text-sm transition focus-visible:outline-2 focus-visible:outline-[#5266eb]";
  return <div>
    <div className="flex flex-wrap items-center gap-3">
      <div role="group" aria-label={en ? "Period" : "Período"} className="inline-flex rounded-lg bg-[#f4f4f7] p-1">
        {(["annual", "quarterly"] as const).map(p => <button key={p} type="button" aria-pressed={period === p} onClick={() => setPeriod(p)} className={`${seg} ${period === p ? "bg-white text-[#1e1e2a] shadow-sm" : "text-[#70707d]"}`}>{p === "annual" ? (en ? "Annual" : "Anual") : (en ? "Quarterly" : "Trimestral")}</button>)}
      </div>
      <button type="button" aria-expanded={choosing} onClick={() => setChoosing(c => !c)} className="inline-flex h-10 items-center gap-2 rounded-lg border border-[#e6e6eb] px-3 text-sm text-[#4a4a57] transition hover:bg-[#f7f7f9] focus-visible:outline-2 focus-visible:outline-[#5266eb]">
        <Columns3 size={15} aria-hidden="true" />{en ? "Columns" : "Colunas"}
      </button>
      {data && !data.limited && full.length > COUNT_OPTIONS[period][0] && <label className="inline-flex h-10 items-center gap-2 rounded-lg border border-[#e6e6eb] px-3 text-sm text-[#4a4a57]">
        {en ? "Show" : "Mostrar"}
        <select value={COUNT_OPTIONS[period].filter(n => n === 0 || n < full.length).includes(count[period]) ? count[period] : 0} onChange={e => keepCount(Number(e.target.value))} className="bg-transparent text-[#1e1e2a] focus-visible:outline-2 focus-visible:outline-[#5266eb]">
          {COUNT_OPTIONS[period].filter(n => n === 0 || n < full.length).map(n => <option key={n} value={n}>{n === 0 ? (en ? `All (${full.length})` : `Todos (${full.length})`) : period === "annual" ? (en ? `${n} years` : `${n} anos`) : (en ? `${n} quarters` : `${n} trimestres`)}</option>)}
        </select>
      </label>}
    </div>
    {choosing && <fieldset className="mt-3 rounded-xl border border-[#ededf0] p-3">
      <legend className="px-1 text-xs font-medium text-[#70707d]">{en ? "Columns shown" : "Colunas mostradas"}</legend>
      <div className="grid grid-cols-2 gap-x-3 gap-y-1 sm:grid-cols-3">{offered.map(([id, pt, enName, , group]) => <label key={id} className="inline-flex min-h-9 items-center gap-2 text-sm text-[#2c2c38]">
        <input type="checkbox" checked={!hidden.includes(id)} onChange={e => keep(e.target.checked ? hidden.filter(h => h !== id) : [...hidden, id])} className="h-4 w-4 accent-[#5266eb]" />
        <span className={GROUP_COLOR[group]}>{en ? enName : pt}</span></label>)}</div>
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" onClick={() => keep([])} className="rounded-full bg-[#e8ebfc] px-3 py-1 text-xs text-[#3b4bc8] hover:bg-[#dde2fa]">{en ? "Show all" : "Mostrar todas"}</button>
        <button type="button" onClick={() => keep(DEFAULT_HIDDEN)} className="rounded-full bg-[#f4f4f7] px-3 py-1 text-xs text-[#4a4a57] hover:bg-[#ececf1]">{en ? "Default" : "Padrão"}</button>
      </div>
    </fieldset>}
    {!data || (data.pending && data.rows.length === 0) ? <p className="mt-4 flex items-center gap-2 text-sm text-[#70707d]"><Loader2 size={16} className="animate-spin" aria-hidden="true" />{data?.pending ? (en ? "Reading the statements filed with CVM. The table fills in on its own." : "Lendo os balanços entregues à CVM. A tabela aparece sozinha.") : (en ? "Loading…" : "Carregando…")}</p>
      : data.rows.length === 0 ? <p className="mt-4 text-sm text-[#70707d]">{data.stalled ? (en ? "Reading CVM's statements is taking longer than usual. Open the page again in a few minutes." : "A leitura dos balanços na CVM está demorando mais que o normal. Abra a página de novo em alguns minutos.") : data.failed ? (en ? "Could not load the results table right now." : "Não foi possível carregar a tabela agora.") : (en ? "No statements available for this company yet." : "Ainda não há demonstrativos disponíveis desta empresa.")}</p>
      : <>
        <p className="mt-3 text-xs text-[#70707d]">{en ? "Drag down a column to see how much the metric changed and its yearly rate. On a phone, hold a value and slide, or tap two periods." : "Arraste sobre uma coluna para ver quanto a métrica variou e a taxa ao ano. No celular, segure um valor e deslize, ou toque em dois períodos."}</p>
        <div ref={box} className="relative mt-3">
        <div className="scroll-pl-28 overflow-x-auto no-scrollbar">
          <table role="grid" aria-multiselectable="true" aria-label={en ? "Statements" : "Demonstrativos"} className="w-full border-separate border-spacing-0 text-right text-sm tabular-nums">
            <thead><tr>
              <th scope="col" className="sticky left-0 z-10 border-b border-r border-[#ededf0] bg-white px-3 py-2 text-left text-xs font-medium text-[#70707d]">{period === "annual" ? (en ? "Year" : "Ano") : (en ? "Quarter" : "Trimestre")}</th>
              {columns.map(([id, pt, enName, , group]) => <th key={id} scope="col" className={`whitespace-nowrap border-b border-[#ededf0] px-3 py-2 text-xs font-semibold ${GROUP_COLOR[group]}`}>{en ? enName : pt}</th>)}
            </tr></thead>
            <tbody {...body}>{rows.map((row, i) => <tr key={rowIds[i]} data-row={rowIds[i]} className="group">
              <th scope="row" className="sticky left-0 z-10 whitespace-nowrap border-b border-r border-[#f4f4f7] border-r-[#ededf0] bg-white px-3 py-2 text-left font-medium group-hover:bg-[#fafafb]">{label(row)}{period !== "annual" && !row.ttm && row.fiscalQuarter ? <span className="ml-1.5 text-xs font-normal text-[#9a9aa6]">{ended(row)}</span> : null}</th>
              {columns.map(([id, , , kind]) => { const v = value(row, id), at = cellProps(rowIds[i], id); return <td key={id} {...at.props} className={`whitespace-nowrap border-b border-[#f4f4f7] px-3 py-2 ${at.className} ${tone(v, kind, id)}`}>{cell(v, kind)}</td>; })}
            </tr>)}</tbody>
          </table>
        </div>
        <VariationBubble box={box} range={range} id={metric?.[0] ?? ""} name={metric?.[en ? 2 : 1] ?? ""} kind={metric?.[3] ?? "m"} older={reading(span?.[0])} newer={reading(span?.[1])} format={cell} quarterly={period === "quarterly"} en={en} />
        </div>
        {/* The free plan sees the newest periods only; the full table comes with Premium. */}
        {data.limited && <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl bg-[#f3f4fe] px-3 py-2.5 text-sm text-[#3b4bc8]">
          <span>{period === "annual" ? (en ? `The free plan shows the last ${data.limited.shown} years. Premium shows all ${data.limited.total}.` : `No plano grátis aparecem os últimos ${data.limited.shown} anos. No Premium, todos os ${data.limited.total}.`)
            : (en ? `The free plan shows the last ${data.limited.shown} quarters. Premium shows all ${data.limited.total}.` : `No plano grátis aparecem os últimos ${data.limited.shown} trimestres. No Premium, todos os ${data.limited.total}.`)}</span>
          {onUpgrade && <button type="button" onClick={onUpgrade} className="rounded-lg bg-[#5266eb] px-3 py-1.5 text-xs font-medium text-white transition hover:bg-[#4255d6]">{en ? "See Premium" : "Ver o Premium"}</button>}
        </div>}
        <p className="mt-3 text-xs text-[#70707d]">{en ? `In millions of ${data.currency}. Debt excludes leases unless you show the column with them.` : `Em milhões de ${data.currency === "BRL" ? "reais" : "dólares"}. A dívida não inclui leasing, a não ser na coluna com leasing.`}{en ? ` EPS in ${data.currency} per share.` : ` LPA em ${data.currency === "BRL" ? "reais" : "dólares"} por ação.`}{hasSbc ? (en ? " OCF and FCF ex-SBC take out stock-based compensation, which is paid in shares." : " FCO aj. e FCL aj. descontam a remuneração baseada em ações (RBA), que é paga em ações e dilui os acionistas.") : ""}{data.partial ? (en ? " Some periods could not be read from CVM yet; open the page again later to fill them in." : " Alguns períodos ainda não foram lidos na CVM; abra a página mais tarde para completá-los.") : ""}</p>
      </>}
  </div>;
}

export default function AssetPage({ symbol, onBack, onOpenAsset, onOpenAnalysis, onNewAnalysis, onUpgrade, onUsageChange, backLabel }: { symbol: string; onBack: () => void; onOpenAsset: (ticker: string) => void; onOpenAnalysis?: (id: number) => void; onNewAnalysis?: NewAnalysis; onUpgrade?: () => void; onUsageChange?: () => void; backLabel?: string }) {
  const locale = useLocale(), en = locale === "en";
  const { getToken } = useAuth();
  const { user } = useUser();
  const [asset, setAsset] = useState<Asset | null>(null), [error, setError] = useState("");
  const [view, setView] = useState<Window | null>(null), [section, setSection] = useState("sec-about"), lockUntil = useRef(0);
  const [open, setOpen] = useState<string | null>(null), [job, setJob] = useState<Job | null>(null), [jobError, setJobError] = useState("");
  const NAV: [string, string, string, typeof TrendingUp][] = [["sec-about", "Sobre", "About", Building2], ["sec-quote", "Cotação", "Quote", TrendingUp], ["sec-multiples", "Múltiplos", "Multiples", LayoutGrid], ["sec-table", "Demonstrativos", "Statements", Table2], ["sec-charts", "Gráficos", "Charts", ChartColumn], ["sec-results", "Resultados", "Results", FileText], ["sec-highlights", "Destaques", "Highlights", Sparkles], ...(FULL_REPORTS_ENABLED ? [["sec-reports", "Relatórios", "Reports", BookOpen] as [string, string, string, typeof TrendingUp]] : [])];
  const label = (q: { year: number; quarter: number }) => en ? `Q${q.quarter} ${String(q.year).slice(2)}` : `${q.quarter}T${String(q.year).slice(2)}`;
  const keyOf = (q: Quarter) => `${q.year}-${q.quarter}`;

  // The section bar follows the scroll; a tap on it holds its choice while the page scrolls there.
  useEffect(() => {
    if (!asset || typeof IntersectionObserver === "undefined") return;
    const ids = SECTION_IDS, seen = new Set<string>();
    const watch = new IntersectionObserver(entries => {
      entries.forEach(e => e.isIntersecting ? seen.add(e.target.id) : seen.delete(e.target.id));
      const first = ids.find(id => seen.has(id));
      if (first && Date.now() > lockUntil.current) setSection(first);
    }, { rootMargin: "-90px 0px -55% 0px" });
    ids.forEach(id => { const el = document.getElementById(id); if (el) watch.observe(el); });
    return () => watch.disconnect();
  }, [asset]);
  const goTo = (id: string) => { lockUntil.current = Date.now() + 1200; setSection(id); document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" }); };

  const authorized = useCallback(async (path: string, init: RequestInit = {}) => {
    const token = await getToken();
    if (!token) throw new Error(en ? "Please sign in again." : "Entre novamente para continuar.");
    return fetch(`${API}${path}`, { cache: "no-store", ...init, headers: { ...init.headers, Authorization: `Bearer ${token}` } });
  }, [getToken, en]);

  const [profile, setProfile] = useState<Profile | null | undefined>(undefined);
  useEffect(() => {
    let live = true, tries = 0, timer = 0;
    setProfile(undefined);
    // The fuller summary of the business is written on a first visit: show what there is and ask again until it is in.
    const ask = () => authorized(`/api/assets/${encodeURIComponent(symbol)}/profile?lang=${en ? "en" : "pt"}`)
      .then(r => r.ok ? r.json() : null).then(body => { if (!live) return; setProfile(body); if (body?.aboutPending && ++tries <= 12) timer = window.setTimeout(ask, 10000); })
      .catch(() => { if (live && !tries) setProfile(null); });
    ask();
    return () => { live = false; window.clearTimeout(timer); };
  }, [authorized, symbol, en]);

  // The multiples of some B3 companies come from CVM filings read in the background: ask again until they are in.
  const pending = !!asset?.multiplesPending;
  useEffect(() => {
    if (!pending) return;
    let tries = 0, live = true;
    const timer = window.setInterval(() => {
      // About ten minutes: a read can wait behind another company's, and the server reads one at a time.
      if (++tries > 100) { window.clearInterval(timer); setAsset(a => a && { ...a, multiplesPending: false }); return; }
      authorized(`/api/assets/${encodeURIComponent(symbol)}/multiples`).then(r => r.ok ? r.json() : null).then(body => {
        if (!live || !body) return;
        if (!body.pending) window.clearInterval(timer);
        setAsset(a => a && a.symbol === symbol ? { ...a, multiples: body.multiples ?? a.multiples, multiplesPending: !!body.pending } : a);
      }).catch(() => {});
    }, 6000);
    return () => { live = false; window.clearInterval(timer); };
  }, [pending, authorized, symbol]);

  const latest = useRef(0);
  const load = useCallback(() => {
    const id = ++latest.current;
    setError("");
    authorized(`/api/assets/${encodeURIComponent(symbol)}`).then(async response => {
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(message(body.detail, en, en ? "Could not open this asset. Please try again." : "Não foi possível abrir o ativo. Tente novamente."));
      if (id === latest.current) { setAsset(body); setOpen(current => current ?? (body.quarters?.[0] ? `${body.quarters[0].year}-${body.quarters[0].quarter}` : null)); }
    }).catch(e => { if (id === latest.current) setError((e as Error).message); });
  }, [authorized, symbol, en]);
  useEffect(load, [load]);

  const analyze = async (q: Quarter, kind: "results" | "call") => {
    if (!user || job) return;
    setJob({ key: keyOf(q), kind }); setJobError("");
    const form = new FormData();
    form.append("ano", String(q.year)); form.append("trimestre", `${q.quarter}T`); form.append("user_id", user.id); form.append("locale", locale);
    if (kind === "call") form.append("company", symbol);
    else { form.append("ticker", symbol); if (/^([A-Z]{4}|B3SA)\d{1,2}$/.test(symbol)) form.append("market", "B3"); }
    try {
      const response = await authorized(kind === "call" ? "/api/analyze-call-auto" : "/api/analyze-auto", { method: "POST", body: form });
      if (response.status === 403) { onUpgrade?.(); return; }
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(message(body.detail, en, en ? "The analysis could not be completed. Please try again." : "Não foi possível concluir a análise. Tente novamente."));
      onUsageChange?.();
      load();
      // As in New analysis, the finished analysis opens right away; its highlights stay saved on this page.
      if (typeof body.id === "number" && onOpenAnalysis) onOpenAnalysis(body.id);
    } catch (e) {
      // A phone can drop a long request while the server finishes and saves; reloading shows the highlights if it did.
      setJobError(e instanceof TypeError ? (en ? "The connection dropped. If the analysis finished, its highlights will show here shortly." : "A conexão caiu. Se a análise terminar, os destaques aparecem aqui em instantes.") : (e as Error).message);
      if (e instanceof TypeError) window.setTimeout(load, 60000);
    } finally { setJob(null); }
  };

  const download = async (q: Quarter) => {
    if (job) return;
    setJob({ key: keyOf(q), kind: "transcript" }); setJobError("");
    try {
      const response = await authorized(`/api/assets/${encodeURIComponent(symbol)}/transcript?year=${q.year}&quarter=${q.quarter}&format=pdf&locale=${en ? "en" : "pt"}`);
      if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(message(body.detail, en, en ? "The transcript could not be downloaded." : "Não foi possível baixar a transcrição.")); }
      const url = URL.createObjectURL(await response.blob()), link = document.createElement("a");
      link.href = url; link.download = `${symbol}-${label(q).replace(" ", "")}-${en ? "transcript" : "transcricao"}.pdf`; link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { setJobError((e as Error).message); } finally { setJob(null); }
  };

  // The official release, found by the same search New analysis runs; it opens in a new tab and its link stays on the quarter.
  const release = async (q: Quarter) => {
    if (job) return;
    const tab = q.releaseUrl ? null : window.open("", "_blank");
    if (q.releaseUrl) { window.open(q.releaseUrl, "_blank", "noopener,noreferrer"); return; }
    setJob({ key: keyOf(q), kind: "release" }); setJobError("");
    try {
      const response = await authorized(`/api/assets/${encodeURIComponent(symbol)}/release?year=${q.year}&quarter=${q.quarter}`);
      const body = await response.json().catch(() => ({}));
      if (!response.ok || typeof body.url !== "string" || !body.url.startsWith("https://")) throw new Error(message(body.detail, en, en ? "The release could not be found." : "Não foi possível encontrar o release."));
      setAsset(a => a && { ...a, quarters: a.quarters.map(item => keyOf(item) === keyOf(q) ? { ...item, released: true, releaseUrl: body.url } : item) });
      if (tab) { tab.opener = null; tab.location.href = body.url; }
    } catch (e) { tab?.close(); setJobError((e as Error).message); } finally { setJob(null); }
  };

  const pill = "inline-flex h-9 items-center gap-2 rounded-full px-4 text-sm transition disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#5266eb]";
  const fmtWindow = (t?: string) => t ? new Intl.DateTimeFormat(en ? "en-US" : "pt-BR", view?.from && view.to && toDate(view.to).getTime() - toDate(view.from).getTime() <= 3 * 864e5 ? { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" } : { day: "2-digit", month: "short", year: "numeric" }).format(toDate(t)) : "";
  const q = asset?.quarters.find(item => keyOf(item) === open);
  const saved = (asset?.quarters ?? []).filter(item => item.results || item.call);
  // Every saved analysis of this company, newest quarter first, results before the call.
  const mine = saved.flatMap(item => ([["results", item.results], ["call", item.call]] as const).flatMap(([kind, data]) => data ? [{ item, kind, data }] : []))
    .sort((a, b) => b.item.year - a.item.year || b.item.quarter - a.item.quarter);
  const running = (kind: Job["kind"]) => job?.key === open && job.kind === kind;
  const groups = ([["results", en ? "Results" : "Resultados", FileText], ["call", en ? "Earnings calls" : "Calls", Mic]] as const).map(([kind, title, Icon]) => {
    const items = saved.filter(item => item[kind]);
    return <div key={kind}>
      <h4 className="flex items-center gap-2 text-sm font-medium"><Icon size={15} aria-hidden="true" className="text-[#70707d]" />{title}<span className="text-[#70707d]">{items.length}</span></h4>
      {items.length === 0 ? <p className="mt-2 text-sm text-[#70707d]">{en ? "No saved analysis yet." : "Nenhuma análise salva ainda."}</p>
        : <div className="mt-2 divide-y divide-[#ededf0] rounded-xl border border-[#ededf0]">{items.map(item => {
          const data = item[kind]!, h = data.highlights as ResultsHighlights & CallHighlights;
          return <details key={keyOf(item)} className="group">
            <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-sm [&::-webkit-details-marker]:hidden">
              <ChevronRight size={16} aria-hidden="true" className="shrink-0 text-[#70707d] transition group-open:rotate-90" />
              <span className="flex-1">{label(item)}</span>
              {kind === "results" && h.score != null && <AiScore value={h.score} en={en} />}
              {kind === "call" && h.tone && <span className="rounded-full bg-[#f0f0f3] px-2 py-0.5 text-xs text-[#4a4a57]">{en ? "Tone" : "Tom"}: {h.tone}</span>}
            </summary>
            <div className="px-4 pb-4">
              <ul className="list-disc space-y-1 pl-5 text-sm leading-6">{h.points.map(p => <li key={p}>{p}</li>)}</ul>
              {kind === "results" && h.verdict && <p className="mt-2 flex gap-2 text-sm text-[#4a4a57]"><Sparkles size={15} aria-hidden="true" className="mt-1 shrink-0 text-[#5266eb]" />{h.verdict}</p>}
              {onOpenAnalysis && <button type="button" onClick={() => onOpenAnalysis(data.analysisId)} className="mt-3 text-sm text-[#5266eb] hover:underline">{en ? "Open analysis" : "Abrir análise"}</button>}
            </div>
          </details>;
        })}</div>}
    </div>;
  });

  return <div className="-mx-4 -mb-4 min-h-full bg-white p-4 text-[#1e1e2a] md:-m-8 md:p-8">
    <div className="mx-auto max-w-[1600px] pb-20">
      {/* The bar sticks to the very top of the scrolling area, whose padding would otherwise leave a strip of page above it. */}
      <nav aria-label={en ? "Asset sections" : "Seções do ativo"} className="sticky -top-4 z-20 -mx-4 -mt-4 border-b border-[#ededf0] bg-white px-4 md:-top-8 md:-mx-8 md:-mt-8 md:px-8">
        <div className="flex items-center gap-3 overflow-x-auto no-scrollbar sm:gap-4">
          <button type="button" onClick={onBack} aria-label={en ? `Back to ${backLabel ?? "Portfolio"}` : `Voltar para ${backLabel ?? "Carteira"}`} title={en ? `Back to ${backLabel ?? "Portfolio"}` : `Voltar para ${backLabel ?? "Carteira"}`} className="-ml-1 grid h-10 w-10 shrink-0 place-items-center rounded-full text-[#1e1e2a] transition hover:bg-[#f0f0f3] focus-visible:outline-2 focus-visible:outline-[#5266eb]"><ArrowLeft size={20} aria-hidden="true" /></button>
          <h1 className="flex shrink-0 items-center gap-2.5 py-2"><Avatar symbol={symbol} large flag /><span className="rounded-lg bg-[#f0f0f3] px-2.5 py-1 text-sm font-semibold tracking-wide">{symbol}</span></h1>
          <AssetSearch symbol={symbol} onOpen={onOpenAsset} />
          <span aria-hidden="true" className={`h-8 w-px shrink-0 bg-[#ededf0] ${styles.sep}`} />
          {NAV.map(([id, pt, enName, Icon]) => { const on = section === id; return <button key={id} type="button" aria-current={on ? "true" : undefined} onClick={() => goTo(id)} className={`relative flex shrink-0 flex-col items-center gap-0.5 px-3 py-2.5 text-xs transition focus-visible:outline-2 focus-visible:outline-[#5266eb] ${styles.tab} ${on ? "text-[#3b4bc8]" : "text-[#70707d] hover:text-[#1e1e2a]"}`}><Icon size={18} aria-hidden="true" />{en ? enName : pt}{on && <span aria-hidden="true" className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-[#5266eb]" />}</button>; })}
          <select className={styles.select} aria-label={en ? "Go to section" : "Ir para a seção"} value={section} onChange={e => goTo(e.target.value)}>{NAV.map(([id, pt, enName]) => <option key={id} value={id}>{en ? enName : pt}</option>)}</select>
        </div>
      </nav>

      {error && <p role="alert" className="mt-6 rounded-xl border border-[#f3c9c9] bg-[#fdf3f3] p-4 text-sm text-[#a12b2b]">{error} <button type="button" onClick={load} className="ml-2 font-medium underline">{en ? "Try again" : "Tentar de novo"}</button></p>}
      {!asset && !error && <p className="mt-10 flex items-center gap-2 text-sm text-[#70707d]"><Loader2 size={16} className="animate-spin" aria-hidden="true" />{en ? "Loading…" : "Carregando…"}</p>}

      {asset && <div className="mt-6 grid grid-cols-[minmax(0,1fr)] gap-6">
        <div id="sec-about" className="grid scroll-mt-24 grid-cols-1 gap-3"><Card title={en ? "About" : "Sobre"}><About symbol={symbol} profile={profile} en={en} rating={<UserRating key={symbol} symbol={symbol} authorized={authorized} en={en} />} favorite={<FavoriteButton key={symbol} symbol={symbol} name={displayName(profile?.name) || symbol} authorized={authorized} en={en} />} /></Card>
          <AboutFacts profile={profile} en={en} marketCap={asset.multiples.marketCap} currency={asset.quote.currency} /></div>

        <div id="sec-quote" className="scroll-mt-24"><Card title={en ? "Quote" : "Cotação"}>
          <p className="flex flex-wrap items-baseline gap-x-3 text-[34px] leading-tight"><Money value={asset.quote.price} currency={asset.quote.currency} /><Pill value={view && view.change != null ? view.change : asset.quote.changePercent} /></p>
          <p className="mt-2 text-xs text-[#70707d]">{asset.quote.price == null ? (en ? "No quote available right now." : "Sem cotação disponível agora.") : view?.zoomed ? `${fmtWindow(view.from)} – ${fmtWindow(view.to)}` : RANGE_NAMES(en)[view ? view.range : "5y"]}</p>
          <PriceChart symbol={symbol} authorized={authorized} en={en} fallback={asset.quote.points} onWindow={setView} />
        </Card></div>

        <div id="sec-multiples" className="grid scroll-mt-24 grid-cols-1 gap-6"><Card title={en ? "Multiples" : "Múltiplos"}><MultiplesCard asset={asset} symbol={symbol} authorized={authorized} en={en} /></Card>
          <Card title={en ? "EPS and price" : "LPA e cotação"}><EpsPriceChart symbol={symbol} authorized={authorized} en={en} currency={asset.quote.currency} /></Card></div>

        <div id="sec-table" className="scroll-mt-24"><Card title={en ? "Statements" : "Demonstrativos"}><StatementsTable symbol={symbol} authorized={authorized} en={en} onUpgrade={onUpgrade} /></Card></div>

        <div id="sec-charts" className="scroll-mt-24"><Card title={en ? "Charts and KPIs" : "Gráficos e KPIs"}><AssetCharts symbol={symbol} authorized={authorized} en={en} onUpgrade={onUpgrade} /></Card></div>

        <div id="sec-results" className="scroll-mt-24"><Card title={en ? "Latest results" : "Últimos resultados"}>
          <div role="tablist" aria-label={en ? "Quarters" : "Trimestres"} className="-mx-1 flex gap-2 overflow-x-auto px-1 pb-1 no-scrollbar">
            {/* New analysis sits right after the newest quarter, so it shows without scrolling. A real link: a right click or
                Ctrl/Cmd+click opens New analysis in a new tab with this company typed in. */}
            {asset.quarters.map((item, i) => <Fragment key={keyOf(item)}><button type="button" role="tab" aria-selected={open === keyOf(item)} onClick={() => { setOpen(keyOf(item)); setJobError(""); }}
              className={`min-w-[92px] shrink-0 rounded-xl border px-3 py-2.5 text-left transition ${open === keyOf(item) ? "border-[#5266eb] bg-[#f3f4fe]" : "border-[#e6e6eb] hover:bg-[#f7f7f9]"}`}>
              <span className="block text-base">{label(item)}</span>
              <span className="block text-xs text-[#70707d]">{item.results || item.call ? (en ? "Analyzed" : "Analisado") : item.released ? (en ? "Released" : "Divulgado") : (en ? "Check release" : "A confirmar")}</span>
            </button>
            {i === 0 && onNewAnalysis && <a href={`/${locale}/dashboard?view=new&company=${encodeURIComponent(symbol)}`} onClick={e => { if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return; e.preventDefault(); onNewAnalysis({ name: profile?.name || symbol, ticker: symbol, market: /^([A-Z]{4}|B3SA)\d{1,2}$/.test(symbol) ? "B3" : "Nasdaq" }); }}
              className="flex min-w-[124px] shrink-0 items-center gap-2 rounded-xl border border-dashed border-[#c9d0f7] px-3 py-2.5 text-left text-[#3b4bc8] transition hover:bg-[#f5f6fe]">
              <Plus size={18} aria-hidden="true" className="shrink-0" /><span><span className="block text-sm font-medium">{en ? "New analysis" : "Nova análise"}</span><span className="block text-xs text-[#70707d]">{en ? "Any quarter or a PDF" : "Outro trimestre ou PDF"}</span></span>
            </a>}</Fragment>)}
          </div>
          {q && <div role="tabpanel" className="mt-4 border-t border-[#ededf0] pt-4">
            {/* Two groups with room between them: analyses on top, documents below; one column on phones. */}
            <div className="grid gap-4 sm:grid-cols-2 sm:gap-6">
              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-[#70707d]">{en ? "Analyze with AI" : "Analisar com IA"}</p>
                <div className="mt-2 grid gap-2">
                  <button type="button" disabled={!!job} onClick={() => void analyze(q, "results")} className={`${pill} h-11 justify-center bg-[#5266eb] text-white hover:bg-[#4255d6]`}>{running("results") ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <FileText size={16} aria-hidden="true" />}{q.results ? (en ? "Analyze results again" : "Reanalisar resultado") : (en ? "Analyze results" : "Analisar resultado")}</button>
                  <button type="button" disabled={!!job} onClick={() => void analyze(q, "call")} className={`${pill} h-11 justify-center bg-[#eef0fd] text-[#3b4bc8] hover:bg-[#e3e7fc]`}>{running("call") ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Mic size={16} aria-hidden="true" />}{q.call ? (en ? "Analyze call again" : "Reanalisar call") : (en ? "Analyze call" : "Analisar call")}</button>
                </div>
              </div>
              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-[#70707d]">{en ? "Documents" : "Documentos"}</p>
                <div className="mt-2 grid gap-2">
                  <button type="button" disabled={!!job} onClick={() => void release(q)} className={`${pill} h-11 justify-center border border-[#e6e6eb] text-[#1e1e2a] hover:bg-[#f7f7f9]`}>{running("release") ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : q.releaseUrl ? <ExternalLink size={16} aria-hidden="true" /> : <Download size={16} aria-hidden="true" />}{q.releaseUrl ? (en ? "Open official release" : "Abrir release oficial") : (en ? "Download release" : "Baixar release")}</button>
                  <button type="button" disabled={!!job} onClick={() => void download(q)} className={`${pill} h-11 justify-center border border-[#e6e6eb] text-[#1e1e2a] hover:bg-[#f7f7f9]`}>{running("transcript") ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Download size={16} aria-hidden="true" />}{en ? "Download transcript" : "Baixar transcrição"}</button>
                </div>
              </div>
            </div>
            {job && job.key === open && (job.kind === "results" || job.kind === "call") && <p className="mt-3 text-xs text-[#70707d]">{en ? "This takes a few minutes and uses one analysis from your plan. Keep this page open." : "Leva alguns minutos e usa uma análise do seu plano. Mantenha a página aberta."}</p>}
            {job && job.key === open && (job.kind === "release" || job.kind === "transcript") && <p className="mt-3 text-xs text-[#70707d]">{en ? "Searching for the document. This can take up to a couple of minutes." : "Procurando o documento. Pode levar até uns dois minutos."}</p>}
            {jobError && <p role="alert" className="mt-3 text-sm text-[#a12b2b]">{jobError}</p>}
          </div>}
          <div className="mt-5 border-t border-[#ededf0] pt-4">
            <h3 className="text-sm font-medium">{en ? `Your analyses of ${symbol}` : `Suas análises de ${symbol}`}</h3>
            {mine.length === 0 ? <p className="mt-2 text-sm text-[#70707d]">{en ? "You have no saved analysis of this company yet. Pick a quarter above to analyze it." : "Você ainda não tem análise salva desta empresa. Escolha um trimestre acima para analisar."}</p>
              : <ul className="mt-2 divide-y divide-[#ededf0] rounded-xl border border-[#ededf0]">{mine.map(({ item, kind, data }) => <li key={`${keyOf(item)}-${kind}`}>
                <button type="button" disabled={!onOpenAnalysis} onClick={() => onOpenAnalysis?.(data.analysisId)} className="flex w-full items-center gap-3 px-4 py-3 text-left text-sm transition hover:bg-[#f7f7f9] disabled:cursor-default disabled:hover:bg-transparent focus-visible:outline-2 focus-visible:outline-[#5266eb]">
                  {kind === "call" ? <Mic size={16} aria-hidden="true" className="shrink-0 text-[#70707d]" /> : <FileText size={16} aria-hidden="true" className="shrink-0 text-[#70707d]" />}
                  <span className="min-w-0 flex-1"><span className="block font-medium">{label(item)} · {kind === "call" ? (en ? "Earnings call" : "Call") : (en ? "Results" : "Resultado")}</span>
                    {data.highlights.points[0] && <span className="mt-0.5 block truncate text-xs text-[#70707d]">{data.highlights.points[0]}</span>}</span>
                  {kind === "results" && "score" in data.highlights && data.highlights.score != null && <span className="shrink-0"><AiScore value={data.highlights.score} en={en} /></span>}
                  {onOpenAnalysis && <span className="shrink-0 text-xs text-[#5266eb]">{en ? "Open" : "Abrir"}</span>}
                </button>
              </li>)}</ul>}
          </div>
        </Card></div>

        <div id="sec-highlights" className="scroll-mt-24"><Card title={en ? "Saved highlights" : "Destaques salvos"}>
          {saved.length === 0 ? <p className="text-sm text-[#70707d]">{en ? "Run a results or call analysis above and its highlights stay saved here." : "Rode a análise do resultado ou da call acima e os destaques ficam salvos aqui."}</p>
            : <div className="grid items-start gap-5 lg:grid-cols-2">{groups}</div>}
        </Card></div>

        {FULL_REPORTS_ENABLED && <div id="sec-reports" className="scroll-mt-24"><Card title={en ? "Full reports" : "Relatórios completos"}><ReportsSection symbol={symbol} authorized={authorized} en={en} locale={locale} /></Card></div>}
      </div>}
    </div>
  </div>;
}
