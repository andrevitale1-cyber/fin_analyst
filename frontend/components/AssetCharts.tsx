"use client";

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import HistoryChart from "./HistoryChart";

type Authorized = (path: string, init?: RequestInit) => Promise<Response>;
type Period = "annual" | "quarterly";
type Unit = "money" | "pct" | "count" | "volume";
type Limited = { shown: number; total: number } | null | undefined;
type ResultId = "revenue" | "ebitda" | "netIncome" | "freeCash" | "ebitdaMargin" | "netMargin" | "roe" | "equity";
type Row = { end: string; ttm?: boolean; fiscalYear?: number; fiscalQuarter?: number } & Partial<Record<ResultId, number | null>>;
type Statements = { key: string; rows: Row[]; currency: string; pending: boolean; financial?: boolean; failed?: boolean; limited?: Limited };
export type Kpi = { id: string; pt: string; en: string; unit: Unit; currency: string | null; unitLabel: string | null; chart: "bar" | "line"; goodUp: boolean | null; rounded: boolean | null; notePt: string | null; noteEn: string | null; points: { year: number; quarter: number; value: number }[] };
type Kpis = { symbol: string; kpis: Kpi[]; limited?: Limited; releaseUrl?: string | null };

// In order of interest: the first six the company has are shown, so a bank without EBITDA gets ROE and equity instead.
const RESULTS: [ResultId, string, string, Unit][] = [["revenue", "Receita líquida", "Net revenue", "money"], ["ebitda", "EBITDA", "EBITDA", "money"], ["netIncome", "Lucro líquido", "Net income", "money"], ["freeCash", "Fluxo de caixa livre", "Free cash flow", "money"], ["ebitdaMargin", "Margem EBITDA", "EBITDA margin", "pct"], ["netMargin", "Margem líquida", "Net margin", "pct"], ["roe", "ROE", "ROE", "pct"], ["equity", "Patrimônio líquido", "Equity", "money"]];
const SHOWN: Record<Period, number> = { annual: 10, quarterly: 12 };
const KPI_COLOR = "#5266eb", RESULT_COLOR = "#1f8a5c";
const known = (v: number | null | undefined): v is number => v != null && Number.isFinite(v);

function formatter(unit: Unit, currency: string | null, unitLabel: string | null, en: boolean, digits = 1) {
  const locale = en ? "en-US" : "pt-BR";
  return (v: number | null) => !known(v) ? "—"
    : unit === "pct" ? `${new Intl.NumberFormat(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v)}%`
    : unit === "money" ? new Intl.NumberFormat(locale, { style: "currency", currency: currency || "BRL", notation: "compact", maximumSignificantDigits: 3 }).format(v)
    : `${new Intl.NumberFormat(locale, Math.abs(v) >= 1e6 ? { notation: "compact", maximumSignificantDigits: 3 } : { maximumFractionDigits: 2 }).format(v)}${unitLabel ? ` ${unitLabel}` : ""}`;
}

// The newest value, its change from the same period a year before and the chart. Percentages change in points.
function ChartCard({ title, note, labels, values, yearAgo, unit, currency, unitLabel = null, kind, goodUp = true, digits = 1, color, en }: { title: string; note?: string | null; labels: string[]; values: (number | null)[]; yearAgo: number | null; unit: Unit; currency: string | null; unitLabel?: string | null; kind: "bar" | "line"; goodUp?: boolean | null; digits?: number; color: string; en: boolean }) {
  const show = formatter(unit, currency, unitLabel, en, digits);
  let last = values.length - 1;
  // The twelve-month column closes the drawing, but the headline is the last full period.
  if (labels[last] === "12m" || labels[last] === "LTM") last--;
  const now = values[last] ?? null;
  // From a loss, a percentage would mislead, so no change shows.
  const change = !known(now) || !known(yearAgo) ? null : unit === "pct" ? now - yearAgo : yearAgo > 0 ? (now / yearAgo - 1) * 100 : null;
  const text = change == null ? "" : `${new Intl.NumberFormat(en ? "en-US" : "pt-BR", { signDisplay: "exceptZero", minimumFractionDigits: unit === "pct" ? digits : 1, maximumFractionDigits: unit === "pct" ? digits : 1 }).format(change)}${unit === "pct" ? (en ? " pp" : " p.p.") : "%"}`;
  const tone = change == null || goodUp == null || Math.abs(change) < (digits > 1 ? 0.005 : 0.05) ? "text-[#70707d]" : (change > 0) === goodUp ? "text-[#1f8a4c]" : "text-[#b83535]";
  return <li className="min-w-0 rounded-xl border border-[#ededf0] p-4">
    <h5 className="text-sm font-medium leading-5">{title}</h5>
    <p className="mt-1 flex flex-wrap items-baseline gap-x-2"><span className="text-xl tabular-nums">{show(now)}</span><span className="text-xs text-[#70707d]">{labels[last]}</span>
      {text && <span className={`text-xs font-medium tabular-nums ${tone}`}>{text} <span className="font-normal text-[#70707d]">{en ? "YoY" : "em 1 ano"}</span></span>}</p>
    <HistoryChart en={en} label={title} labels={labels} series={[{ points: values.map((value, i) => ({ time: labels[i], value })), color, name: title, format: show, tag: formatter(unit, currency, null, en, digits), kind }]} />
    {note && <p className="mt-2 text-xs leading-5 text-[#70707d]">{note}</p>}
  </li>;
}

