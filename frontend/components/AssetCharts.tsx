"use client";

import { useEffect, useRef, useState } from "react";
import { Loader2, Maximize2, X } from "lucide-react";
import PeriodChart, { LineKey, type ChangeLine } from "./PeriodChart";
import { change, earlier, everyPeriod, firstShown, known, shortValues, unevenQuarters } from "../lib/periodChange";

type Authorized = (path: string, init?: RequestInit) => Promise<Response>;
type Period = "annual" | "quarterly";
type Unit = "money" | "pct" | "count" | "volume";
type Limited = { shown: number; total: number } | null | undefined;
type ResultId = "revenue" | "ebitda" | "netIncome" | "freeCash" | "ebitdaMargin" | "netMargin" | "roe" | "equity";
type Row = { end: string; ttm?: boolean; gap?: boolean; fiscalYear?: number; fiscalQuarter?: number } & Partial<Record<ResultId, number | null>>;
type Statements = { key: string; rows: Row[]; currency: string; pending: boolean; financial?: boolean; failed?: boolean; limited?: Limited };
export type Kpi = { id: string; pt: string; en: string; unit: Unit; currency: string | null; unitLabel: string | null; goodUp: boolean | null; rounded: boolean | null; notePt: string | null; noteEn: string | null; points: { year: number; quarter: number; value: number | null; yoy?: number }[] };
type Kpis = { symbol: string; kpis: Kpi[]; limited?: Limited; releaseUrl?: string | null };

// In order of interest: the first six the company has are shown, so a bank without EBITDA gets ROE and equity instead.
const RESULTS: [ResultId, string, string, Unit][] = [["revenue", "Receita líquida", "Net revenue", "money"], ["ebitda", "EBITDA", "EBITDA", "money"], ["netIncome", "Lucro líquido", "Net income", "money"], ["freeCash", "Fluxo de caixa livre", "Free cash flow", "money"], ["ebitdaMargin", "Margem EBITDA", "EBITDA margin", "pct"], ["netMargin", "Margem líquida", "Net margin", "pct"], ["roe", "ROE", "ROE", "pct"], ["equity", "Patrimônio líquido", "Equity", "money"]];
const SHOWN: Record<Period, number> = { annual: 10, quarterly: 12 };
const KPI_COLOR = "#5266eb", RESULT_COLOR = "#1f8a5c";
type Options = { values: boolean; yoy: boolean; qoq: boolean };
const NONE: Options = { values: false, yoy: false, qoq: false };
type Changes = { yoy: (number | null)[]; qoq: (number | null)[] | null };  // no quarter on quarter change between years
const OPTIONS_KEY = "finanalyser.charts.options";
const LINES = { yoy: "#c2610c", qoq: "#b0338f" };

function formatter(unit: Unit, currency: string | null, unitLabel: string | null, en: boolean, digits = 1) {
  const locale = en ? "en-US" : "pt-BR";
  return (v: number | null) => !known(v) ? "—"
    : unit === "pct" ? `${new Intl.NumberFormat(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v)}%`
    : unit === "money" ? new Intl.NumberFormat(locale, { style: "currency", currency: currency || "BRL", notation: "compact", maximumSignificantDigits: 3 }).format(v)
    : `${new Intl.NumberFormat(locale, Math.abs(v) >= 1e6 ? { notation: "compact", maximumSignificantDigits: 3 } : { maximumFractionDigits: 2 }).format(v)}${unitLabel ? ` ${unitLabel}` : ""}`;
}

function OptionChips({ options, setOptions, quarterly, en }: { options: Options; setOptions: (o: Options) => void; quarterly: boolean; en: boolean }) {
  const chip = (id: keyof Options, text: string, title: string) => <button key={id} type="button" aria-pressed={options[id]} aria-label={title} title={title} onClick={() => setOptions({ ...options, [id]: !options[id] })}
    className={`inline-flex h-10 items-center gap-2 rounded-lg border px-3 text-sm transition focus-visible:outline-2 focus-visible:outline-[#5266eb] ${options[id] ? "border-[#5266eb] bg-[#f5f6fe] text-[#1e1e2a]" : "border-[#e6e6eb] bg-white text-[#70707d]"}`}>{id !== "values" && <LineKey color={LINES[id]} dashed={id === "qoq"} />}{text}</button>;
  return <div role="group" aria-label={en ? "Show on the charts" : "Mostrar nos gráficos"} className="flex flex-wrap gap-2">
    {chip("values", en ? "Values" : "Valores", en ? "Values on the columns" : "Valores sobre as colunas")}
    {chip("yoy", "YoY", en ? "Change from a year before (YoY)" : "Variação em 1 ano (YoY)")}
    {quarterly && chip("qoq", "QoQ", en ? "Change from the quarter before (QoQ)" : "Variação contra o trimestre anterior (QoQ)")}
  </div>;
}

