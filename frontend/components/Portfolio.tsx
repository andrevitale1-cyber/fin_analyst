"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "@clerk/nextjs";
import { useLocale } from "next-intl";
import { ArrowDownRight, ArrowUpRight, CalendarClock, Coins, FileText, Loader2, Plus, X } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "https://api-finanalyzer.onrender.com";

type Position = { symbol: string; quantity: number; averagePrice: number; currency: string; price: number | null; changePercent: number | null; value: number | null; dayChange: number | null; cost: number | null; gain: number | null; gainPercent: number | null; weight: number | null };
type Event = { type: "planned" | "dividend" | "results"; symbol: string; date: string | null; side?: "buy" | "sell"; quantity?: number; price?: number; perShare?: number; amount?: number; currency?: string; year?: number; quarter?: number; url?: string | null };
type Trade = { id: number; symbol: string; side: "buy" | "sell"; status: "executed" | "planned"; quantity: number; price: number; trade_date: string; note: string };
type Data = { summary: { value: number; cost: number; dayChange: number; dayChangePercent: number | null; return12m: number | null; return12mSince: string | null; unpriced: string[] }; positions: Position[]; events: Event[]; transactions: Trade[] };
type Draft = Omit<Trade, "id" | "quantity" | "price"> & { id?: number; quantity: string; price: string };

// API errors come as "pt / en"; show the reader's half.
const message = (detail: unknown, en: boolean, fallback: string) => typeof detail === "string" ? (detail.split(" / ")[en ? 1 : 0] || detail) : fallback;
const today = () => new Date().toLocaleDateString("en-CA");
const blank = (status: Trade["status"]): Draft => ({ symbol: "", side: "buy", status, quantity: "", price: "", trade_date: today(), note: "" });

// Mercury-style amount: whole part at full size, cents raised and smaller.
function Money({ value, currency = "BRL", signed = false, className = "" }: { value: number | null | undefined; currency?: string; signed?: boolean; className?: string }) {
  const locale = useLocale();
  if (value == null || !Number.isFinite(value)) return <span className={className}>—</span>;
  const text = new Intl.NumberFormat(locale === "en" ? "en-US" : "pt-BR", { style: "currency", currency, minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: signed ? "exceptZero" : "auto" }).format(value);
  const cut = Math.max(text.lastIndexOf(","), text.lastIndexOf("."));
  return <span className={`tabular-nums ${className}`}>{text.slice(0, cut)}<span className="ml-px align-super text-[0.6em]">{text.slice(cut)}</span></span>;
}

function Percent({ value, className = "" }: { value: number | null | undefined; className?: string }) {
  const locale = useLocale();
  if (value == null || !Number.isFinite(value)) return <span className={className}>—</span>;
  return <span className={`tabular-nums ${className}`}>{new Intl.NumberFormat(locale === "en" ? "en-US" : "pt-BR", { maximumFractionDigits: 2, minimumFractionDigits: 2, signDisplay: "exceptZero" }).format(value)}%</span>;
}

function Trend({ value, children }: { value: number | null | undefined; children: React.ReactNode }) {
  const up = (value ?? 0) >= 0, Icon = up ? ArrowUpRight : ArrowDownRight;
  return <span className={`inline-flex items-center gap-1 ${value == null ? "text-[#70707d]" : up ? "text-[#188a5a]" : "text-[#d03f3f]"}`}>{value != null && <Icon size={16} aria-hidden="true" />}{children}</span>;
}

function Avatar({ symbol }: { symbol: string }) {
  return <span aria-hidden="true" className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#e5eff0] text-[10px] font-semibold uppercase tracking-wide text-[#4d6a6e]">{symbol.replace(/[^A-Z]/g, "").slice(0, 2)}</span>;
}