const GRID = "mt-3 grid grid-cols-[repeat(auto-fill,minmax(min(100%,max(260px,30%)),1fr))] gap-3";
const quarterName = (year: number, quarter: number, en: boolean) => en ? `Q${quarter} ${String(year).slice(2)}` : `${quarter}T${String(year).slice(2)}`;

// Every quarter from the first to the last, so one without a number leaves a gap instead of closing the ranks. A figure
// the company rounds hard (2.5 billion) gives no yearly change: it would differ from the one in the release.
export function KpiCard({ kpi, en }: { kpi: Kpi; en: boolean }) {
  const at = new Map(kpi.points.map(p => [p.year * 4 + p.quarter - 1, p.value])), first = Math.min(...at.keys()), last = Math.max(...at.keys());
  const slots = Array.from({ length: last - first + 1 }, (_, i) => first + i);
  // Percentages keep the decimals the company publishes, so 1.02% and 0.97% don't both read as 1.0%.
  const digits = Math.min(2, Math.max(1, ...kpi.points.map(p => String(p.value).split(".")[1]?.length ?? 0)));
  return <ChartCard title={en ? kpi.en : kpi.pt} note={en ? kpi.noteEn : kpi.notePt} labels={slots.map(s => quarterName(Math.floor(s / 4), s % 4 + 1, en))} values={slots.map(s => at.get(s) ?? null)} yearAgo={kpi.rounded ? null : at.get(last - 4) ?? null}
    unit={kpi.unit} currency={kpi.currency} unitLabel={kpi.unitLabel} kind={kpi.chart} goodUp={kpi.goodUp} digits={digits} color={KPI_COLOR} en={en} />;
}

/** Charts after the statements: the company's operating KPIs, by quarter, then its main results. The server already
 * cuts both to what the account's plan shows. */