type CardProps = { title: string; note?: string | null; labels: string[]; values: (number | null)[]; changes: Changes; noChange?: string | null; unit: Unit; currency: string | null; unitLabel?: string | null; goodUp?: boolean | null; digits?: number; color: string; options: Options; setOptions?: (o: Options) => void; en: boolean };

// The newest value with its changes, and the chart. Picking a period on the chart puts that period in their place.
// Without a way to set the options, as on the landing page, the card stands alone and doesn't expand.
function ChartCard(props: CardProps) {
  const [open, setOpen] = useState(false);
  const { title, en } = props;
  return <li className="min-w-0 rounded-xl border border-[#ededf0] p-4">
    <Chart {...props} button={props.setOptions && <button type="button" onClick={() => setOpen(true)} aria-label={en ? `Expand ${title}` : `Ampliar ${title}`} title={en ? "Expand" : "Ampliar"} className={ICON}><Maximize2 size={16} aria-hidden="true" /></button>} />
    {open && <Expanded title={title} onClose={() => setOpen(false)}><Chart {...props} tall button={<button type="button" onClick={e => e.currentTarget.closest("dialog")?.close()} aria-label={en ? "Close" : "Fechar"} className={ICON}><X size={20} aria-hidden="true" /></button>} /></Expanded>}
  </li>;
}

const ICON = "-mr-3 -mt-3 inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-[#70707d] transition hover:bg-[#f0f0f3] focus-visible:outline-2 focus-visible:outline-[#5266eb]";

// Only the chart on the screen. The browser's own full screen doesn't exist for this on iPhones; a modal dialog does.
function Expanded({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => { const el = box.current; if (el && !el.open) el.showModal(); }, []);
  return <dialog ref={box} aria-label={title} onClose={onClose} className="fixed inset-0 m-0 h-dvh max-h-none w-screen max-w-none flex-col overflow-y-auto overscroll-contain bg-white p-4 text-[#1e1e2a] open:flex sm:p-6">{children}</dialog>;
}