function Card({ title, action, children, className = "" }: { title: string; action?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return <section className={`rounded-xl border border-[#e6e6eb] bg-white p-6 ${className}`}><div className="mb-3 flex min-h-8 items-center justify-between gap-3"><h3 className="text-[15px] text-[#1e1e2a]">{title}</h3>{action}</div>{children}</section>;
}

export default function Portfolio() {
  const locale = useLocale(), en = locale === "en";
  const { getToken } = useAuth();
  const [data, setData] = useState<Data | null>(null);
  const [loading, setLoading] = useState(true), [error, setError] = useState("");
  const [tab, setTab] = useState<"positions" | "transactions">("positions");
  const [draft, setDraft] = useState<Draft | null>(null), [saving, setSaving] = useState(false), [formError, setFormError] = useState("");
  const [confirming, setConfirming] = useState<number | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const date = (value: string) => new Intl.DateTimeFormat(en ? "en-US" : "pt-BR", { timeZone: "UTC", day: "2-digit", month: "short", year: "numeric" }).format(new Date(value + "T00:00:00Z"));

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

  const edit = (t: Trade, execute = false) => setDraft({ ...t, quantity: String(t.quantity), price: String(t.price), ...(execute ? { status: "executed", trade_date: today() } : {}) });
  const s = data?.summary;
  const pill = "inline-flex h-9 items-center gap-2 rounded-full px-4 text-sm transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#5266eb]";
  const th = "px-3 py-2 text-xs font-normal text-[#70707d]";
  const td = "border-t border-[#ededf0] px-3 py-3 text-sm text-[#1e1e2a]";

  return <div className="-mx-4 -mb-4 min-h-full bg-white p-4 text-[#1e1e2a] md:-m-8 md:p-8">
    <div className="mx-auto max-w-[934px] pb-20">
      <h1 className="text-[32px] font-normal tracking-tight">{en ? "Portfolio" : "Carteira"}</h1>
      <div className="mt-5 flex flex-wrap gap-2">
        <button type="button" onClick={() => { setFormError(""); setDraft(blank("executed")); }} className={`${pill} bg-[#5266eb] text-white hover:bg-[#4255d6]`}><Plus size={16} aria-hidden="true" />{en ? "Add trade" : "Registrar operação"}</button>
        <button type="button" onClick={() => { setFormError(""); setDraft(blank("planned")); }} className={`${pill} bg-[#f0f0f3] text-[#1e1e2a] hover:bg-[#e6e6eb]`}><CalendarClock size={16} aria-hidden="true" />{en ? "Plan a trade" : "Planejar compra ou venda"}</button>
      </div>

      {error && <p role="alert" className="mt-6 rounded-xl border border-[#f3c9c9] bg-[#fdf3f3] p-4 text-sm text-[#a12b2b]">{error} <button type="button" onClick={load} className="ml-2 font-medium underline">{en ? "Try again" : "Tentar de novo"}</button></p>}
      {loading && !data && <p className="mt-10 flex items-center gap-2 text-sm text-[#70707d]"><Loader2 size={16} className="animate-spin" aria-hidden="true" />{en ? "Loading your portfolio…" : "Carregando sua carteira…"}</p>}

      {data && <>
        <h2 className="mt-10 text-xl">{en ? "Summary" : "Resumo"}</h2>
        <div className="mt-4 grid gap-6 lg:grid-cols-[1.35fr_1fr]">
          <div className="grid gap-6">
            <Card title={en ? "Portfolio value" : "Valor atual da carteira"}>
              <p className="text-[32px] leading-tight"><Money value={s!.value} /></p>
              <p className="mt-2 text-sm text-[#70707d]">{en ? "Invested" : "Investido"} <Money value={s!.cost} /> · <Trend value={s!.value - s!.cost}><Money value={s!.value - s!.cost} signed /></Trend></p>
              {s!.unpriced.length > 0 && <p className="mt-2 text-xs text-[#a15c00]">{en ? "No quote right now for " : "Sem cotação agora para "}{s!.unpriced.join(", ")}.</p>}
            </Card>
            <div className="grid gap-6 sm:grid-cols-2">
              <Card title={en ? "Today" : "Variação diária"}>
                <p className="text-2xl"><Trend value={s!.dayChange}><Money value={s!.dayChange} signed /></Trend></p>
                <p className="mt-1 text-sm text-[#70707d]"><Percent value={s!.dayChangePercent} /></p>
              </Card>
              <Card title={en ? "Last 12 months" : "Rentabilidade 12 meses"}>
                <p className="text-2xl"><Trend value={s!.return12m}><Percent value={s!.return12m} /></Trend></p>
                <p className="mt-1 text-xs leading-5 text-[#70707d]">{s!.return12mSince && s!.return12mSince > new Date(Date.now() - 360 * 864e5).toLocaleDateString("en-CA") ? `${en ? "Since" : "Desde"} ${date(s!.return12mSince)} · ` : ""}{en ? "Time-weighted, price only" : "Ponderada no tempo, só preço"}</p>
              </Card>
            </div>
          </div>
          <Card title={en ? "Events" : "Eventos"} className="lg:row-span-1">
            {data.events.length === 0 ? <p className="py-6 text-sm text-[#70707d]">{en ? "Dividends, earnings releases and your planned trades show up here." : "Dividendos, divulgações de resultado e suas operações planejadas aparecem aqui."}</p> :
              <ul className="-mx-2 max-h-[372px] overflow-y-auto">{data.events.map((e, i) => {
                const Icon = e.type === "dividend" ? Coins : e.type === "results" ? FileText : CalendarClock;
                const title = e.type === "dividend" ? `${en ? "Dividends" : "Proventos"} · ${e.symbol}` : e.type === "results" ? `${e.symbol} ${en ? `reported Q${e.quarter} ${e.year}` : `divulgou o ${e.quarter}T${String(e.year).slice(2)}`}` : `${e.side === "buy" ? (en ? "Planned buy" : "Compra planejada") : (en ? "Planned sale" : "Venda planejada")} · ${e.symbol}`;
                return <li key={`${e.type}-${e.symbol}-${e.date}-${i}`} className="flex items-center gap-3 rounded-lg px-2 py-2.5 hover:bg-[#f7f7f9]">
                  <span aria-hidden="true" className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#f0f0f3] text-[#5a5a68]"><Icon size={15} /></span>
                  <span className="min-w-0 flex-1"><span className="block truncate text-sm">{title}</span><span className="block truncate text-xs text-[#70707d]">
                    {e.type === "dividend" && <>{en ? "Ex-date" : "Data ex"} {date(e.date!)} · <Money value={e.perShare} currency={e.currency} /> {en ? "per share" : "por ação"}</>}
                    {e.type === "results" && (e.url?.startsWith("https://") ? <a href={e.url} target="_blank" rel="noopener noreferrer" className="text-[#5266eb] hover:underline">{en ? "Official release" : "Release oficial"}</a> : (en ? "Official release available" : "Release oficial disponível"))}
                    {e.type === "planned" && <>{date(e.date!)} · {e.quantity} × <Money value={e.price} currency={/^[A-Z]{4}\d{1,2}$/.test(e.symbol) ? "BRL" : "USD"} /></>}
                  </span></span>
                  {e.type === "dividend" && <Money value={e.amount} currency={e.currency} className="text-sm text-[#188a5a]" />}
                </li>;
              })}</ul>}
          </Card>
        </div>

        <div className="mt-12 flex flex-wrap items-center gap-2" role="tablist" aria-label={en ? "Portfolio sections" : "Seções da carteira"}>
          {([["positions", en ? "Portfolio" : "Carteira"], ["transactions", en ? "Trades" : "Movimentações"]] as const).map(([key, label]) =>
            <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)} className={`h-8 rounded-full border px-3 text-sm transition ${tab === key ? "border-transparent bg-[#e8ebfc] text-[#3b4bc8]" : "border-[#e6e6eb] text-[#1e1e2a] hover:bg-[#f7f7f9]"}`}>{label}</button>)}
        </div>

        <div className="mt-4 overflow-x-auto" role="tabpanel">
          {tab === "positions" && (data.positions.length === 0 ?
            <div className="rounded-xl border border-dashed border-[#dcdce3] p-10 text-center"><p className="text-sm text-[#70707d]">{en ? "Your portfolio is empty." : "Sua carteira está vazia."}</p><button type="button" onClick={() => setDraft(blank("executed"))} className={`${pill} mt-4 bg-[#5266eb] text-white hover:bg-[#4255d6]`}><Plus size={16} aria-hidden="true" />{en ? "Add your first position" : "Registrar primeira posição"}</button></div> :
            <table className="w-full min-w-[760px] border-collapse text-left">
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
            </table>)}

          {tab === "transactions" && (data.transactions.length === 0 ? <p className="rounded-xl border border-dashed border-[#dcdce3] p-10 text-center text-sm text-[#70707d]">{en ? "No trades yet." : "Nenhuma operação ainda."}</p> :
            <table className="w-full min-w-[760px] border-collapse text-left">
              <caption className="sr-only">{en ? "Trades" : "Movimentações"}</caption>
              <thead><tr><th className={th}>{en ? "Date" : "Data"}</th><th className={th}>Ticker</th><th className={th}>{en ? "Type" : "Tipo"}</th><th className={`${th} text-right`}>{en ? "Qty" : "Qtde"}</th><th className={`${th} text-right`}>{en ? "Price" : "Preço"}</th><th className={`${th} text-right`}>Total</th><th className={th}><span className="sr-only">{en ? "Actions" : "Ações"}</span></th></tr></thead>
              <tbody>{data.transactions.map(t => { const currency = /^[A-Z]{4}\d{1,2}$/.test(t.symbol) ? "BRL" : "USD"; return <tr key={t.id} className="hover:bg-[#fafafb]">
                <td className={td}>{date(t.trade_date)}</td>
                <td className={td}><span className="flex items-center gap-3"><Avatar symbol={t.symbol} />{t.symbol}</span></td>
                <td className={td}>{t.side === "buy" ? (en ? "Buy" : "Compra") : (en ? "Sale" : "Venda")}{t.status === "planned" && <span className="ml-2 rounded-full bg-[#fff4e0] px-2 py-0.5 text-xs text-[#8a5a00]">{en ? "Planned" : "Planejada"}</span>}</td>
                <td className={`${td} text-right tabular-nums`}>{t.quantity.toLocaleString(en ? "en-US" : "pt-BR")}</td>
                <td className={`${td} text-right`}><Money value={t.price} currency={currency} /></td>
                <td className={`${td} text-right`}><Money value={(t.side === "buy" ? -1 : 1) * t.quantity * t.price} currency={currency} signed className={t.side === "sell" ? "text-[#188a5a]" : ""} /></td>
                <td className={`${td} whitespace-nowrap text-right text-sm`}>{confirming === t.id ? <>
                  <button type="button" onClick={() => void remove(t.id)} className="mr-3 text-[#d03f3f] hover:underline">{en ? "Confirm delete" : "Confirmar exclusão"}</button>
                  <button type="button" onClick={() => setConfirming(null)} className="text-[#70707d] hover:underline">{en ? "Cancel" : "Cancelar"}</button></> : <>
                  {t.status === "planned" && <button type="button" onClick={() => edit(t, true)} className="mr-3 text-[#5266eb] hover:underline">{en ? "Mark as done" : "Marcar executada"}</button>}
                  <button type="button" onClick={() => edit(t)} className="mr-3 text-[#5266eb] hover:underline">{en ? "Edit" : "Editar"}</button>
                  <button type="button" onClick={() => setConfirming(t.id)} className="text-[#70707d] hover:underline">{en ? "Delete" : "Excluir"}</button></>}</td>
              </tr>; })}</tbody>
            </table>)}
        </div>
        <p className="mt-8 text-xs text-[#9a9aa6]">{en ? "Quotes from brapi, Twelve Data or Yahoo Finance; US holdings converted to BRL at today's rate. Educational information, not investment advice." : "Cotações da brapi, Twelve Data ou Yahoo Finance; ativos dos EUA convertidos para reais pelo câmbio de hoje. Conteúdo informativo, não é recomendação de investimento."}</p>
      </>}
    </div>

    {draft && <dialog ref={dialog} aria-labelledby="trade-title" onCancel={e => { e.preventDefault(); if (!saving) setDraft(null); }} className="m-auto w-[min(440px,calc(100vw-2rem))] rounded-2xl border border-[#e6e6eb] bg-white p-0 text-[#1e1e2a] shadow-2xl backdrop:bg-[#1e1e2a]/40">
      <form onSubmit={submit} className="p-6">
        <div className="mb-5 flex items-center justify-between"><h2 id="trade-title" className="text-xl">{draft.id ? (en ? "Edit trade" : "Editar operação") : draft.status === "planned" ? (en ? "Plan a trade" : "Planejar operação") : (en ? "Add trade" : "Registrar operação")}</h2><button type="button" onClick={() => setDraft(null)} aria-label={en ? "Close" : "Fechar"} className="rounded-full p-1.5 text-[#70707d] hover:bg-[#f0f0f3]"><X size={18} /></button></div>
        <div role="group" aria-label={en ? "Trade type" : "Tipo de operação"} className="mb-4 grid grid-cols-2 rounded-full bg-[#f0f0f3] p-1">
          {(["buy", "sell"] as const).map(side => <button key={side} type="button" aria-pressed={draft.side === side} onClick={() => setDraft({ ...draft, side })} className={`h-8 rounded-full text-sm transition ${draft.side === side ? "bg-white shadow-sm" : "text-[#70707d]"}`}>{side === "buy" ? (en ? "Buy" : "Compra") : (en ? "Sale" : "Venda")}</button>)}
        </div>
        <div className="grid grid-cols-2 gap-4">
          {([["symbol", "Ticker", "text", "PETR4"], ["trade_date", en ? "Date" : "Data", "date", ""], ["quantity", en ? "Quantity" : "Quantidade", "text", "100"], ["price", en ? "Price per share" : "Preço por ação", "text", "35,20"]] as const).map(([key, label, type, placeholder]) =>
            <label key={key} className="block text-sm text-[#70707d]">{label}<input required type={type} inputMode={key === "quantity" || key === "price" ? "decimal" : undefined} pattern={key === "quantity" || key === "price" ? "[0-9]+([.,][0-9]+)?" : undefined} placeholder={placeholder} value={draft[key]} onChange={e => setDraft({ ...draft, [key]: e.target.value })} className="mt-1 block h-10 w-full rounded-lg border border-[#dcdce3] px-3 text-[#1e1e2a] focus:border-[#5266eb] focus:outline-none focus:ring-2 focus:ring-[#5266eb]/20" /></label>)}
        </div>
        <label className="mt-4 flex items-center gap-2 text-sm"><input type="checkbox" checked={draft.status === "planned"} onChange={e => setDraft({ ...draft, status: e.target.checked ? "planned" : "executed" })} className="h-4 w-4 accent-[#5266eb]" />{en ? "Planned (not executed yet)" : "Planejada (ainda não executada)"}</label>
        <label className="mt-4 block text-sm text-[#70707d]">{en ? "Note (optional)" : "Nota (opcional)"}<input maxLength={200} value={draft.note} onChange={e => setDraft({ ...draft, note: e.target.value })} className="mt-1 block h-10 w-full rounded-lg border border-[#dcdce3] px-3 text-[#1e1e2a] focus:border-[#5266eb] focus:outline-none focus:ring-2 focus:ring-[#5266eb]/20" /></label>
        {formError && <p role="alert" className="mt-4 text-sm text-[#a12b2b]">{formError}</p>}
        <div className="mt-6 flex justify-end gap-2">
          <button type="button" onClick={() => setDraft(null)} className={`${pill} bg-[#f0f0f3] hover:bg-[#e6e6eb]`}>{en ? "Cancel" : "Cancelar"}</button>
          <button type="submit" disabled={saving} className={`${pill} bg-[#5266eb] text-white hover:bg-[#4255d6] disabled:opacity-60`}>{saving && <Loader2 size={16} className="animate-spin" aria-hidden="true" />}{en ? "Save" : "Salvar"}</button>
        </div>
      </form>
    </dialog>}
  </div>;
}