export default function AssetCharts({ symbol, authorized, en, onUpgrade }: { symbol: string; authorized: Authorized; en: boolean; onUpgrade?: () => void }) {
  const [period, setPeriod] = useState<Period>("quarterly");
  const [statements, setStatements] = useState<Statements | null>(null), [operating, setOperating] = useState<Kpis | null>(null);
  const key = `${symbol}:${period}`;
  useEffect(() => {
    let live = true;
    authorized(`/api/assets/${encodeURIComponent(symbol)}/kpis`).then(r => r.ok ? r.json() : Promise.reject(new Error("kpis")))
      .then(body => { if (live) setOperating({ symbol, kpis: Array.isArray(body.kpis) ? body.kpis : [], limited: body.limited, releaseUrl: body.releaseUrl }); })
      .catch(() => { if (live) setOperating({ symbol, kpis: [] }); });
    return () => { live = false; };
  }, [authorized, symbol]);
  useEffect(() => {
    let live = true, tries = 0, timer = 0;
    // As in the table: CVM's files are read in the background, so ask again for up to about ten minutes.
    const ask = () => authorized(`/api/assets/${encodeURIComponent(symbol)}/statements?period=${period}`).then(r => r.ok ? r.json() : Promise.reject(new Error("statements")))
      .then(body => { if (!live) return;
        const again = !!body.pending && ++tries <= 100;
        setStatements({ key, rows: Array.isArray(body.rows) ? body.rows : [], currency: body.currency || "BRL", pending: again, financial: body.financial, limited: body.limited });
        if (again) timer = window.setTimeout(ask, 6000); })
      .catch(() => { if (live) setStatements({ key, rows: [], currency: "BRL", pending: false, failed: true }); });
    ask();
    return () => { live = false; window.clearTimeout(timer); };
  }, [authorized, symbol, period, key]);

  const kpis = operating?.symbol === symbol ? operating : null, data = statements?.key === key ? statements : null;
  const full = (data?.rows ?? []).filter(r => !r.ttm).slice(-SHOWN[period]), rows = [...full, ...(data?.rows ?? []).filter(r => r.ttm)];
  const labels = rows.map(r => r.ttm ? (en ? "LTM" : "12m") : period === "annual" ? r.end.slice(0, 4) : r.fiscalQuarter && r.fiscalYear ? quarterName(r.fiscalYear, r.fiscalQuarter, en) : `${r.end.slice(5, 7)}/${r.end.slice(2, 4)}`);
  const newest = full[full.length - 1];
  const before = newest && full.find(r => Math.abs((Date.parse(newest.end) - Date.parse(r.end)) / 864e5 - 365) <= 15);
  // A bank's cash flow is its clients' money coming and going, not a result, so it stays out there.
  const bank = data?.financial ?? !rows.some(r => known(r.ebitda));
  const ownRoe = kpis?.kpis.some(k => /\bROA?E\b/.test(k.pt));  // the company's own, computed its way, is enough
  const cards = RESULTS.filter(([id]) => rows.filter(r => known(r[id])).length > 1 && !(bank && id === "freeCash") && !(id === "roe" && ownRoe)).slice(0, 6);
  const limited = data?.limited || kpis?.limited;
  return <div className="grid gap-7">
    {!!kpis?.kpis.length && <section>
      <h4 className="text-sm font-medium">{kpis.kpis.every(k => k.pt.startsWith("Receita: ")) ? (en ? "Revenue by business, by quarter" : "Receita por negócio, por trimestre") : (en ? "Operating KPIs, by quarter" : "KPIs operacionais, por trimestre")}</h4>
      <ul className={GRID}>{kpis.kpis.map(kpi => <KpiCard key={kpi.id} kpi={kpi} en={en} />)}</ul>
      <p className="mt-3 text-xs text-[#70707d]">{en ? "Numbers from the company's official releases." : "Números dos releases oficiais da empresa."}{kpis.releaseUrl && <> <a href={kpis.releaseUrl} target="_blank" rel="noopener noreferrer" className="text-[#3b4bc8] hover:underline">{en ? "Open the latest one" : "Abrir o mais recente"}</a></>}</p>
    </section>}
    <section>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h4 className="text-sm font-medium">{en ? "Results" : "Resultados"}</h4>
        <div role="group" aria-label={en ? "Period of the charts" : "Período dos gráficos"} className="inline-flex rounded-lg bg-[#f4f4f7] p-1">
          {(["annual", "quarterly"] as const).map(p => <button key={p} type="button" aria-pressed={period === p} onClick={() => setPeriod(p)} className={`inline-flex h-8 items-center rounded-md px-3 text-sm transition focus-visible:outline-2 focus-visible:outline-[#5266eb] ${period === p ? "bg-white text-[#1e1e2a] shadow-sm" : "text-[#70707d]"}`}>{p === "annual" ? (en ? "Annual" : "Anual") : (en ? "Quarterly" : "Trimestral")}</button>)}
        </div>
      </div>
      {!data || !kpis || (data.pending && !rows.length) ? <p className="mt-4 flex items-center gap-2 text-sm text-[#70707d]"><Loader2 size={16} className="animate-spin" aria-hidden="true" />{en ? "Loading…" : "Carregando…"}</p>
        : !cards.length ? <p className="mt-4 text-sm text-[#70707d]">{data.failed ? (en ? "Could not load the charts right now." : "Não foi possível carregar os gráficos agora.") : (en ? "Not enough history for charts yet." : "Ainda não há histórico suficiente para os gráficos.")}</p>
        : <ul className={GRID}>{cards.map(([id, pt, enName, unit]) => <ChartCard key={id} title={en ? enName : pt} labels={labels} values={rows.map(r => r[id] ?? null)} yearAgo={before?.[id] ?? null} unit={unit} currency={data.currency} kind={unit === "pct" ? "line" : "bar"} color={RESULT_COLOR} en={en} />)}</ul>}
    </section>
    {limited && <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-[#f3f4fe] px-3 py-2.5 text-sm text-[#3b4bc8]">
      <span>{en ? "The free plan shows the newest periods in the charts. Premium shows the whole history." : "No plano grátis, os gráficos mostram os períodos mais recentes. No Premium, todo o histórico."}</span>
      {onUpgrade && <button type="button" onClick={onUpgrade} className="rounded-lg bg-[#5266eb] px-3 py-1.5 text-xs font-medium text-white transition hover:bg-[#4255d6]">{en ? "See Premium" : "Ver o Premium"}</button>}
    </div>}
  </div>;
}