function Chart({ title, note, labels, values, changes, noChange, unit, currency, unitLabel = null, goodUp = true, digits = 1, color, options, setOptions, en, button, tall }: CardProps & { button: React.ReactNode; tall?: boolean }) {
  const [at, setAt] = useState<number | null>(null);
  const show = formatter(unit, currency, unitLabel, en, digits), tag = formatter(unit, currency, null, en, digits), points = unit === "pct", quarterly = !!changes.qoq;
  // The twelve-month column closes the drawing, but the headline is the last full period.
  const last = values.length - (labels[labels.length - 1] === "12m" || labels[labels.length - 1] === "LTM" ? 2 : 1), i = at != null && at < values.length ? at : last;
  const places = points ? digits : 1, plain = new Intl.NumberFormat(en ? "en-US" : "pt-BR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const said = (id: "yoy" | "qoq") => { const v = changes[id]?.[i];
    if (!known(v)) return null;
    const text = `${new Intl.NumberFormat(en ? "en-US" : "pt-BR", { signDisplay: "exceptZero", minimumFractionDigits: places, maximumFractionDigits: places }).format(v)}${points ? (en ? " pp" : " p.p.") : "%"}`;
    const tone = goodUp == null || Math.abs(v) < (places > 1 ? 0.005 : 0.05) ? "text-[#70707d]" : (v > 0) === goodUp ? "text-[#1f8a4c]" : "text-[#b83535]";
    return <span key={id} className={`text-xs font-medium tabular-nums ${tone}`}>{text} <span className="font-normal text-[#70707d]">{id === "yoy" ? (en ? "YoY" : "em 1 ano") : (en ? "QoQ" : "em 1 tri")}</span></span>; };
  const wanted = (["yoy", "qoq"] as const).filter(id => options[id] && changes[id]);
  const lines: ChangeLine[] = wanted.filter(id => changes[id]!.some(known)).map(id => ({ name: id === "yoy" ? "YoY" : "QoQ", color: LINES[id], dashed: id === "qoq", values: changes[id]!, digits: places, points }));
  const missing = wanted.filter(id => !changes[id]!.some(known)).map(id => id === "yoy" ? "YoY" : "QoQ");
  // Why a line is missing, or has holes.
  const late = changes.yoy.findIndex(known), begun = values.findIndex(known);
  const why = missing.length > 0 && noChange ? noChange
    : wanted.length > 0 && !points && values.some(v => known(v) && v <= 0) ? (en ? "No change is shown from or into a negative number: the percentage would mislead." : "Sem variação quando um dos números é negativo: o percentual enganaria.")
    : late > begun && begun >= 0 && options.yoy ? (en ? `No YoY before ${labels[late]}: the number of a year earlier is missing.` : `Sem YoY antes do ${labels[late]}: falta o número de um ano antes.`)
    : missing.length > 0 ? (en ? `No earlier period to compare for ${missing.join(" and ")}.` : `Sem período anterior para comparar no ${missing.join(" e no ")}.`) : null;
  const short = points ? { texts: values.map(v => known(v) ? plain.format(v) : ""), scale: "" } : shortValues(values, en);
  // Few columns have room for their numbers, and columns of almost the same height say nothing without them.
  const nums = values.filter(known), alike = nums.length > 1 && Math.min(...nums) > 0.95 * Math.max(...nums);
  const symbol = unit === "money" ? new Intl.NumberFormat(en ? "en-US" : "pt-BR", { style: "currency", currency: currency || "BRL" }).formatToParts(1).find(p => p.type === "currency")?.value : null;
  const units = [symbol, short.scale, unitLabel].filter(Boolean).join(" ") || (points ? "%" : "");
  return <>
    <div className="flex flex-wrap items-start gap-x-4">
      <div className="min-w-0 flex-1">
        <h5 className={tall ? "text-lg leading-6" : "text-sm font-medium leading-5"}>{title}</h5>
        <p className="mt-1 flex flex-wrap items-baseline gap-x-2"><span className={`tabular-nums ${tall ? "text-2xl" : "text-xl"}`}>{show(values[i] ?? null)}</span><span className="text-xs text-[#70707d]">{labels[i]}</span></p>
        <p className="flex min-h-4 flex-wrap gap-x-3">{said("yoy")}{options.qoq && said("qoq")}</p>
      </div>
      {tall && setOptions && <div className="max-sm:order-last max-sm:mt-3 max-sm:w-full"><OptionChips options={options} setOptions={setOptions} quarterly={quarterly} en={en} /></div>}
      {button}
    </div>
    <PeriodChart label={title} labels={labels} values={values} color={color} en={en} full={values.map(tag)} short={short.texts} units={units} tagged={options.values || values.length <= 4 || alike} changes={lines} at={at} onPick={setAt} tall={tall} />
    {why && <p className="mt-2 text-xs leading-5 text-[#70707d]">{why}</p>}
    {note && <p className="mt-2 text-xs leading-5 text-[#70707d]">{note}</p>}
  </>;
}

const GRID = "mt-3 grid grid-cols-[repeat(auto-fill,minmax(min(100%,max(260px,30%)),1fr))] gap-3";
const quarterName = (year: number, quarter: number, en: boolean) => en ? `Q${quarter} ${String(year).slice(2)}` : `${quarter}T${String(year).slice(2)}`;

