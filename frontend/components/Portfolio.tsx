"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "@clerk/nextjs";
import { useLocale } from "next-intl";
import { ArrowDownRight, ArrowLeftRight, ArrowUpRight, Building2, CalendarClock, ChevronDown, ChevronRight, Coins, FileText, Globe, Layers, LayoutGrid, Loader2, PieChart, Plus, Repeat, X } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "https://api-finanalyzer.onrender.com";

type AssetClass = "shares" | "funds" | "bdrs" | "stocks";
type Position = { symbol: string; quantity: number; averagePrice: number; currency: string; price: number | null; changePercent: number | null; value: number | null; dayChange: number | null; cost: number | null; gain: number | null; gainPercent: number | null; weight: number | null; assetClass: AssetClass };
type Event = { type: "planned" | "dividend" | "results"; symbol: string; date: string | null; side?: "buy" | "sell"; quantity?: number; price?: number; perShare?: number; amount?: number; currency?: string; year?: number; quarter?: number; url?: string | null };
type Trade = { id: number; symbol: string; side: "buy" | "sell"; status: "executed" | "planned"; quantity: number; price: number; trade_date: string; note: string };
type Data = { summary: { value: number; cost: number; dayChange: number; dayChangePercent: number | null; return12m: number | null; return12mSince: string | null; unpriced: string[]; noHistory: string[] }; positions: Position[]; events: Event[]; transactions: Trade[]; history: { month: string; value: number; invested: number }[] };
type Draft = Omit<Trade, "id" | "quantity" | "price"> & { id?: number; quantity: string; price: string };
type Tab = "summary" | "positions" | "income" | "trades";

// API errors come as "pt / en"; show the reader's half.
const message = (detail: unknown, en: boolean, fallback: string) => typeof detail === "string" ? (detail.split(" / ")[en ? 1 : 0] || detail) : fallback;
const today = () => new Date().toLocaleDateString("en-CA");
const blank = (status: Trade["status"]): Draft => ({ symbol: "", side: "buy", status, quantity: "", price: "", trade_date: today(), note: "" });
const currencyOf = (symbol: string) => /^[A-Z]{4}\d{1,2}$/.test(symbol) ? "BRL" : "USD";
const CLASSES: Record<AssetClass, { pt: string; en: string; color: string; icon: typeof Globe }> = {
  shares: { pt: "Ações", en: "Brazilian stocks", color: "#5266eb", icon: Building2 },
  stocks: { pt: "Stocks (EUA)", en: "US stocks", color: "#2bb3a3", icon: Globe },
  funds: { pt: "FIIs, ETFs e units", en: "REITs, ETFs and units", color: "#f2b441", icon: Layers },
  bdrs: { pt: "BDRs", en: "BDRs", color: "#e0628a", icon: Repeat },
};
const PALETTE = ["#5266eb", "#2bb3a3", "#f2b441", "#e0628a", "#8b5cf6", "#4aa3df", "#9aa0b4"];

// Mercury-style amount: whole part at full size, cents raised and smaller.
function Money({ value, currency = "BRL", signed = false, compact = false, className = "" }: { value: number | null | undefined; currency?: string; signed?: boolean; compact?: boolean; className?: string }) {
  const locale = useLocale();
  if (value == null || !Number.isFinite(value)) return <span className={className}>—</span>;
  const format = new Intl.NumberFormat(locale === "en" ? "en-US" : "pt-BR", { style: "currency", currency, signDisplay: signed ? "exceptZero" : "auto", ...(compact ? { notation: "compact", maximumFractionDigits: 1 } : { minimumFractionDigits: 2, maximumFractionDigits: 2 }) });
  const text = format.format(value);
  if (compact) return <span className={`tabular-nums ${className}`}>{text}</span>;
  const cut = Math.max(text.lastIndexOf(","), text.lastIndexOf("."));
  return <span className={`tabular-nums ${className}`}>{text.slice(0, cut)}<span className="ml-px align-super text-[0.6em]">{text.slice(cut)}</span></span>;
}

function Percent({ value, digits = 2, className = "" }: { value: number | null | undefined; digits?: number; className?: string }) {
  const locale = useLocale();
  if (value == null || !Number.isFinite(value)) return <span className={className}>—</span>;
  return <span className={`tabular-nums ${className}`}>{new Intl.NumberFormat(locale === "en" ? "en-US" : "pt-BR", { maximumFractionDigits: digits, minimumFractionDigits: digits, signDisplay: "exceptZero" }).format(value)}%</span>;
}

function Trend({ value, children }: { value: number | null | undefined; children: React.ReactNode }) {
  const up = (value ?? 0) >= 0, Icon = up ? ArrowUpRight : ArrowDownRight;
  return <span className={`inline-flex items-center gap-1 ${value == null ? "text-[#70707d]" : up ? "text-[#188a5a]" : "text-[#d03f3f]"}`}>{value != null && <Icon size={16} aria-hidden="true" />}{children}</span>;
}

