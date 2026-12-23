"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "@clerk/nextjs";
import { useLocale } from "next-intl";
import AssetPage from "./AssetPage";
import TickerPicker from "./TickerPicker";
import { useOpenAsset } from "../lib/useOpenAsset";
import { Flag, countryOf } from "./Flag";
import { companyLogoSources } from "../lib/companyLogos";
import { ArrowDownRight, ArrowLeftRight, ArrowUpRight, Bell, Building2, CalendarClock, ChevronRight, Coins, Columns3, FileText, Globe, Layers, LayoutGrid, Loader2, PieChart, Plus, Repeat, Split, X } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "https://api-finanalyzer.onrender.com";

type AssetClass = "shares" | "funds" | "bdrs" | "stocks";
type Position = { symbol: string; quantity: number; averagePrice: number; currency: string; price: number | null; changePercent: number | null; value: number | null; dayChange: number | null; cost: number | null; gain: number | null; gainPercent: number | null; weight: number | null; assetClass: AssetClass; target: number | null; targetUpside: number | null; changes: Record<"5d" | "30d" | "60d" | "90d" | "365d", number | null> };
type Event = { type: "planned" | "dividend" | "results" | "split"; numerator?: number; denominator?: number; symbol: string; date: string | null; side?: "buy" | "sell"; quantity?: number; price?: number; perShare?: number; amount?: number; currency?: string; year?: number; quarter?: number; url?: string | null };
type Trade = { id: number; symbol: string; side: "buy" | "sell"; status: "executed" | "planned"; quantity: number; price: number; trade_date: string; note: string };
type Data = { summary: { value: number; cost: number; dayChange: number; dayChangePercent: number | null; return12m: number | null; return12mSince: string | null; unpriced: string[]; noHistory: string[] }; positions: Position[]; events: Event[]; transactions: Trade[]; history: { month: string; value: number; invested: number }[] };
type Draft = Omit<Trade, "id" | "quantity" | "price"> & { id?: number; quantity: string; price: string };
type Tab = "overview" | "summary" | "positions" | "income" | "trades";
type Kind = "all" | Event["type"];
type Column = "qty" | "avg" | "price" | "vsAvg" | "weight" | "value" | "5d" | "30d" | "60d" | "90d" | "365d" | "target" | "upside";
const COLUMNS: Column[] = ["qty", "avg", "price", "vsAvg", "weight", "value", "5d", "30d", "60d", "90d", "365d", "target", "upside"];
const DEFAULT_COLUMNS: Column[] = ["qty", "avg", "price", "vsAvg", "weight", "30d", "365d", "target", "upside"];
const COLUMNS_KEY = "finanalyser.portfolio.columns";

// API errors come as "pt / en"; show the reader's half.
export const message = (detail: unknown, en: boolean, fallback: string) => typeof detail === "string" ? (detail.split(" / ")[en ? 1 : 0] || detail) : fallback;
const today = () => new Date().toLocaleDateString("en-CA");
const blank = (status: Trade["status"]): Draft => ({ symbol: "", side: "buy", status, quantity: "", price: "", trade_date: today(), note: "" });
const currencyOf = (symbol: string) => /^([A-Z]{4}|B3SA)\d{1,2}$/.test(symbol) ? "BRL" : "USD";
const CLASSES: Record<AssetClass, { pt: string; en: string; color: string; icon: typeof Globe }> = {
  shares: { pt: "Ações", en: "Brazilian stocks", color: "#5266eb", icon: Building2 },
  stocks: { pt: "Stocks (EUA)", en: "US stocks", color: "#2bb3a3", icon: Globe },
  funds: { pt: "FIIs, ETFs e units", en: "REITs, ETFs and units", color: "#f2b441", icon: Layers },
  bdrs: { pt: "BDRs", en: "BDRs", color: "#e0628a", icon: Repeat },
};
const PALETTE = ["#5266eb", "#2bb3a3", "#f2b441", "#e0628a", "#8b5cf6", "#4aa3df", "#9aa0b4"];

// Mercury-style amount: whole part at full size, cents raised and smaller.
export function Money({ value, currency = "BRL", signed = false, compact = false, className = "" }: { value: number | null | undefined; currency?: string; signed?: boolean; compact?: boolean; className?: string }) {
  const locale = useLocale();
  if (value == null || !Number.isFinite(value)) return <span className={className}>—</span>;
  const format = new Intl.NumberFormat(locale === "en" ? "en-US" : "pt-BR", { style: "currency", currency, signDisplay: signed ? "exceptZero" : "auto", ...(compact ? { notation: "compact", maximumFractionDigits: 1 } : { minimumFractionDigits: 2, maximumFractionDigits: 2 }) });
  const text = format.format(value);
  if (compact) return <span className={`tabular-nums ${className}`}>{text}</span>;
  const cut = Math.max(text.lastIndexOf(","), text.lastIndexOf("."));
  return <span className={`tabular-nums ${className}`}>{text.slice(0, cut)}<span className="ml-px align-super text-[0.6em]">{text.slice(cut)}</span></span>;
}

