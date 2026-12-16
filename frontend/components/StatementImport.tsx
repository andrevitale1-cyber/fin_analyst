"use client";

import { useEffect, useRef, useState } from "react";
import { useLocale } from "next-intl";
import { AlertTriangle, FileUp, Loader2, X } from "lucide-react";
import { Money } from "./Portfolio";

type Status = "ready" | "review" | "duplicate" | "oversold" | "future";
type Row = { symbol: string; side: "buy" | "sell"; quantity: number; price: number; trade_date: string; note: string; status: Status };
type Preview = { label: string; rows: Row[]; skipped: { reason: string; count: number }[] };
type Request = (path: string, init?: RequestInit) => Promise<{ imported?: number; alreadySaved?: boolean } & Partial<Preview>>;

// Rows that would save as they are; the others start unticked so the person decides.
const PICKED: Status[] = ["ready", "review"];
const MAX_BATCH = 2000; // the API takes one account's whole trade limit per import
const pill = "inline-flex h-9 items-center gap-2 rounded-full px-4 text-sm transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#5266eb] disabled:opacity-60";

export default function StatementImport({ request, onImported, variant, onDismiss }: { request: Request; onImported: () => void; variant: "banner" | "pill"; onDismiss?: () => void }) {
  const en = useLocale() === "en";
  const input = useRef<HTMLInputElement>(null), dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false), [error, setError] = useState(""), [done, setDone] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null), [picked, setPicked] = useState<Set<number>>(new Set());
  // One id per review screen: a resend after a lost response is recognised by the API and saves nothing twice.
  const [importId, setImportId] = useState("");
  const [help, setHelp] = useState(false);

  useEffect(() => {
    const element = dialog.current;
    if (!preview || !element) return;
    element.showModal();
    return () => element.close();
  }, [preview]);

  const upload = async (file: File) => {
    setBusy(true); setError(""); setDone("");
    const form = new FormData();
    form.append("file", file);
    try {
      const body = await request("/import/preview", { method: "POST", body: form }) as Preview;
      if (!body.rows.length) { setError(en ? "No buy or sale of shares, funds or BDRs in this file." : "Nenhuma compra ou venda de ações, FIIs ou BDRs nesse arquivo."); return; }
      setPicked(new Set(body.rows.flatMap((r, i) => PICKED.includes(r.status) ? [i] : [])));
      setImportId(crypto.randomUUID());
      setPreview(body);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); if (input.current) input.current.value = ""; }
  };

  const save = async () => {
    if (!preview) return;
    if (picked.size > MAX_BATCH) { setError(en ? `Pick at most ${MAX_BATCH} trades per import.` : `Escolha no máximo ${MAX_BATCH} operações por importação.`); return; }
    setBusy(true); setError("");
    const trades = preview.rows.filter((_, i) => picked.has(i)).map(({ symbol, side, quantity, price, trade_date, note }) => ({ symbol, side, quantity, price, trade_date, note }));
    try {
      const body = await request("/import", { method: "POST", body: JSON.stringify({ trades, import_id: importId }) });
      setPreview(null); onImported();
      setDone(body.alreadySaved ? (en ? "These trades were already saved." : "Essas operações já estavam salvas.") : en ? `${body.imported} trades imported.` : `${body.imported} operações importadas.`);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };

  const toggle = (i: number) => setPicked(current => { const next = new Set(current); if (next.has(i)) next.delete(i); else next.add(i); return next; });
  const date = (value: string) => new Intl.DateTimeFormat(en ? "en-US" : "pt-BR", { timeZone: "UTC", day: "2-digit", month: "short", year: "numeric" }).format(new Date(value + "T00:00:00Z"));
  const badge: Record<Status, [string, string] | null> = {
    ready: null,
    review: [en ? "No cost: split or bonus" : "Sem custo: desdobro ou bonificação", "bg-[#eef0fd] text-[#3b4bc8]"],
    duplicate: [en ? "Already in your portfolio" : "Já está na carteira", "bg-[#f0f0f3] text-[#5a5a68]"],
    oversold: [en ? "Sells more than you hold" : "Vende mais do que você tem", "bg-[#fbe9e9] text-[#b83535]"],
    future: [en ? "Future date" : "Data futura", "bg-[#fbe9e9] text-[#b83535]"],
  };
  const flagged = preview?.rows.filter(r => r.status === "oversold").length ?? 0;
  const file = <input ref={input} type="file" accept=".xlsx,.csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,text/csv" className="sr-only" tabIndex={-1} aria-hidden="true" onChange={e => { const f = e.target.files?.[0]; if (f) void upload(f); }} />;
  const button = (primary: boolean) => <button type="button" disabled={busy} onClick={() => input.current?.click()} className={`${pill} ${primary ? "bg-[#5266eb] text-white hover:bg-[#4255d6]" : "bg-[#f0f0f3] text-[#1e1e2a] hover:bg-[#e6e6eb]"}`}>{busy && !preview ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <FileUp size={16} aria-hidden="true" />}{en ? "Import statement" : primary ? "Enviar extrato" : "Importar extrato"}</button>;
  const status = <>{error && <p role="alert" className="mt-3 text-sm text-[#a12b2b]">{error}</p>}{done && <p role="status" className="mt-3 text-sm text-[#167a50]">{done}</p>}</>;

  return <>
    {file}
    {variant === "pill" ? <>{button(false)}{(error || done) && <span className="w-full">{status}</span>}</> :
      <section aria-labelledby="import-title" className="relative mt-4 rounded-xl border border-[#dfe3fb] bg-[#f5f6fe] p-4 sm:p-5">
        {onDismiss && <button type="button" onClick={onDismiss} aria-label={en ? "Hide" : "Esconder"} className="absolute right-2 top-2 rounded-full p-1.5 text-[#70707d] hover:bg-white"><X size={16} /></button>}
        <div className="flex gap-3 pr-6">
          <span aria-hidden="true" className="hidden h-10 w-10 shrink-0 items-center justify-center rounded-full bg-white text-[#5266eb] sm:flex"><FileUp size={18} /></span>
          <div className="min-w-0">
            <h2 id="import-title" className="text-[15px] font-medium">{en ? "Fill your portfolio from your B3 statement" : "Monte sua carteira com o extrato da B3"}</h2>
            <p className="mt-1 text-sm text-[#5a5a68]">{en ? "Upload the trading or movement statement in Excel and we import your buys and sales. You review everything before it is saved." : "Envie o extrato de Negociação ou de Movimentação em Excel e nós trazemos suas compras e vendas. Você revisa tudo antes de salvar."}</p>
          </div>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 sm:pl-[52px]">
          {button(true)}
          <button type="button" aria-expanded={help} onClick={() => setHelp(!help)} className="text-sm text-[#5266eb] hover:underline">{en ? "Where do I get it?" : "Onde baixo o extrato?"}</button>
        </div>
        {help && <ol className="mt-3 list-decimal space-y-1 pl-5 text-sm text-[#5a5a68] sm:ml-[52px]">
          <li>{en ? "Sign in to B3's Investor Area (investidor.b3.com.br)." : "Entre na Área do Investidor da B3 (investidor.b3.com.br)."}</li>
          <li>{en ? "Open Statements, then Trading (trade dates) or Movement (also splits and bonuses)." : "Abra Extratos e escolha Negociação (data do pregão) ou Movimentação (também traz desdobros e bonificações)."}</li>
          <li>{en ? "Pick the whole period you want and download it in Excel." : "Escolha todo o período que quer trazer e baixe em Excel."}</li>
          <li>{en ? "Using another broker or app? Fill in our " : "Usa outra corretora ou planilha? Preencha nosso "}<a href="/modelo-importacao-carteira.csv" download className="text-[#5266eb] underline">{en ? "CSV template" : "modelo em CSV"}</a>.</li>
        </ol>}
        <div className="sm:pl-[52px]">{!preview && status}</div>
      </section>}

    {preview && <dialog ref={dialog} aria-labelledby="review-title" onCancel={e => { e.preventDefault(); if (!busy) setPreview(null); }} className="m-auto max-h-[calc(100dvh-2rem)] w-[min(560px,calc(100vw-2rem))] flex-col rounded-2xl border border-[#e6e6eb] bg-white p-0 text-[#1e1e2a] shadow-2xl backdrop:bg-[#1e1e2a]/40 open:flex open:flex-col">
      <div className="flex items-start justify-between gap-3 border-b border-[#ededf0] p-5">
        <div><h2 id="review-title" className="text-xl">{en ? "Review before importing" : "Revise antes de importar"}</h2><p className="mt-1 text-sm text-[#70707d]">{preview.label} · {preview.rows.length} {en ? "trades found" : "operações encontradas"}</p></div>
        <button type="button" onClick={() => setPreview(null)} disabled={busy} aria-label={en ? "Close" : "Fechar"} className="rounded-full p-1.5 text-[#70707d] hover:bg-[#f0f0f3]"><X size={18} /></button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-3">
        {flagged > 0 && <p className="mb-3 flex gap-2 rounded-lg bg-[#fdf3f3] p-3 text-sm text-[#a12b2b]"><AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />{en ? "Some sales are of shares bought before this statement's period. Export a longer period, or add those purchases first." : "Algumas vendas são de ações compradas antes do período do extrato. Baixe um período maior ou registre essas compras antes."}</p>}
        <div className="mb-2 flex items-center justify-between text-sm"><span className="text-[#70707d]">{picked.size} {en ? "selected" : "selecionadas"}</span>
          <span className="flex gap-3"><button type="button" onClick={() => setPicked(new Set(preview.rows.map((_, i) => i)))} className="text-[#5266eb] hover:underline">{en ? "Select all" : "Marcar todas"}</button><button type="button" onClick={() => setPicked(new Set())} className="text-[#5266eb] hover:underline">{en ? "Clear" : "Desmarcar"}</button></span></div>
        <ul className="divide-y divide-[#ededf0]">{preview.rows.map((r, i) => { const tag = badge[r.status]; return <li key={i}><label className="flex cursor-pointer items-center gap-3 py-2.5">
          <input type="checkbox" checked={picked.has(i)} onChange={() => toggle(i)} className="h-4 w-4 shrink-0 accent-[#5266eb]" />
          <span className="min-w-0 flex-1"><span className="block text-sm">{r.side === "buy" ? (en ? "Buy" : "Compra") : (en ? "Sale" : "Venda")} · {r.symbol}</span>
            <span className="block text-xs text-[#70707d]">{date(r.trade_date)} · {r.quantity.toLocaleString(en ? "en-US" : "pt-BR")} × <Money value={r.price} currency={/^[A-Z]{4}\d{1,2}$/.test(r.symbol) ? "BRL" : "USD"} /></span>
            {tag && <span className={`mt-1 inline-block rounded-full px-2 py-0.5 text-xs ${tag[1]}`}>{tag[0]}</span>}</span>
        </label></li>; })}</ul>
        {preview.skipped.length > 0 && <details className="mt-3 text-sm text-[#70707d]"><summary className="cursor-pointer">{en ? "Rows not imported" : "Linhas que não entram"} ({preview.skipped.reduce((sum, s) => sum + s.count, 0)})</summary>
          <ul className="mt-2 space-y-1 pl-4">{preview.skipped.map(s => <li key={s.reason}>{s.reason}: {s.count}</li>)}</ul></details>}
        <p className="mt-3 text-xs text-[#70707d]">{en ? "B3 statements carry no brokerage fees. The movement statement dates each trade on its settlement day, two business days after it was made." : "Os extratos da B3 não trazem taxas de corretagem. O de Movimentação usa a data de liquidação, dois dias úteis depois do pregão."}</p>
      </div>
      <div className="border-t border-[#ededf0] p-5">
        {error && <p role="alert" className="mb-3 text-sm text-[#a12b2b]">{error}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={() => setPreview(null)} disabled={busy} className={`${pill} bg-[#f0f0f3] hover:bg-[#e6e6eb]`}>{en ? "Cancel" : "Cancelar"}</button>
          <button type="button" onClick={() => void save()} disabled={busy || picked.size === 0} className={`${pill} bg-[#5266eb] text-white hover:bg-[#4255d6]`}>{busy && <Loader2 size={16} className="animate-spin" aria-hidden="true" />}{en ? `Import ${picked.size}` : `Importar ${picked.size}`}</button>
        </div>
      </div>
    </dialog>}
  </>;
}