// Every quarter from the first to the last, so one without a number leaves a gap instead of closing the ranks. A figure
// the company rounds hard (2.5 billion) gives no change of ours: it would differ from the one in the release. Where the
// release states the change over a year itself, that is the one shown.
export function KpiCard({ kpi, held = null, options = NONE, setOptions, en }: { kpi: Kpi; held?: string | null; options?: Options; setOptions?: (o: Options) => void; en: boolean }) {
  const at = new Map(kpi.points.map(p => [p.year * 4 + p.quarter - 1, p.value])), first = Math.min(...at.keys()), last = Math.max(...at.keys());
  const stated = new Map(kpi.points.map(p => [p.year * 4 + p.quarter - 1, p.yoy])), every = Array.from({ length: last - first + 1 }, (_, i) => first + i);
  const slots = every.slice(firstShown(every.map(s => at.get(s)), every.map(s => known(stated.get(s)) || (!kpi.rounded && known(at.get(s)) && known(at.get(s - 4))))));
  const since = (back: number) => slots.map(s => back === 4 && known(stated.get(s)) ? stated.get(s)! : kpi.rounded ? null : change(at.get(s), at.get(s - back), kpi.unit === "pct"));
  // Percentages keep the decimals the company publishes, so 1.02% and 0.97% don't both read as 1.0%.
  const digits = Math.min(2, Math.max(1, ...kpi.points.map(p => String(p.value).split(".")[1]?.length ?? 0)));
  return <ChartCard title={en ? kpi.en : kpi.pt} note={en ? kpi.noteEn : kpi.notePt} labels={slots.map(s => quarterName(Math.floor(s / 4), s % 4 + 1, en))} values={slots.map(s => at.get(s) ?? null)} changes={{ yoy: since(4), qoq: since(1) }} noChange={kpi.rounded ? (en ? "The company rounds this number, so its change would not be exact." : "A empresa arredonda este número, então a variação não seria exata.") : held}
    unit={kpi.unit} currency={kpi.currency} unitLabel={kpi.unitLabel} goodUp={kpi.goodUp} digits={digits} color={KPI_COLOR} options={options} setOptions={setOptions} en={en} />;
}

/** Charts after the statements: the company's operating KPIs, by quarter, then its main results. The server already
 * cuts both to what the account's plan shows. */