export function Percent({ value, digits = 2, className = "" }: { value: number | null | undefined; digits?: number; className?: string }) {
  const locale = useLocale();
  if (value == null || !Number.isFinite(value)) return <span className={className}>—</span>;
  return <span className={`tabular-nums ${className}`}>{new Intl.NumberFormat(locale === "en" ? "en-US" : "pt-BR", { maximumFractionDigits: digits, minimumFractionDigits: digits, signDisplay: "exceptZero" }).format(value)}%</span>;
}

// A share of the portfolio: no sign, since it is not a change, and never outside 0 to 100%.
export function Share({ value, digits = 2 }: { value: number | null | undefined; digits?: number }) {
  const locale = useLocale();
  if (value == null || !Number.isFinite(value)) return <span>—</span>;
  return <span className="tabular-nums">{new Intl.NumberFormat(locale === "en" ? "en-US" : "pt-BR", { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(Math.min(100, Math.max(0, value)))}%</span>;
}

function Trend({ value, children }: { value: number | null | undefined; children: React.ReactNode }) {
  const up = (value ?? 0) >= 0, Icon = up ? ArrowUpRight : ArrowDownRight;
  return <span className={`inline-flex items-center gap-1 ${value == null ? "text-[#70707d]" : up ? "text-[#188a5a]" : "text-[#d03f3f]"}`}>{value != null && <Icon size={16} aria-hidden="true" />}{children}</span>;
}

export function Pill({ value }: { value: number | null | undefined }) {
  const up = (value ?? 0) >= 0, Icon = up ? ArrowUpRight : ArrowDownRight;
  return <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-sm ${value == null ? "bg-[#f0f0f3] text-[#70707d]" : up ? "bg-[#e4f5ec] text-[#167a50]" : "bg-[#fbe9e9] text-[#b83535]"}`}><Percent value={value} />{value != null && <Icon size={14} aria-hidden="true" />}</span>;
}

// The company's logo in a circle, its initials when no logo loads, and optionally its country's flag on the corner.
export function Avatar({ symbol, large = false, flag = false }: { symbol: string; large?: boolean; flag?: boolean }) {
  const sources = companyLogoSources(symbol, symbol);
  return <span aria-hidden="true" className="relative inline-flex shrink-0">
    <LogoCircle key={sources.join("|")} symbol={symbol} sources={sources} large={large} />
    {flag && <Flag country={countryOf(symbol)} size={large ? 15 : 12} className="absolute -bottom-0.5 -right-0.5 ring-2 ring-white" />}
  </span>;
}

function LogoCircle({ symbol, sources, large }: { symbol: string; sources: string[]; large: boolean }) {
  const [index, setIndex] = useState(0);
  const size = large ? "h-9 w-9 text-xs" : "h-7 w-7 text-[10px]";
  return sources[index]
    ? <span className={`flex shrink-0 items-center justify-center overflow-hidden rounded-full border border-[#ededf0] bg-white ${size}`}><img src={sources[index]} alt="" referrerPolicy="no-referrer" onError={() => setIndex(i => i + 1)} className="h-[70%] w-[70%] object-contain" /></span>
    : <span className={`flex shrink-0 items-center justify-center rounded-full bg-[#e5eff0] font-semibold uppercase tracking-wide text-[#4d6a6e] ${size}`}>{symbol.replace(/[^A-Z]/g, "").slice(0, 2)}</span>;
}

export function Card({ title, action, children, className = "" }: { title: React.ReactNode; action?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return <section className={`rounded-xl border border-[#e6e6eb] bg-white p-5 sm:p-6 ${className}`}><div className="mb-3 flex min-h-8 items-center justify-between gap-3"><h3 className="text-[15px] text-[#1e1e2a]">{title}</h3>{action}</div>{children}</section>;
}

// Saves when the field loses focus or on Enter; an empty field clears the target. Keyed by the saved value, so it resets after a reload.
function TargetInput({ position, onSave }: { position: Position; onSave: (symbol: string, price: number | null) => Promise<void> }) {
  const locale = useLocale();
  const shown = position.target == null ? "" : String(position.target).replace(".", locale === "en" ? "." : ",");
  const [text, setText] = useState(shown), [state, setState] = useState<"idle" | "saving" | "error">("idle");
  const commit = async () => {
    const value = text.trim() === "" ? null : Number(text.replace(",", "."));
    if (text === shown || (value !== null && !(value > 0))) { if (value !== null && !(value > 0)) setState("error"); return; }
    setState("saving");
    try { await onSave(position.symbol, value); setState("idle"); } catch { setState("error"); }
  };
  return <input value={text} inputMode="decimal" placeholder="—" aria-label={`${locale === "en" ? "Target price for" : "Preço alvo de"} ${position.symbol}`} aria-invalid={state === "error"}
    onChange={e => { setText(e.target.value); setState("idle"); }} onBlur={() => void commit()} onKeyDown={e => { if (e.key === "Enter") e.currentTarget.blur(); }}
    className={`h-9 w-24 rounded-lg border px-2 text-right text-sm tabular-nums focus:border-[#5266eb] focus:outline-none focus:ring-2 focus:ring-[#5266eb]/20 ${state === "error" ? "border-[#d03f3f]" : "border-[#dcdce3]"} ${state === "saving" ? "opacity-60" : ""}`} />;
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

// Positions by sector: B3's economic sector for Brazilian shares, the SEC's industry for US ones.
function SectorMix({ positions, authorized, en }: { positions: Position[]; authorized: (path: string, init?: RequestInit) => Promise<Response>; en: boolean }) {
  const symbols = positions.filter(p => p.value).map(p => p.symbol).sort().join(",");
  const [sectors, setSectors] = useState<{ key: string; map: Record<string, { key: string; label: string }> | null } | null>(null);
  const lang = en ? "en" : "pt", key = `${lang}:${symbols}`;
  useEffect(() => {
    if (!symbols) return;
    let live = true;
    // A failed request ends the wait too, so the card never stays on "loading".
    authorized(`/api/assets/sectors?symbols=${encodeURIComponent(symbols)}&lang=${lang}`).then(r => r.ok ? r.json() : null)
      .then(body => { if (live) setSectors({ key, map: body && typeof body === "object" ? body : null }); }).catch(() => { if (live) setSectors({ key, map: null }); });
    return () => { live = false; };
  }, [authorized, symbols, lang, key]);
  if (!symbols) return null;
  const settled = sectors?.key === key, ready = settled ? sectors.map : null;
  const totals = new Map<string, number>();
  if (ready) positions.forEach(p => { if (p.value) { const label = ready[p.symbol]?.label ?? (en ? "Other" : "Outros"); totals.set(label, (totals.get(label) ?? 0) + p.value); } });
  const slices = [...totals.entries()].sort((a, b) => b[1] - a[1]).map(([label, value], i) => ({ label, value, color: PALETTE[i % PALETTE.length] }));
  const total = slices.reduce((sum, sl) => sum + sl.value, 0);
  return <Card title={en ? "By sector" : "Por setor"}>
    {!settled ? <p className="flex items-center gap-2 text-sm text-[#70707d]"><Loader2 size={16} className="animate-spin" aria-hidden="true" />{en ? "Loading sectors…" : "Carregando setores…"}</p>
      : !ready ? <p className="text-sm text-[#70707d]">{en ? "Could not load the sectors right now." : "Não foi possível carregar os setores agora."}</p>
      : <div className="grid items-center gap-6 sm:grid-cols-[auto_1fr]">
        <Donut slices={slices} />
        <ul className="space-y-3">{slices.map(sl => <li key={sl.label} className="flex items-center gap-3 text-sm"><span aria-hidden="true" className="h-3.5 w-3.5 shrink-0 rounded" style={{ background: sl.color }} /><span className="min-w-0 flex-1">{sl.label}</span><span className="text-[#1e1e2a]"><Share value={total ? sl.value / total * 100 : null} /></span></li>)}</ul>
      </div>}
  </Card>;
}

export default function Portfolio({ onOpenAnalysis, onNewAnalysis, onUpgrade, onUsageChange }: { onOpenAnalysis?: (id: number) => void; onNewAnalysis?: (company: { name: string; ticker: string; market: string }) => void; onUpgrade?: () => void; onUsageChange?: () => void } = {}) {
  const locale = useLocale(), en = locale === "en";
  const { getToken } = useAuth();
  const [data, setData] = useState<Data | null>(null);
  const [loading, setLoading] = useState(true), [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("overview");
  const [mix, setMix] = useState<"class" | "asset">("class");
  const [slide, setSlide] = useState(0), [kind, setKind] = useState<Kind>("all"), [classFilter, setClassFilter] = useState<AssetClass | null>(null);
  const [columns, setColumns] = useState<Column[]>(DEFAULT_COLUMNS), [picking, setPicking] = useState(false);
  useEffect(() => { try { const saved = JSON.parse(localStorage.getItem(COLUMNS_KEY) || "null"); if (Array.isArray(saved)) setColumns(COLUMNS.filter(c => saved.includes(c))); } catch { /* keep defaults */ } }, []);
  const toggleColumn = (column: Column) => setColumns(current => { const next = COLUMNS.filter(c => c === column ? !current.includes(c) : current.includes(c)); try { localStorage.setItem(COLUMNS_KEY, JSON.stringify(next)); } catch { /* not saved */ } return next; });
  const [draft, setDraft] = useState<Draft | null>(null), [saving, setSaving] = useState(false), [formError, setFormError] = useState("");
  const [confirming, setConfirming] = useState<number | null>(null);
  const [asset, setAsset] = useOpenAsset();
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
  // The company search the ticker picker shares with New analysis.
  const searchAuthorized = useCallback(async (path: string, init: RequestInit = {}) => {
    const token = await getToken();
    if (!token) throw new Error(en ? "Please sign in again." : "Entre novamente para continuar.");
    return fetch(`${API}${path}`, { cache: "no-store", ...init, headers: { ...init.headers, Authorization: `Bearer ${token}` } });
  }, [getToken, en]);

  // Only the newest reload may write state, so a slow older response never brings back an old target price.
  const latest = useRef(0);
  const load = useCallback(() => {
    const id = ++latest.current;
    setLoading(true); setError("");
    request("").then(body => { if (id === latest.current) setData(body); })
      .catch(e => { if (id === latest.current) setError(e.message); })
      .finally(() => { if (id === latest.current) setLoading(false); });
  }, [request]);
  // Read again on each return from a company, by the page's arrow or the browser's.
  useEffect(() => { if (!asset) load(); }, [load, asset]);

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
    if (!draft.symbol.trim()) { setFormError(en ? "Pick the company from the list." : "Escolha a empresa na lista."); return; }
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

  const saveTarget = async (symbol: string, price: number | null) => {
    await request(`/targets/${encodeURIComponent(symbol)}`, { method: "PUT", body: JSON.stringify({ price }) });
    load();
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
    const Icon = e.type === "dividend" ? Coins : e.type === "results" ? FileText : e.type === "split" ? Split : CalendarClock;
    const title = e.type === "split" ? `${(e.numerator ?? 0) > (e.denominator ?? 0) ? (en ? "Stock split" : "Desdobramento") : (en ? "Reverse split" : "Grupamento")} ${e.numerator}:${e.denominator} · ${e.symbol}` : e.type === "dividend" ? `${en ? "Dividends" : "Proventos"} · ${e.symbol}` : e.type === "results" ? `${e.symbol} ${en ? `reported Q${e.quarter} ${e.year}` : `divulgou o ${e.quarter}T${String(e.year).slice(2)}`}` : `${e.side === "buy" ? (en ? "Planned buy" : "Compra planejada") : (en ? "Planned sale" : "Venda planejada")} · ${e.symbol}`;
    return <li key={`${e.type}-${e.symbol}-${e.date}-${i}`} className="flex items-center gap-3 rounded-lg px-2 py-2.5 hover:bg-[#f7f7f9]">
      <span aria-hidden="true" className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#f0f0f3] text-[#5a5a68]"><Icon size={15} /></span>
      <span className="min-w-0 flex-1"><span className="block truncate text-sm">{title}</span><span className="block truncate text-xs text-[#70707d]">
        {e.type === "dividend" && <><Money value={e.perShare} currency={e.currency} /> {en ? "per share" : "por ação"}</>}
        {e.type === "results" && (e.url?.startsWith("https://") ? <a href={e.url} target="_blank" rel="noopener noreferrer" className="text-[#5266eb] hover:underline">{en ? "Official release" : "Release oficial"}</a> : (en ? "Official release available" : "Release oficial disponível"))}
        {e.type === "split" && (en ? "Shares adjusted" : "Ações ajustadas")}
        {e.type === "planned" && <>{e.quantity} × <Money value={e.price} currency={currencyOf(e.symbol)} /></>}
      </span></span>
      <span className="shrink-0 text-right">
        {e.type === "dividend" && <Money value={e.amount} currency={e.currency} className="block text-sm text-[#188a5a]" />}
        {e.date && <span className="block whitespace-nowrap text-xs text-[#70707d]">{e.type === "dividend" ? (en ? "Ex " : "Data ex ") : ""}{date(e.date)}</span>}
      </span>
    </li>;
  };

  const tabs = [["overview", Bell, en ? "Overview" : "Visão geral"], ["summary", PieChart, en ? "Summary" : "Resumo"], ["positions", LayoutGrid, en ? "Positions" : "Posições"], ["income", Coins, en ? "Dividends" : "Proventos"], ["trades", ArrowLeftRight, en ? "Trades" : "Movimentações"]] as const;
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

  const kinds: [Kind, string][] = [["all", en ? "All" : "Todos"], ["results", en ? "Earnings" : "Resultados"], ["dividend", en ? "Dividends" : "Proventos"], ["split", en ? "Corporate actions" : "Eventos acionários"], ["planned", en ? "Planned trades" : "Planejadas"]];
  const notices = (data?.events ?? []).filter(e => kind === "all" || e.type === kind);
  const columnLabel: Record<Column, string> = en
    ? { qty: "Qty", avg: "Avg. price", price: "Price", vsAvg: "vs. avg.", weight: "% of portfolio", value: "Value", "5d": "5 days", "30d": "30 days", "60d": "60 days", "90d": "90 days", "365d": "1 year", target: "Target price", upside: "To target" }
    : { qty: "Qtde", avg: "Preço médio", price: "Preço atual", vsAvg: "Var. s/ PM", weight: "% carteira", value: "Valor", "5d": "5 dias", "30d": "30 dias", "60d": "60 dias", "90d": "90 dias", "365d": "1 ano", target: "Preço alvo", upside: "Até o alvo" };
  const cell = (p: Position, column: Column) => {
    switch (column) {
      case "qty": return <span className="tabular-nums">{p.quantity.toLocaleString(en ? "en-US" : "pt-BR")}</span>;
      case "avg": return <Money value={p.averagePrice} currency={p.currency} />;
      case "price": return <Money value={p.price} currency={p.currency} />;
      case "vsAvg": return <Trend value={p.gainPercent}><Percent value={p.gainPercent} /></Trend>;
      case "weight": return <Share value={p.weight} />;
      case "value": return <Money value={p.value} />;
      case "target": return <TargetInput key={`${p.symbol}:${p.target}`} position={p} onSave={saveTarget} />;
      case "upside": return <Trend value={p.targetUpside}><Percent value={p.targetUpside} /></Trend>;
      default: return <Trend value={p.changes[column]}><Percent value={p.changes[column]} /></Trend>;
    }
  };
  const shownPositions = (data?.positions ?? []).filter(p => !classFilter || p.assetClass === classFilter);

  if (asset) return <AssetPage key={asset} symbol={asset} onOpenAsset={setAsset} onBack={() => setAsset(null)} onOpenAnalysis={onOpenAnalysis} onNewAnalysis={onNewAnalysis} onUpgrade={onUpgrade} onUsageChange={onUsageChange} />;

  return <div className="-mx-4 -mb-4 min-h-full bg-white p-4 text-[#1e1e2a] md:-m-8 md:p-8">
    <div className="mx-auto max-w-[934px] pb-20">
      <h1 className="text-[28px] font-normal tracking-tight sm:text-[32px]">{en ? "Portfolio" : "Carteira"}</h1>
      <div className="mt-4 flex flex-wrap gap-2">
        <button type="button" onClick={() => { setFormError(""); setDraft(blank("executed")); }} className={`${pill} bg-[#5266eb] text-white hover:bg-[#4255d6]`}><Plus size={16} aria-hidden="true" />{en ? "Add trade" : "Registrar operação"}</button>
        <button type="button" onClick={() => { setFormError(""); setDraft(blank("planned")); }} className={`${pill} bg-[#f0f0f3] text-[#1e1e2a] hover:bg-[#e6e6eb]`}><CalendarClock size={16} aria-hidden="true" />{en ? "Plan a trade" : "Planejar operação"}</button>
      </div>

      <div role="tablist" aria-label={en ? "Portfolio sections" : "Seções da carteira"} className="-mx-4 mt-6 flex gap-6 overflow-x-auto border-b border-[#ededf0] px-4 no-scrollbar md:mx-0 md:px-0">
        {tabs.map(([key, Icon, text]) => <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)} className={`-mb-px flex shrink-0 items-center gap-2 border-b-2 pb-3 pt-1 text-[15px] transition ${tab === key ? "border-[#5266eb] text-[#1e1e2a]" : "border-transparent text-[#70707d] hover:text-[#1e1e2a]"}`}><Icon size={17} aria-hidden="true" />{text}</button>)}
      </div>

      {error && <p role="alert" className="mt-6 rounded-xl border border-[#f3c9c9] bg-[#fdf3f3] p-4 text-sm text-[#a12b2b]">{error} <button type="button" onClick={load} className="ml-2 font-medium underline">{en ? "Try again" : "Tentar de novo"}</button></p>}
      {loading && !data && <p className="mt-10 flex items-center gap-2 text-sm text-[#70707d]"><Loader2 size={16} className="animate-spin" aria-hidden="true" />{en ? "Loading your portfolio…" : "Carregando sua carteira…"}</p>}

      {data && s && kpis && <div role="tabpanel" className="mt-6 min-w-0">
        {tab === "overview" && <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
          <Card title={en ? "Portfolio value" : "Valor da carteira"}>
            <p className="flex flex-wrap items-baseline gap-x-3 text-[34px] leading-tight"><Money value={s.value} /><Trend value={s.dayChange}><Money value={s.dayChange} signed className="text-base" /><Percent value={s.dayChangePercent} className="text-base" /></Trend></p>
            <p className="mt-2 text-sm text-[#70707d]">{en ? "Today · invested" : "Hoje · investido"} <Money value={s.cost} /> · <Trend value={s.value - s.cost}><Percent value={s.cost ? (s.value / s.cost - 1) * 100 : null} /></Trend></p>
            {s.unpriced.length > 0 && <p className="mt-2 text-xs text-[#a15c00]">{en ? "No quote right now for " : "Sem cotação agora para "}{s.unpriced.join(", ")}{en ? ", left out of the total." : ", fora do total."}</p>}
          </Card>
          <Card title={<span className="flex items-center gap-2"><Bell size={16} aria-hidden="true" />{en ? "Notifications" : "Notificações"}</span>}>
            <div role="group" aria-label={en ? "Filter notifications" : "Filtrar notificações"} className="-mx-5 mb-3 flex gap-2 overflow-x-auto px-5 pb-1 no-scrollbar sm:mx-0 sm:flex-wrap sm:px-0">
              {kinds.map(([key, text]) => { const count = key === "all" ? data.events.length : data.events.filter(e => e.type === key).length; return <button key={key} type="button" aria-pressed={kind === key} onClick={() => setKind(key)} className={`h-8 shrink-0 rounded-full border px-3 text-sm transition ${kind === key ? "border-transparent bg-[#e8ebfc] text-[#3b4bc8]" : "border-[#e6e6eb] text-[#1e1e2a] hover:bg-[#f7f7f9]"}`}>{text} <span className="text-[#70707d]">{count}</span></button>; })}
            </div>
            {notices.length ? <ul className="-mx-2">{notices.map(eventRow)}</ul> : <p className="py-4 text-sm text-[#70707d]">{en ? "Nothing of this kind for your holdings in the last 12 months." : "Nada desse tipo para os seus ativos nos últimos 12 meses."}</p>}
          </Card>
        </div>}

        {tab === "summary" && <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
          {/* Swipeable on phones, a grid from md up. */}
          <div>
            <div ref={carousel} onScroll={e => { const el = e.currentTarget; setSlide(Math.round(el.scrollLeft / Math.max(1, el.clientWidth * 0.88))); }} className="-mx-4 flex snap-x snap-mandatory gap-3 overflow-x-auto scroll-px-4 px-4 no-scrollbar md:mx-0 md:grid md:grid-cols-2 md:gap-6 md:overflow-visible md:px-0">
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
                <ul className="space-y-3">{slices.map(sl => <li key={sl.label} className="flex items-center gap-3 text-sm"><span aria-hidden="true" className="h-3.5 w-3.5 shrink-0 rounded" style={{ background: sl.color }} /><span className="flex-1">{sl.label}</span><span className="text-[#1e1e2a]"><Share value={s.value ? sl.value / s.value * 100 : null} /></span></li>)}</ul>
              </div>
            </Card>}

            {data.history.length > 0 && <Card title={en ? "Portfolio over time" : "Evolução do patrimônio"}>
              <div className="mb-4 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[#70707d]"><span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-[#5266eb]" />{en ? "Invested" : "Investido"}</span><span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-[#b9c2f7]" />{en ? "Gain" : "Ganho"}</span>{data.history.some(h => h.value < h.invested) && <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-[#f1b3b3]" />{en ? "Below cost (line = invested)" : "Abaixo do investido (linha = investido)"}</span>}</div>
              {/* Phones scroll the months sideways instead of squeezing twelve bars into a few pixels each. */}
              <div className="-mx-5 overflow-x-auto px-5 pt-2 no-scrollbar sm:mx-0 sm:px-0">
                <div className="flex min-w-[520px] gap-2 sm:min-w-0">
                  <div className="relative h-52 w-12 shrink-0 text-right text-[11px] text-[#70707d]">{[1, 0.5, 0].map(f => <span key={f} className="absolute right-1 -translate-y-1/2" style={{ top: `${(1 - f) * 100}%` }}><Money value={peak * f} compact /></span>)}</div>
                  <div className="min-w-0 flex-1">
                    <div className="relative flex h-52 items-end gap-2 border-b border-[#ededf0]" role="img" aria-label={data.history.map(h => `${monthLabel(h.month)}: ${Math.round(h.value)}`).join(", ")}>
                      {[1, 0.5].map(f => <div key={f} aria-hidden="true" className="pointer-events-none absolute inset-x-0 border-t border-dashed border-[#ededf0]" style={{ top: `${(1 - f) * 100}%` }} />)}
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
                    <div className="mt-2 flex gap-2">{data.history.map(h => <span key={h.month} className="min-w-0 flex-1 text-center text-[11px] text-[#70707d]">{monthLabel(h.month)}</span>)}</div>
                  </div>
                </div>
              </div>
              <p className="mt-3 text-xs text-[#70707d]">{en ? "Peak" : "Máximo"} <Money value={peakValue} compact /> · {en ? "month-end values" : "valores no fim de cada mês"}</p>
            </Card>}
            {s.noHistory.length > 0 && <p className="-mt-4 text-xs text-[#a15c00]">{en ? "No price history for " : "Sem histórico de preço para "}{s.noHistory.join(", ")}{en ? ", left out of the portfolio chart." : ", fora do gráfico de evolução."}</p>}

            <section>
              <h2 className="mb-3 text-xl">{en ? "My holdings" : "Meus ativos"} <span className="text-base text-[#70707d]">({data.positions.length})</span></h2>
              <div className="grid grid-cols-[minmax(0,1fr)] gap-3">{groups.map(g => { const Icon = CLASSES[g.key].icon; return <button key={g.key} type="button" onClick={() => { setClassFilter(g.key); setTab("positions"); }} className="w-full rounded-xl border border-[#e6e6eb] bg-white p-4 text-left transition hover:border-[#c9cdf5] sm:p-5">
                <span className="flex items-center gap-3"><span aria-hidden="true" className="relative flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#f0f0f3] text-[#5a5a68]"><Icon size={17} /><Flag country={g.key === "stocks" ? "US" : "BR"} size={15} className="absolute -bottom-0.5 -right-0.5 ring-2 ring-white" /></span><span className="flex-1 text-base">{label(g.key)} <span className="text-[#70707d]">({g.rows.length} {g.rows.length === 1 ? (en ? "asset" : "ativo") : (en ? "assets" : "ativos")})</span></span><ChevronRight size={18} className="text-[#70707d]" aria-hidden="true" /></span>
                <span className="mt-4 grid grid-cols-3 gap-2 text-sm">
                  <span><span className="block text-xs text-[#70707d]">{en ? "Total value" : "Valor total"}</span><Money value={g.value} compact className="text-base" /></span>
                  <span><span className="block text-xs text-[#70707d]">{en ? "Return" : "Rentabilidade"}</span><Pill value={g.gainPercent} /></span>
                  <span><span className="block text-xs text-[#70707d]">{en ? "% of portfolio" : "% na carteira"}</span><span className="inline-flex items-center gap-1 text-base"><PieChart size={14} aria-hidden="true" className="text-[#70707d]" /><Share value={g.weight} digits={0} /></span></span>
                </span>
              </button>; })}</div>
            </section>
          </>}
          {data.positions.length === 0 && <div className="rounded-xl border border-dashed border-[#dcdce3] p-10 text-center"><p className="text-sm text-[#70707d]">{en ? "Your portfolio is empty." : "Sua carteira está vazia."}</p><button type="button" onClick={() => setDraft(blank("executed"))} className={`${pill} mt-4 bg-[#5266eb] text-white hover:bg-[#4255d6]`}><Plus size={16} aria-hidden="true" />{en ? "Add your first position" : "Registrar primeira posição"}</button></div>}
        </div>}

        {tab === "positions" && (data.positions.length === 0 ? <p className="rounded-xl border border-dashed border-[#dcdce3] p-10 text-center text-sm text-[#70707d]">{en ? "Your portfolio is empty." : "Sua carteira está vazia."}</p> : <>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <button type="button" aria-expanded={picking} onClick={() => setPicking(!picking)} className={`${pill} border border-[#e6e6eb] text-[#1e1e2a] hover:bg-[#f7f7f9]`}><Columns3 size={16} aria-hidden="true" />{en ? "Columns" : "Colunas"}</button>
            {classFilter && <button type="button" onClick={() => setClassFilter(null)} className={`${pill} bg-[#e8ebfc] text-[#3b4bc8]`}>{label(classFilter)}<X size={14} aria-label={en ? "Clear filter" : "Limpar filtro"} /></button>}
          </div>
          <SectorMix positions={shownPositions} authorized={searchAuthorized} en={en} />
          {picking && <fieldset className="mb-4 rounded-xl border border-[#e6e6eb] p-4"><legend className="px-1 text-sm text-[#70707d]">{en ? "Show columns" : "Mostrar colunas"}</legend>
            <div className="grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-4">{COLUMNS.map(c => <label key={c} className="flex min-h-9 items-center gap-2 text-sm"><input type="checkbox" checked={columns.includes(c)} onChange={() => toggleColumn(c)} className="h-4 w-4 accent-[#5266eb]" />{columnLabel[c]}</label>)}</div>
          </fieldset>}
          <div className="-mx-4 overflow-x-auto md:mx-0"><table className="w-full border-collapse text-left">
            <caption className="sr-only">{en ? "Holdings" : "Ativos da carteira"}</caption>
            <thead><tr><th className={`${th} sticky left-0 z-10 bg-white pl-4 md:pl-3`}>Ticker</th>{columns.map(c => <th key={c} className={`${th} whitespace-nowrap text-right`}>{columnLabel[c]}</th>)}</tr></thead>
            <tbody>{shownPositions.map(p => <tr key={p.symbol} className="group">
              <td className={`${td} sticky left-0 z-10 bg-white pl-4 group-hover:bg-[#fafafb] md:pl-3`}><button type="button" onClick={() => setAsset(p.symbol)} className="flex items-center gap-2 text-[#1e1e2a] hover:text-[#5266eb] hover:underline"><Avatar symbol={p.symbol} flag />{p.symbol}</button></td>
              {columns.map(c => <td key={c} className={`${td} whitespace-nowrap text-right group-hover:bg-[#fafafb]`}>{cell(p, c)}</td>)}
            </tr>)}</tbody>
          </table></div>
        </>)}

        {tab === "income" && <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
          <Card title={en ? "Dividends, last 12 months" : "Proventos nos últimos 12 meses"}><p className="text-[30px] leading-tight text-[#188a5a]"><Money value={received} /></p><p className="mt-2 text-xs text-[#70707d]">{en ? "Per-share amount times the shares you held before each ex-date, for Brazilian holdings." : "Valor por ação vezes as ações que você tinha antes de cada data ex, nos ativos brasileiros."}</p></Card>
          <Card title={en ? "Events" : "Eventos"}>{data.events.length ? <ul className="-mx-2">{data.events.map(eventRow)}</ul> : <p className="text-sm text-[#70707d]">{en ? "Nothing yet." : "Nada por enquanto."}</p>}</Card>
        </div>}

        {tab === "trades" && (data.transactions.length === 0 ? <p className="rounded-xl border border-dashed border-[#dcdce3] p-10 text-center text-sm text-[#70707d]">{en ? "No trades yet." : "Nenhuma operação ainda."}</p> :
          <ul className="divide-y divide-[#ededf0] rounded-xl border border-[#e6e6eb]">{data.transactions.map(t => { const currency = currencyOf(t.symbol); return <li key={t.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 p-4">
            <Avatar symbol={t.symbol} flag />
            <span className="min-w-0 flex-1"><span className="block text-sm">{t.side === "buy" ? (en ? "Buy" : "Compra") : (en ? "Sale" : "Venda")} · {t.symbol}{t.status === "planned" && <span className="ml-2 rounded-full bg-[#fff4e0] px-2 py-0.5 text-xs text-[#8a5a00]">{en ? "Planned" : "Planejada"}</span>}</span><span className="block text-xs text-[#70707d]">{date(t.trade_date)} · {t.quantity.toLocaleString(en ? "en-US" : "pt-BR")} × <Money value={t.price} currency={currency} /></span></span>
            <Money value={(t.side === "buy" ? -1 : 1) * t.quantity * t.price} currency={currency} signed className={`text-sm ${t.side === "sell" ? "text-[#188a5a]" : ""}`} />
            <span className="flex w-full justify-end gap-4 text-sm sm:w-auto">{confirming === t.id ? <>
              <button type="button" onClick={() => void remove(t.id)} className="text-[#d03f3f] hover:underline">{en ? "Confirm delete" : "Confirmar exclusão"}</button>
              <button type="button" onClick={() => setConfirming(null)} className="text-[#70707d] hover:underline">{en ? "Cancel" : "Cancelar"}</button></> : <>
              {t.status === "planned" && <button type="button" onClick={() => edit(t, true)} className="text-[#5266eb] hover:underline">{en ? "Mark as done" : "Marcar executada"}</button>}
              <button type="button" onClick={() => edit(t)} className="text-[#5266eb] hover:underline">{en ? "Edit" : "Editar"}</button>
              <button type="button" onClick={() => setConfirming(t.id)} className="text-[#70707d] hover:underline">{en ? "Delete" : "Excluir"}</button></>}</span>
          </li>; })}</ul>)}

      </div>}
    </div>

    {draft && <dialog ref={dialog} aria-labelledby="trade-title" onCancel={e => { e.preventDefault(); if (!saving) setDraft(null); }} className="m-auto w-[min(440px,calc(100vw-2rem))] rounded-2xl border border-[#e6e6eb] bg-white p-0 text-[#1e1e2a] shadow-2xl backdrop:bg-[#1e1e2a]/40">
      <form onSubmit={submit} className="p-6">
        <div className="mb-5 flex items-center justify-between"><h2 id="trade-title" className="text-xl">{draft.id ? (en ? "Edit trade" : "Editar operação") : draft.status === "planned" ? (en ? "Plan a trade" : "Planejar operação") : (en ? "Add trade" : "Registrar operação")}</h2><button type="button" onClick={() => setDraft(null)} aria-label={en ? "Close" : "Fechar"} className="rounded-full p-1.5 text-[#70707d] hover:bg-[#f0f0f3]"><X size={18} /></button></div>
        <div role="group" aria-label={en ? "Trade type" : "Tipo de operação"} className="mb-4 grid grid-cols-2 rounded-full bg-[#f0f0f3] p-1">
          {(["buy", "sell"] as const).map(side => <button key={side} type="button" aria-pressed={draft.side === side} onClick={() => setDraft({ ...draft, side })} className={`h-8 rounded-full text-sm transition ${draft.side === side ? "bg-white shadow-sm" : "text-[#70707d]"}`}>{side === "buy" ? (en ? "Buy" : "Compra") : (en ? "Sale" : "Venda")}</button>)}
        </div>
        <div className="grid grid-cols-2 gap-4">
          <div className="block text-sm text-[#70707d]"><label htmlFor="trade-ticker">Ticker</label><TickerPicker id="trade-ticker" value={draft.symbol} onChange={symbol => { setDraft({ ...draft, symbol }); setFormError(""); }} authorized={searchAuthorized} en={en} /></div>
          {([["trade_date", en ? "Date" : "Data", "date", ""], ["quantity", en ? "Quantity" : "Quantidade", "text", "100"], ["price", en ? "Price per share" : "Preço por ação", "text", "35,20"]] as const).map(([key, text, type, placeholder]) =>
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