function Pill({ value }: { value: number | null | undefined }) {
  const up = (value ?? 0) >= 0, Icon = up ? ArrowUpRight : ArrowDownRight;
  return <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-sm ${value == null ? "bg-[#f0f0f3] text-[#70707d]" : up ? "bg-[#e4f5ec] text-[#167a50]" : "bg-[#fbe9e9] text-[#b83535]"}`}><Percent value={value} />{value != null && <Icon size={14} aria-hidden="true" />}</span>;
}

function Avatar({ symbol }: { symbol: string }) {
  return <span aria-hidden="true" className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#e5eff0] text-[10px] font-semibold uppercase tracking-wide text-[#4d6a6e]">{symbol.replace(/[^A-Z]/g, "").slice(0, 2)}</span>;
}

function Card({ title, action, children, className = "" }: { title: React.ReactNode; action?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return <section className={`rounded-xl border border-[#e6e6eb] bg-white p-5 sm:p-6 ${className}`}><div className="mb-3 flex min-h-8 items-center justify-between gap-3"><h3 className="text-[15px] text-[#1e1e2a]">{title}</h3>{action}</div>{children}</section>;
}

// Donut drawn as stroked circle arcs, one per slice, starting at 12 o'clock.
function Donut({ slices }: { slices: { label: string; value: number; color: string }[] }) {
  const total = slices.reduce((sum, s) => sum + s.value, 0), r = 15.915;
  let offset = 0;
  return <svg viewBox="0 0 42 42" className="mx-auto h-52 w-52 -rotate-90" role="img" aria-label={total > 0 ? slices.map(s => `${s.label} ${Math.round(s.value / total * 100)}%`).join(", ") : ""}>
    <circle cx="21" cy="21" r={r} fill="none" stroke="#f0f0f3" strokeWidth="7" />
    {total > 0 && slices.map(s => { const share = s.value / total * 100, arc = <circle key={s.label} cx="21" cy="21" r={r} fill="none" stroke={s.color} strokeWidth="7" strokeDasharray={`${share} ${100 - share}`} strokeDashoffset={-offset} />; offset += share; return arc; })}
  </svg>;
}

export default function Portfolio() {
  const locale = useLocale(), en = locale === "en";
  const { getToken } = useAuth();
  const [data, setData] = useState<Data | null>(null);
  const [loading, setLoading] = useState(true), [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("summary");
  const [mix, setMix] = useState<"class" | "asset">("class");
  const [slide, setSlide] = useState(0), [open, setOpen] = useState<AssetClass | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null), [saving, setSaving] = useState(false), [formError, setFormError] = useState("");
  const [confirming, setConfirming] = useState<number | null>(null);
  const dialog = useRef<HTMLDialogElement>(null), carousel = useRef<HTMLDivElement>(null);
  const date = (value: string) => new Intl.DateTimeFormat(en ? "en-US" : "pt-BR", { timeZone: "UTC", day: "2-digit", month: "short", year: "numeric" }).format(new Date(value + "T00:00:00Z"));
  const monthLabel = (value: string) => `${value.slice(5, 7)}/${value.slice(2, 4)}`;

  const request = useCallback(async (path: string, init: RequestInit = {}) => {
    const token = await getToken();
    if (!token) throw new Error(en ? "Please sign in again." : "Entre novamente para continuar.");
    const response = await fetch(`${API}/api/portfolio${path}`, { cache: "no-store", ...init, headers: { ...init.headers, Authorization: `Bearer ${token}`, "Content-Type": "application/json" } });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(message(body.detail, en, en ? "Could not reach your portfolio. Please try again." : "Não foi possível acessar sua carteira. Tente novamente."));
    return body;
  }, [getToken, en]);

  const load = useCallback(() => {
    setLoading(true); setError("");
    request("").then(setData).catch(e => setError(e.message)).finally(() => setLoading(false));
  }, [request]);
  useEffect(load, [load]);

  const editing = draft !== null;
  useEffect(() => {
    const element = dialog.current;
    if (!editing || !element) return;
    element.showModal();
    return () => element.close();
  }, [editing]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!draft) return;
    setSaving(true); setFormError("");
    const { id, ...trade } = draft;
    try {
      await request(id ? `/transactions/${id}` : "/transactions", { method: id ? "PUT" : "POST", body: JSON.stringify({ ...trade, symbol: trade.symbol.trim().toUpperCase(), quantity: Number(trade.quantity.replace(",", ".")), price: Number(trade.price.replace(",", ".")) }) });
      setDraft(null); load();
    } catch (e) { setFormError((e as Error).message); } finally { setSaving(false); }
  };

  const remove = async (id: number) => {
    try { await request(`/transactions/${id}`, { method: "DELETE" }); setConfirming(null); load(); }
    catch (e) { setError((e as Error).message); setConfirming(null); }
  };

  const edit = (t: Trade, execute = false) => { setFormError(""); setDraft({ ...t, quantity: String(t.quantity), price: String(t.price), ...(execute ? { status: "executed", trade_date: today() } : {}) }); };
  const goTo = (index: number) => { const el = carousel.current?.children[index] as HTMLElement | undefined; el?.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "start" }); };
  const s = data?.summary;
  const pill = "inline-flex h-9 items-center gap-2 rounded-full px-4 text-sm transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#5266eb]";
  const th = "px-3 py-2 text-xs font-normal text-[#70707d]";
  const td = "border-t border-[#ededf0] px-3 py-3 text-sm text-[#1e1e2a]";
  const label = (key: AssetClass) => CLASSES[key][en ? "en" : "pt"];

  const groups = (Object.keys(CLASSES) as AssetClass[]).map(key => {
    const rows = (data?.positions ?? []).filter(p => p.assetClass === key);
    const value = rows.reduce((sum, p) => sum + (p.value ?? 0), 0), cost = rows.reduce((sum, p) => sum + (p.value != null ? p.cost ?? 0 : 0), 0);
    return { key, rows, value, gainPercent: cost ? (value / cost - 1) * 100 : null, weight: s?.value ? value / s.value * 100 : null };
  }).filter(g => g.rows.length);
  const slices = mix === "class" ? groups.map(g => ({ label: label(g.key), value: g.value, color: CLASSES[g.key].color }))
    : (data?.positions ?? []).filter(p => p.value).map((p, i) => ({ label: p.symbol, value: p.value!, color: PALETTE[i % PALETTE.length] }));
  const peak = Math.max(1, ...(data?.history ?? []).map(h => Math.max(h.value, h.invested)));
  const peakValue = Math.max(0, ...(data?.history ?? []).map(h => h.value));
  // Undated official results would otherwise fill the short preview ahead of dividends and planned trades.
  const preview = [...(data?.events ?? []).filter(e => e.date), ...(data?.events ?? []).filter(e => !e.date)].slice(0, 3);
  const dividends = (data?.events ?? []).filter(e => e.type === "dividend");
  const received = dividends.filter(e => e.currency === "BRL").reduce((sum, e) => sum + (e.amount ?? 0), 0);

  const eventRow = (e: Event, i: number) => {
    const Icon = e.type === "dividend" ? Coins : e.type === "results" ? FileText : CalendarClock;
    const title = e.type === "dividend" ? `${en ? "Dividends" : "Proventos"} · ${e.symbol}` : e.type === "results" ? `${e.symbol} ${en ? `reported Q${e.quarter} ${e.year}` : `divulgou o ${e.quarter}T${String(e.year).slice(2)}`}` : `${e.side === "buy" ? (en ? "Planned buy" : "Compra planejada") : (en ? "Planned sale" : "Venda planejada")} · ${e.symbol}`;
    return <li key={`${e.type}-${e.symbol}-${e.date}-${i}`} className="flex items-center gap-3 rounded-lg px-2 py-2.5 hover:bg-[#f7f7f9]">
      <span aria-hidden="true" className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#f0f0f3] text-[#5a5a68]"><Icon size={15} /></span>
      <span className="min-w-0 flex-1"><span className="block truncate text-sm">{title}</span><span className="block truncate text-xs text-[#70707d]">
        {e.type === "dividend" && <>{en ? "Ex-date" : "Data ex"} {date(e.date!)} · <Money value={e.perShare} currency={e.currency} /> {en ? "per share" : "por ação"}</>}
        {e.type === "results" && (e.url?.startsWith("https://") ? <a href={e.url} target="_blank" rel="noopener noreferrer" className="text-[#5266eb] hover:underline">{en ? "Official release" : "Release oficial"}</a> : (en ? "Official release available" : "Release oficial disponível"))}
        {e.type === "planned" && <>{date(e.date!)} · {e.quantity} × <Money value={e.price} currency={currencyOf(e.symbol)} /></>}
      </span></span>
      {e.type === "dividend" && <Money value={e.amount} currency={e.currency} className="text-sm text-[#188a5a]" />}
    </li>;
  };

  const tabs = [["summary", PieChart, en ? "Summary" : "Resumo"], ["positions", LayoutGrid, en ? "Positions" : "Posições"], ["income", Coins, en ? "Dividends" : "Proventos"], ["trades", ArrowLeftRight, en ? "Trades" : "Movimentações"]] as const;
  const kpis = s && [
    <Card key="value" title={en ? "Total portfolio" : "Patrimônio total"}>
      <p className="flex flex-wrap items-baseline gap-x-3 text-[30px] leading-tight"><Money value={s.value} /><Trend value={s.value - s.cost}><Percent value={s.cost ? (s.value / s.cost - 1) * 100 : null} className="text-base" /></Trend></p>
      <p className="mt-3 text-sm text-[#70707d]">{en ? "Invested" : "Valor investido"}</p><p className="text-lg"><Money value={s.cost} /></p>
      {s.unpriced.length > 0 && <p className="mt-2 text-xs text-[#a15c00]">{en ? "No quote right now for " : "Sem cotação agora para "}{s.unpriced.join(", ")}.</p>}
    </Card>,
    <Card key="day" title={en ? "Today" : "Variação diária"}>
      <p className="text-[30px] leading-tight"><Trend value={s.dayChange}><Money value={s.dayChange} signed /></Trend></p>
      <p className="mt-3 text-sm text-[#70707d]"><Percent value={s.dayChangePercent} /> {en ? "since yesterday's close" : "desde o fechamento de ontem"}</p>
    </Card>,
    <Card key="year" title={en ? "Last 12 months" : "Rentabilidade 12 meses"}>
      <p className="text-[30px] leading-tight"><Trend value={s.return12m}><Percent value={s.return12m} /></Trend></p>
      <p className="mt-3 text-xs leading-5 text-[#70707d]">{s.return12mSince && s.return12mSince > new Date(Date.now() - 360 * 864e5).toLocaleDateString("en-CA") ? `${en ? "Since" : "Desde"} ${date(s.return12mSince)} · ` : ""}{en ? "Time-weighted, price only" : "Ponderada no tempo, só preço"}</p>
    </Card>,
    <Card key="events" title={en ? "Events" : "Eventos"} action={data!.events.length > 3 && <button type="button" onClick={() => setTab("income")} className="text-sm text-[#5266eb] hover:underline">{en ? "View all" : "Ver todos"}</button>}>
      {data!.events.length ? <ul className="-mx-2">{preview.map(eventRow)}</ul> : <p className="text-sm text-[#70707d]">{en ? "Dividends, earnings releases and your planned trades show up here." : "Proventos, resultados divulgados e suas operações planejadas aparecem aqui."}</p>}
    </Card>,
  ];

  return <div className="-mx-4 -mb-4 min-h-full bg-white p-4 text-[#1e1e2a] md:-m-8 md:p-8">
    <div className="mx-auto max-w-[934px] pb-20">
      <h1 className="text-[28px] font-normal tracking-tight sm:text-[32px]">{en ? "Portfolio" : "Carteira"}</h1>
      <div className="mt-4 flex flex-wrap gap-2">
        <button type="button" onClick={() => { setFormError(""); setDraft(blank("executed")); }} className={`${pill} bg-[#5266eb] text-white hover:bg-[#4255d6]`}><Plus size={16} aria-hidden="true" />{en ? "Add trade" : "Registrar operação"}</button>
        <button type="button" onClick={() => { setFormError(""); setDraft(blank("planned")); }} className={`${pill} bg-[#f0f0f3] text-[#1e1e2a] hover:bg-[#e6e6eb]`}><CalendarClock size={16} aria-hidden="true" />{en ? "Plan a trade" : "Planejar operação"}</button>
      </div>

      <div role="tablist" aria-label={en ? "Portfolio sections" : "Seções da carteira"} className="-mx-4 mt-6 flex gap-6 overflow-x-auto border-b border-[#ededf0] px-4 [scrollbar-width:none] md:mx-0 md:px-0">
        {tabs.map(([key, Icon, text]) => <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)} className={`-mb-px flex shrink-0 items-center gap-2 border-b-2 pb-3 pt-1 text-[15px] transition ${tab === key ? "border-[#5266eb] text-[#1e1e2a]" : "border-transparent text-[#70707d] hover:text-[#1e1e2a]"}`}><Icon size={17} aria-hidden="true" />{text}</button>)}
      </div>

      {error && <p role="alert" className="mt-6 rounded-xl border border-[#f3c9c9] bg-[#fdf3f3] p-4 text-sm text-[#a12b2b]">{error} <button type="button" onClick={load} className="ml-2 font-medium underline">{en ? "Try again" : "Tentar de novo"}</button></p>}
      {loading && !data && <p className="mt-10 flex items-center gap-2 text-sm text-[#70707d]"><Loader2 size={16} className="animate-spin" aria-hidden="true" />{en ? "Loading your portfolio…" : "Carregando sua carteira…"}</p>}

      {data && s && kpis && <div role="tabpanel" className="mt-6">
        {tab === "summary" && <div className="grid gap-6">
          {/* Swipeable on phones, a grid from md up. */}
          <div>
            <div ref={carousel} onScroll={e => { const el = e.currentTarget; setSlide(Math.round(el.scrollLeft / Math.max(1, el.clientWidth * 0.88))); }} className="-mx-4 flex snap-x snap-mandatory gap-3 overflow-x-auto scroll-px-4 px-4 [scrollbar-width:none] md:mx-0 md:grid md:grid-cols-2 md:gap-6 md:overflow-visible md:px-0">
              {kpis.map(card => <div key={card.key} className="w-[88%] shrink-0 snap-start md:w-auto [&>section]:h-full">{card}</div>)}
            </div>
            <div className="mt-3 flex justify-center gap-2 md:hidden">
              {kpis.map((card, i) => <button key={card.key} type="button" aria-label={`${i + 1} / ${kpis.length}`} aria-current={slide === i} onClick={() => goTo(i)} className={`h-2 rounded-full transition-all ${slide === i ? "w-5 bg-[#5266eb]" : "w-2 bg-[#d6d6de]"}`} />)}
            </div>
          </div>

          {data.positions.length > 0 && <>
            {s.value > 0 && <Card title={en ? "Holdings" : "Ativos na carteira"} action={<select value={mix} onChange={e => setMix(e.target.value as "class" | "asset")} aria-label={en ? "Group by" : "Agrupar por"} className="h-9 rounded-lg border border-[#dcdce3] bg-white px-3 text-sm"><option value="class">{en ? "Type" : "Tipo"}</option><option value="asset">{en ? "Asset" : "Ativo"}</option></select>}>
              <div className="grid items-center gap-6 border-t border-[#ededf0] pt-5 sm:grid-cols-[auto_1fr]">
                <Donut slices={slices} />
                <ul className="space-y-3">{slices.map(sl => <li key={sl.label} className="flex items-center gap-3 text-sm"><span aria-hidden="true" className="h-3.5 w-3.5 shrink-0 rounded" style={{ background: sl.color }} /><span className="flex-1">{sl.label}</span><Percent value={s.value ? sl.value / s.value * 100 : null} className="text-[#1e1e2a]" /></li>)}</ul>
              </div>
            </Card>}

            {data.history.length > 0 && <Card title={en ? "Portfolio over time" : "Evolução do patrimônio"} action={<span className="flex items-center gap-3 text-xs text-[#70707d]"><span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm bg-[#5266eb]" />{en ? "Invested" : "Investido"}</span><span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm bg-[#b9c2f7]" />{en ? "Gain" : "Ganho"}</span>{data.history.some(h => h.value < h.invested) && <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm bg-[#f1b3b3]" />{en ? "Below cost" : "Abaixo do investido"}</span>}</span>}>
              <div className="flex h-48 items-end gap-1.5 border-b border-[#ededf0] sm:gap-2" role="img" aria-label={data.history.map(h => `${monthLabel(h.month)}: ${Math.round(h.value)}`).join(", ")}>
                {data.history.map(h => { const gain = h.value - h.invested; return <div key={h.month} className="relative flex h-full min-w-0 flex-1 flex-col justify-end" title={monthLabel(h.month)}>
                  {gain >= 0 ? <>
                    {gain > 0 && <div className="rounded-t-[4px] bg-[#b9c2f7]" style={{ height: `${gain / peak * 100}%` }} />}
                    <div className={`bg-[#5266eb] ${gain > 0 ? "" : "rounded-t-[4px]"}`} style={{ height: `${h.invested / peak * 100}%` }} />
                  </> : <>
                    <div className="absolute inset-x-0 border-t-2 border-[#5266eb]" style={{ bottom: `${h.invested / peak * 100}%` }} />
                    <div className="rounded-t-[4px] bg-[#f1b3b3]" style={{ height: `${h.value / peak * 100}%` }} />
                  </>}
                </div>; })}
              </div>
              <div className="mt-2 flex gap-1.5 sm:gap-2">{data.history.map((h, i) => <span key={h.month} className={`min-w-0 flex-1 text-center text-[10px] text-[#70707d] sm:text-xs ${i % 2 ? "invisible sm:visible" : ""}`}>{monthLabel(h.month)}</span>)}</div>
              <p className="mt-3 text-xs text-[#70707d]">{en ? "Peak" : "Máximo"} <Money value={peakValue} compact /> · {en ? "month-end values; under cost, the line marks what was invested" : "valores no fim de cada mês; abaixo do investido, a linha marca o valor investido"}</p>
            </Card>}
            {s.noHistory.length > 0 && <p className="-mt-4 text-xs text-[#a15c00]">{en ? "No price history for " : "Sem histórico de preço para "}{s.noHistory.join(", ")}{en ? ", left out of the portfolio chart." : ", fora do gráfico de evolução."}</p>}

            <section>
              <h2 className="mb-3 text-xl">{en ? "My holdings" : "Meus ativos"} <span className="text-base text-[#70707d]">({data.positions.length})</span></h2>
              <div className="grid gap-3">{groups.map(g => { const Icon = CLASSES[g.key].icon, expanded = open === g.key; return <div key={g.key} className="rounded-xl border border-[#e6e6eb] bg-white">
                <button type="button" aria-expanded={expanded} onClick={() => setOpen(expanded ? null : g.key)} className="w-full p-4 text-left sm:p-5">
                  <span className="flex items-center gap-3"><span aria-hidden="true" className="flex h-9 w-9 items-center justify-center rounded-full bg-[#f0f0f3] text-[#5a5a68]"><Icon size={17} /></span><span className="flex-1 text-base">{label(g.key)} <span className="text-[#70707d]">({g.rows.length} {g.rows.length === 1 ? (en ? "asset" : "ativo") : (en ? "assets" : "ativos")})</span></span>{expanded ? <ChevronDown size={18} className="text-[#70707d]" aria-hidden="true" /> : <ChevronRight size={18} className="text-[#70707d]" aria-hidden="true" />}</span>
                  <span className="mt-4 grid grid-cols-3 gap-2 text-sm">
                    <span><span className="block text-xs text-[#70707d]">{en ? "Total value" : "Valor total"}</span><Money value={g.value} compact className="text-base" /></span>
                    <span><span className="block text-xs text-[#70707d]">{en ? "Return" : "Rentabilidade"}</span><Pill value={g.gainPercent} /></span>
                    <span><span className="block text-xs text-[#70707d]">{en ? "% of portfolio" : "% na carteira"}</span><span className="inline-flex items-center gap-1 text-base"><PieChart size={14} aria-hidden="true" className="text-[#70707d]" /><Percent value={g.weight} digits={0} /></span></span>
                  </span>
                </button>
                {expanded && <ul className="border-t border-[#ededf0] px-4 py-2 sm:px-5">{g.rows.map(p => <li key={p.symbol} className="flex items-center gap-3 py-2.5 text-sm"><Avatar symbol={p.symbol} /><span className="flex-1"><span className="block">{p.symbol}</span><span className="block text-xs text-[#70707d]">{p.quantity.toLocaleString(en ? "en-US" : "pt-BR")} × <Money value={p.price} currency={p.currency} /></span></span><span className="text-right"><Money value={p.value} className="block" /><Trend value={p.gainPercent}><Percent value={p.gainPercent} className="text-xs" /></Trend></span></li>)}</ul>}
              </div>; })}</div>
            </section>
          </>}
          {data.positions.length === 0 && <div className="rounded-xl border border-dashed border-[#dcdce3] p-10 text-center"><p className="text-sm text-[#70707d]">{en ? "Your portfolio is empty." : "Sua carteira está vazia."}</p><button type="button" onClick={() => setDraft(blank("executed"))} className={`${pill} mt-4 bg-[#5266eb] text-white hover:bg-[#4255d6]`}><Plus size={16} aria-hidden="true" />{en ? "Add your first position" : "Registrar primeira posição"}</button></div>}
        </div>}

        {tab === "positions" && (data.positions.length === 0 ? <p className="rounded-xl border border-dashed border-[#dcdce3] p-10 text-center text-sm text-[#70707d]">{en ? "Your portfolio is empty." : "Sua carteira está vazia."}</p> : <>
          <ul className="grid gap-3 md:hidden">{data.positions.map(p => <li key={p.symbol} className="rounded-xl border border-[#e6e6eb] p-4">
            <div className="flex items-center gap-3"><Avatar symbol={p.symbol} /><span className="flex-1 text-base">{p.symbol}</span><Money value={p.value} className="text-base" /></div>
            <dl className="mt-3 grid grid-cols-3 gap-2 text-sm">
              <div><dt className="text-xs text-[#70707d]">{en ? "Qty · avg." : "Qtde · PM"}</dt><dd>{p.quantity.toLocaleString(en ? "en-US" : "pt-BR")} · <Money value={p.averagePrice} currency={p.currency} /></dd></div>
              <div><dt className="text-xs text-[#70707d]">{en ? "Price · day" : "Preço · dia"}</dt><dd><Money value={p.price} currency={p.currency} /> <Trend value={p.changePercent}><Percent value={p.changePercent} className="text-xs" /></Trend></dd></div>
              <div><dt className="text-xs text-[#70707d]">{en ? "Return" : "Resultado"}</dt><dd><Pill value={p.gainPercent} /></dd></div>
            </dl>
            <div className="mt-3 flex items-center gap-2 text-xs text-[#70707d]"><span className="h-1.5 flex-1 overflow-hidden rounded-full bg-[#ededf0]"><span className="block h-full rounded-full bg-[#5266eb]" style={{ width: `${Math.min(100, p.weight ?? 0)}%` }} /></span><Percent value={p.weight} /> {en ? "of portfolio" : "da carteira"}</div>
          </li>)}</ul>
          <div className="hidden overflow-x-auto md:block"><table className="w-full min-w-[760px] border-collapse text-left">
            <caption className="sr-only">{en ? "Holdings" : "Ativos da carteira"}</caption>
            <thead><tr><th className={th}>Ticker</th><th className={`${th} text-right`}>{en ? "Qty" : "Qtde"}</th><th className={`${th} text-right`}>{en ? "Avg. price" : "Preço médio"}</th><th className={`${th} text-right`}>{en ? "Price" : "Preço atual"}</th><th className={`${th} text-right`}>{en ? "Day" : "Dia"}</th><th className={`${th} text-right`}>{en ? "Value" : "Valor"}</th><th className={`${th} text-right`}>{en ? "Gain" : "Resultado"}</th><th className={`${th} w-36`}>{en ? "% of portfolio" : "% da carteira"}</th></tr></thead>
            <tbody>{data.positions.map(p => <tr key={p.symbol} className="hover:bg-[#fafafb]">
              <td className={td}><span className="flex items-center gap-3"><Avatar symbol={p.symbol} />{p.symbol}</span></td>
              <td className={`${td} text-right tabular-nums`}>{p.quantity.toLocaleString(en ? "en-US" : "pt-BR")}</td>
              <td className={`${td} text-right`}><Money value={p.averagePrice} currency={p.currency} /></td>
              <td className={`${td} text-right`}><Money value={p.price} currency={p.currency} /></td>
              <td className={`${td} text-right`}><Trend value={p.changePercent}><Percent value={p.changePercent} /></Trend></td>
              <td className={`${td} text-right`}><Money value={p.value} /></td>
              <td className={`${td} text-right`}><Trend value={p.gain}><Money value={p.gain} signed /></Trend><span className="block text-xs text-[#70707d]"><Percent value={p.gainPercent} /></span></td>
              <td className={td}><span className="flex items-center gap-2"><span className="h-1.5 flex-1 overflow-hidden rounded-full bg-[#ededf0]"><span className="block h-full rounded-full bg-[#5266eb]" style={{ width: `${Math.min(100, p.weight ?? 0)}%` }} /></span><Percent value={p.weight} className="w-14 text-right text-xs" /></span></td>
            </tr>)}</tbody>
          </table></div>
        </>)}

        {tab === "income" && <div className="grid gap-6">
          <Card title={en ? "Dividends, last 12 months" : "Proventos nos últimos 12 meses"}><p className="text-[30px] leading-tight text-[#188a5a]"><Money value={received} /></p><p className="mt-2 text-xs text-[#70707d]">{en ? "Per-share amount times the shares you held before each ex-date, for Brazilian holdings." : "Valor por ação vezes as ações que você tinha antes de cada data ex, nos ativos brasileiros."}</p></Card>
          <Card title={en ? "Events" : "Eventos"}>{data.events.length ? <ul className="-mx-2">{data.events.map(eventRow)}</ul> : <p className="text-sm text-[#70707d]">{en ? "Nothing yet." : "Nada por enquanto."}</p>}</Card>
        </div>}

        {tab === "trades" && (data.transactions.length === 0 ? <p className="rounded-xl border border-dashed border-[#dcdce3] p-10 text-center text-sm text-[#70707d]">{en ? "No trades yet." : "Nenhuma operação ainda."}</p> :
          <ul className="divide-y divide-[#ededf0] rounded-xl border border-[#e6e6eb]">{data.transactions.map(t => { const currency = currencyOf(t.symbol); return <li key={t.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 p-4">
            <Avatar symbol={t.symbol} />
            <span className="min-w-0 flex-1"><span className="block text-sm">{t.side === "buy" ? (en ? "Buy" : "Compra") : (en ? "Sale" : "Venda")} · {t.symbol}{t.status === "planned" && <span className="ml-2 rounded-full bg-[#fff4e0] px-2 py-0.5 text-xs text-[#8a5a00]">{en ? "Planned" : "Planejada"}</span>}</span><span className="block text-xs text-[#70707d]">{date(t.trade_date)} · {t.quantity.toLocaleString(en ? "en-US" : "pt-BR")} × <Money value={t.price} currency={currency} /></span></span>
            <Money value={(t.side === "buy" ? -1 : 1) * t.quantity * t.price} currency={currency} signed className={`text-sm ${t.side === "sell" ? "text-[#188a5a]" : ""}`} />
            <span className="flex w-full justify-end gap-4 text-sm sm:w-auto">{confirming === t.id ? <>
              <button type="button" onClick={() => void remove(t.id)} className="text-[#d03f3f] hover:underline">{en ? "Confirm delete" : "Confirmar exclusão"}</button>
              <button type="button" onClick={() => setConfirming(null)} className="text-[#70707d] hover:underline">{en ? "Cancel" : "Cancelar"}</button></> : <>
              {t.status === "planned" && <button type="button" onClick={() => edit(t, true)} className="text-[#5266eb] hover:underline">{en ? "Mark as done" : "Marcar executada"}</button>}
              <button type="button" onClick={() => edit(t)} className="text-[#5266eb] hover:underline">{en ? "Edit" : "Editar"}</button>
              <button type="button" onClick={() => setConfirming(t.id)} className="text-[#70707d] hover:underline">{en ? "Delete" : "Excluir"}</button></>}</span>
          </li>; })}</ul>)}

        <p className="mt-8 text-xs text-[#9a9aa6]">{en ? "Quotes from brapi, Twelve Data or Yahoo Finance; US holdings converted to BRL at today's rate. Asset type comes from the ticker. Educational information, not investment advice." : "Cotações da brapi, Twelve Data ou Yahoo Finance; ativos dos EUA convertidos para reais pelo câmbio de hoje. O tipo do ativo vem do ticker. Conteúdo informativo, não é recomendação de investimento."}</p>
      </div>}
    </div>

    {draft && <dialog ref={dialog} aria-labelledby="trade-title" onCancel={e => { e.preventDefault(); if (!saving) setDraft(null); }} className="m-auto w-[min(440px,calc(100vw-2rem))] rounded-2xl border border-[#e6e6eb] bg-white p-0 text-[#1e1e2a] shadow-2xl backdrop:bg-[#1e1e2a]/40">
      <form onSubmit={submit} className="p-6">
        <div className="mb-5 flex items-center justify-between"><h2 id="trade-title" className="text-xl">{draft.id ? (en ? "Edit trade" : "Editar operação") : draft.status === "planned" ? (en ? "Plan a trade" : "Planejar operação") : (en ? "Add trade" : "Registrar operação")}</h2><button type="button" onClick={() => setDraft(null)} aria-label={en ? "Close" : "Fechar"} className="rounded-full p-1.5 text-[#70707d] hover:bg-[#f0f0f3]"><X size={18} /></button></div>
        <div role="group" aria-label={en ? "Trade type" : "Tipo de operação"} className="mb-4 grid grid-cols-2 rounded-full bg-[#f0f0f3] p-1">
          {(["buy", "sell"] as const).map(side => <button key={side} type="button" aria-pressed={draft.side === side} onClick={() => setDraft({ ...draft, side })} className={`h-8 rounded-full text-sm transition ${draft.side === side ? "bg-white shadow-sm" : "text-[#70707d]"}`}>{side === "buy" ? (en ? "Buy" : "Compra") : (en ? "Sale" : "Venda")}</button>)}
        </div>
        <div className="grid grid-cols-2 gap-4">
          {([["symbol", "Ticker", "text", "PETR4"], ["trade_date", en ? "Date" : "Data", "date", ""], ["quantity", en ? "Quantity" : "Quantidade", "text", "100"], ["price", en ? "Price per share" : "Preço por ação", "text", "35,20"]] as const).map(([key, text, type, placeholder]) =>
            <label key={key} className="block text-sm text-[#70707d]">{text}<input required type={type} inputMode={key === "quantity" || key === "price" ? "decimal" : undefined} pattern={key === "quantity" || key === "price" ? "[0-9]+([.,][0-9]+)?" : undefined} placeholder={placeholder} value={draft[key]} onChange={e => setDraft({ ...draft, [key]: e.target.value })} className="mt-1 block h-10 w-full rounded-lg border border-[#dcdce3] px-3 text-base text-[#1e1e2a] focus:border-[#5266eb] focus:outline-none focus:ring-2 focus:ring-[#5266eb]/20" /></label>)}
        </div>
        <label className="mt-4 flex items-center gap-2 text-sm"><input type="checkbox" checked={draft.status === "planned"} onChange={e => setDraft({ ...draft, status: e.target.checked ? "planned" : "executed" })} className="h-4 w-4 accent-[#5266eb]" />{en ? "Planned (not executed yet)" : "Planejada (ainda não executada)"}</label>
        <label className="mt-4 block text-sm text-[#70707d]">{en ? "Note (optional)" : "Nota (opcional)"}<input maxLength={200} value={draft.note} onChange={e => setDraft({ ...draft, note: e.target.value })} className="mt-1 block h-10 w-full rounded-lg border border-[#dcdce3] px-3 text-base text-[#1e1e2a] focus:border-[#5266eb] focus:outline-none focus:ring-2 focus:ring-[#5266eb]/20" /></label>
        {formError && <p role="alert" className="mt-4 text-sm text-[#a12b2b]">{formError}</p>}
        <div className="mt-6 flex justify-end gap-2">
          <button type="button" onClick={() => setDraft(null)} className={`${pill} bg-[#f0f0f3] hover:bg-[#e6e6eb]`}>{en ? "Cancel" : "Cancelar"}</button>
          <button type="submit" disabled={saving} className={`${pill} bg-[#5266eb] text-white hover:bg-[#4255d6] disabled:opacity-60`}>{saving && <Loader2 size={16} className="animate-spin" aria-hidden="true" />}{en ? "Save" : "Salvar"}</button>
        </div>
      </form>
    </dialog>}
  </div>;
}