export default function AssetCharts({ symbol, authorized, en, onUpgrade }: { symbol: string; authorized: Authorized; en: boolean; onUpgrade?: () => void }) {
  const [period, setPeriod] = useState<Period>("quarterly");
  const [statements, setStatements] = useState<Statements | null>(null), [operating, setOperating] = useState<Kpis | null>(null);
  // Kept in the browser, so the choice goes along from one company to the next.
  const [options, choose] = useState<Options>(() => {
    try { const kept = JSON.parse(window.localStorage.getItem(OPTIONS_KEY) || "null"); return { values: !!kept?.values, yoy: !!kept?.yoy, qoq: !!kept?.qoq }; } catch { return NONE; }
  });
  const setOptions = (next: Options) => { choose(next); try { window.localStorage.setItem(OPTIONS_KEY, JSON.stringify(next)); } catch { /* private mode: the choice lasts this visit */ } };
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
  const full: Row[] = everyPeriod((data?.rows ?? []).filter(r => !r.ttm), period === "quarterly").slice(-SHOWN[period]), rows = [...full, ...(data?.rows ?? []).filter(r => r.ttm)];
  const labels = rows.map(r => r.ttm ? (en ? "LTM" : "12m") : period === "annual" ? r.end.slice(0, 4) : r.fiscalQuarter && r.fiscalYear ? quarterName(r.fiscalYear, r.fiscalQuarter, en) : `${r.end.slice(5, 7)}/${r.end.slice(2, 4)}`);
  // Compared with every row the server sent, so the first columns have their changes too.
  const since = (back: "yoy" | "qoq", id: ResultId, unit: Unit) => rows.map(r => change(r[id], earlier(data?.rows ?? [], r, back)?.[id], unit === "pct"));
  const start = (id: ResultId) => firstShown(full.map(r => r[id]), full.map(r => known(r[id]) && known(earlier(data?.rows ?? [], r, "yoy")?.[id])));
  const weeks = period === "quarterly" ? unevenQuarters(rows.filter(r => !r.gap)) : null;
  // A bank's cash flow is its clients' money coming and going, not a result, so it stays out there.
  const bank = data?.financial ?? !rows.some(r => known(r.ebitda));
  const ownRoe = kpis?.kpis.some(k => /\bROA?E\b/.test(k.pt));  // the company's own, computed its way, is enough
  const cards = RESULTS.filter(([id]) => rows.filter(r => known(r[id])).length > 1 && !(bank && id === "freeCash") && !(id === "roe" && ownRoe)).slice(0, 6);
  const limited = data?.limited || kpis?.limited;
  const held = en ? "The change over a year needs 5 quarters, and the free plan shows 3." : "A variação em 1 ano precisa de 5 trimestres, e o plano grátis mostra 3.";
  return <div className="grid gap-7">
    {!!kpis?.kpis.length && <section>
      <div className="flex flex-wrap items-center justify-between gap-3"><h4 className="text-sm font-medium">{kpis.kpis.every(k => k.pt.startsWith("Receita: ")) ? (en ? "Revenue by business, by quarter" : "Receita por negócio, por trimestre") : (en ? "Operating KPIs, by quarter" : "KPIs operacionais, por trimestre")}</h4>
        <OptionChips options={options} setOptions={setOptions} quarterly en={en} /></div>
      <ul className={GRID}>{kpis.kpis.map(kpi => <KpiCard key={kpi.id} kpi={kpi} held={kpis.limited && options.yoy ? held : null} options={options} setOptions={setOptions} en={en} />)}</ul>
      <p className="mt-3 text-xs text-[#70707d]">{en ? "Numbers from the company's official releases." : "Números dos releases oficiais da empresa."}{kpis.releaseUrl && <> <a href={kpis.releaseUrl} target="_blank" rel="noopener noreferrer" className="text-[#3b4bc8] hover:underline">{en ? "Open the latest one" : "Abrir o mais recente"}</a></>}</p>
    </section>}
    <section>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h4 className="text-sm font-medium">{en ? "Results" : "Resultados"}</h4>
        <div className="flex flex-wrap items-center gap-2"><div role="group" aria-label={en ? "Period of the charts" : "Período dos gráficos"} className="inline-flex rounded-lg bg-[#f4f4f7] p-1">
          {(["annual", "quarterly"] as const).map(p => <button key={p} type="button" aria-pressed={period === p} onClick={() => setPeriod(p)} className={`inline-flex h-8 items-center rounded-md px-3 text-sm transition focus-visible:outline-2 focus-visible:outline-[#5266eb] ${period === p ? "bg-white text-[#1e1e2a] shadow-sm" : "text-[#70707d]"}`}>{p === "annual" ? (en ? "Annual" : "Anual") : (en ? "Quarterly" : "Trimestral")}</button>)}
        </div><OptionChips options={options} setOptions={setOptions} quarterly={period === "quarterly"} en={en} /></div>
      </div>
      {!data || !kpis || (data.pending && !rows.length) ? <p className="mt-4 flex items-center gap-2 text-sm text-[#70707d]"><Loader2 size={16} className="animate-spin" aria-hidden="true" />{en ? "Loading…" : "Carregando…"}</p>
        : !cards.length ? <p className="mt-4 text-sm text-[#70707d]">{data.failed ? (en ? "Could not load the charts right now." : "Não foi possível carregar os gráficos agora.") : (en ? "Not enough history for charts yet." : "Ainda não há histórico suficiente para os gráficos.")}</p>
        : <ul className={GRID}>{cards.map(([id, pt, enName, unit]) => ({ id, pt, enName, unit, from: start(id) })).map(({ id, pt, enName, unit, from }) => <ChartCard key={id} title={en ? enName : pt} noChange={period === "quarterly" && data.limited && options.yoy ? held : null} labels={labels.slice(from)} values={rows.slice(from).map(r => r[id] ?? null)} changes={{ yoy: since("yoy", id, unit).slice(from), qoq: period === "quarterly" ? since("qoq", id, unit).slice(from) : null }} unit={unit} currency={data.currency} color={RESULT_COLOR} options={options} setOptions={setOptions} en={en} />)}</ul>}
      {weeks && options.qoq && <p className="mt-3 text-xs text-[#70707d]">{en ? `This company's quarters run from ${weeks[0]} to ${weeks[1]} weeks, which moves the QoQ change.` : `Os trimestres desta empresa têm de ${weeks[0]} a ${weeks[1]} semanas, e isso mexe na variação QoQ.`}</p>}
    </section>
    {limited && <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-[#f3f4fe] px-3 py-2.5 text-sm text-[#3b4bc8]">
      <span>{en ? "The free plan shows the newest periods in the charts. Premium shows the whole history." : "No plano grátis, os gráficos mostram os períodos mais recentes. No Premium, todo o histórico."}</span>
      {onUpgrade && <button type="button" onClick={onUpgrade} className="rounded-lg bg-[#5266eb] px-3 py-1.5 text-xs font-medium text-white transition hover:bg-[#4255d6]">{en ? "See Premium" : "Ver o Premium"}</button>}
    </div>}
  </div>;
}
