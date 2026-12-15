"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth, useUser } from "@clerk/nextjs";
import { useLocale } from "next-intl";
import { ArrowLeft, Download, FileText, Loader2, Mic, Sparkles } from "lucide-react";
import { Avatar, Card, Money, Percent, Pill, message } from "./Portfolio";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "https://api-finanalyzer.onrender.com";

type Saved<T> = { analysisId: number; createdAt: string; highlights: T } | null;
type ResultsHighlights = { score: number | null; points: string[]; verdict: string | null };
type CallHighlights = { tone: string | null; points: string[] };
type Quarter = { year: number; quarter: number; released: boolean; releaseUrl: string | null; results: Saved<ResultsHighlights>; call: Saved<CallHighlights> };
type Asset = {
  symbol: string;
  quote: { price: number | null; changePercent: number | null; currency: string; asOf: string | number | null; source: string | null; points: { time: string; close: number }[] };
  multiples: { pe: number | null; pb: number | null; evEbitda: number | null; dividendYield: number | null; marketCap: number | null; source: string };
  quarters: Quarter[];
};
type Job = { key: string; kind: "results" | "call" | "transcript" };

// One-year closing prices as a single line; no axes, the price and change above carry the numbers.
function Sparkline({ points }: { points: { close: number }[] }) {
  if (points.length < 2) return null;
  const values = points.map(p => p.close), min = Math.min(...values), max = Math.max(...values), span = max - min || 1;
  const path = values.map((v, i) => `${(i / (values.length - 1) * 100).toFixed(2)},${(38 - (v - min) / span * 36).toFixed(2)}`).join(" ");
  const up = values[values.length - 1] >= values[0];
  return <svg viewBox="0 0 100 40" preserveAspectRatio="none" className="mt-4 h-24 w-full" aria-hidden="true"><polyline points={path} fill="none" stroke={up ? "#188a5a" : "#d03f3f"} strokeWidth="1.5" vectorEffect="non-scaling-stroke" /></svg>;
}

export default function AssetPage({ symbol, onBack, onOpenAnalysis, onUpgrade, onUsageChange }: { symbol: string; onBack: () => void; onOpenAnalysis?: (id: number) => void; onUpgrade?: () => void; onUsageChange?: () => void }) {
  const locale = useLocale(), en = locale === "en";
  const { getToken } = useAuth();
  const { user } = useUser();
  const [asset, setAsset] = useState<Asset | null>(null), [error, setError] = useState("");
  const [open, setOpen] = useState<string | null>(null), [job, setJob] = useState<Job | null>(null), [jobError, setJobError] = useState("");
  const label = (q: { year: number; quarter: number }) => en ? `Q${q.quarter} ${String(q.year).slice(2)}` : `${q.quarter}T${String(q.year).slice(2)}`;
  const keyOf = (q: Quarter) => `${q.year}-${q.quarter}`;

  const authorized = useCallback(async (path: string, init: RequestInit = {}) => {
    const token = await getToken();
    if (!token) throw new Error(en ? "Please sign in again." : "Entre novamente para continuar.");
    return fetch(`${API}${path}`, { cache: "no-store", ...init, headers: { ...init.headers, Authorization: `Bearer ${token}` } });
  }, [getToken, en]);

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
    else { form.append("ticker", symbol); if (/^[A-Z]{4}\d{1,2}$/.test(symbol)) form.append("market", "B3"); }
    try {
      const response = await authorized(kind === "call" ? "/api/analyze-call-auto" : "/api/analyze-auto", { method: "POST", body: form });
      if (response.status === 403) { onUpgrade?.(); return; }
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(message(body.detail, en, en ? "The analysis could not be completed. Please try again." : "Não foi possível concluir a análise. Tente novamente."));
      onUsageChange?.();
      load();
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
      const response = await authorized(`/api/assets/${encodeURIComponent(symbol)}/transcript?year=${q.year}&quarter=${q.quarter}`);
      if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(message(body.detail, en, en ? "The transcript could not be downloaded." : "Não foi possível baixar a transcrição.")); }
      const url = URL.createObjectURL(await response.blob()), link = document.createElement("a");
      link.href = url; link.download = `${symbol}-${label(q).replace(" ", "")}-${en ? "transcript" : "transcricao"}.txt`; link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { setJobError((e as Error).message); } finally { setJob(null); }
  };

  const pill = "inline-flex h-9 items-center gap-2 rounded-full px-4 text-sm transition disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#5266eb]";
  const ratio = (value: number | null) => value == null || !Number.isFinite(value) ? "—" : new Intl.NumberFormat(en ? "en-US" : "pt-BR", { maximumFractionDigits: 1, minimumFractionDigits: 1 }).format(value) + "x";
  const q = asset?.quarters.find(item => keyOf(item) === open);
  const saved = (asset?.quarters ?? []).filter(item => item.results || item.call);
  const running = (kind: Job["kind"]) => job?.key === open && job.kind === kind;

  return <div className="-mx-4 -mb-4 min-h-full bg-white p-4 text-[#1e1e2a] md:-m-8 md:p-8">
    <div className="mx-auto max-w-[934px] pb-20">
      <button type="button" onClick={onBack} className="inline-flex items-center gap-1.5 text-sm text-[#5266eb] hover:underline"><ArrowLeft size={16} aria-hidden="true" />{en ? "Portfolio" : "Carteira"}</button>
      <h1 className="mt-3 flex items-center gap-3 text-[28px] font-normal tracking-tight sm:text-[32px]"><Avatar symbol={symbol} />{symbol}</h1>

      {error && <p role="alert" className="mt-6 rounded-xl border border-[#f3c9c9] bg-[#fdf3f3] p-4 text-sm text-[#a12b2b]">{error} <button type="button" onClick={load} className="ml-2 font-medium underline">{en ? "Try again" : "Tentar de novo"}</button></p>}
      {!asset && !error && <p className="mt-10 flex items-center gap-2 text-sm text-[#70707d]"><Loader2 size={16} className="animate-spin" aria-hidden="true" />{en ? "Loading…" : "Carregando…"}</p>}

      {asset && <div className="mt-6 grid gap-6">
        <Card title={en ? "Quote" : "Cotação"}>
          <p className="flex flex-wrap items-baseline gap-x-3 text-[34px] leading-tight"><Money value={asset.quote.price} currency={asset.quote.currency} /><Pill value={asset.quote.changePercent} /></p>
          <p className="mt-2 text-xs text-[#70707d]">{asset.quote.price == null ? (en ? "No quote available right now." : "Sem cotação disponível agora.") : `${en ? "Today · 1-year chart" : "Hoje · gráfico de 1 ano"}${asset.quote.source ? ` · ${asset.quote.source}` : ""}`}</p>
          <Sparkline points={asset.quote.points} />
        </Card>

        <Card title={en ? "Multiples" : "Múltiplos"}>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-4 sm:grid-cols-5">
            {([["P/L", ratio(asset.multiples.pe)], ["P/VP", ratio(asset.multiples.pb)], ["EV/EBITDA", ratio(asset.multiples.evEbitda)]] as const).map(([name, value]) => <div key={name}><dt className="text-xs text-[#70707d]">{en ? name.replace("P/L", "P/E").replace("P/VP", "P/B") : name}</dt><dd className="text-lg tabular-nums">{value}</dd></div>)}
            <div><dt className="text-xs text-[#70707d]">{en ? "Dividend yield 12m" : "Dividend yield 12m"}</dt><dd className="text-lg"><Percent value={asset.multiples.dividendYield} /></dd></div>
            <div><dt className="text-xs text-[#70707d]">{en ? "Market value" : "Valor de mercado"}</dt><dd className="text-lg"><Money value={asset.multiples.marketCap} currency={asset.quote.currency} compact /></dd></div>
          </dl>
          <p className="mt-3 text-xs text-[#70707d]">{en ? `Ratios from ${asset.multiples.source}; a dash means the source has no value now.` : `Múltiplos da ${asset.multiples.source}; traço quando a fonte não tem o valor agora.`}</p>
        </Card>

        <Card title={en ? "Latest results" : "Últimos resultados"}>
          <div role="tablist" aria-label={en ? "Quarters" : "Trimestres"} className="-mx-1 flex gap-2 overflow-x-auto px-1 pb-1 [scrollbar-width:none]">
            {asset.quarters.map(item => <button key={keyOf(item)} type="button" role="tab" aria-selected={open === keyOf(item)} onClick={() => { setOpen(keyOf(item)); setJobError(""); }}
              className={`min-w-[92px] shrink-0 rounded-xl border px-3 py-2.5 text-left transition ${open === keyOf(item) ? "border-[#5266eb] bg-[#f3f4fe]" : "border-[#e6e6eb] hover:bg-[#f7f7f9]"}`}>
              <span className="block text-base">{label(item)}</span>
              <span className="block text-xs text-[#70707d]">{item.results || item.call ? (en ? "Analyzed" : "Analisado") : item.released ? (en ? "Released" : "Divulgado") : (en ? "Check release" : "A confirmar")}</span>
            </button>)}
          </div>
          {q && <div role="tabpanel" className="mt-4 border-t border-[#ededf0] pt-4">
            <div className="flex flex-wrap gap-2">
              <button type="button" disabled={!!job} onClick={() => void analyze(q, "results")} className={`${pill} bg-[#5266eb] text-white hover:bg-[#4255d6]`}>{running("results") ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <FileText size={16} aria-hidden="true" />}{q.results ? (en ? "Analyze results again" : "Reanalisar resultado") : (en ? "Analyze results" : "Analisar resultado")}</button>
              <button type="button" disabled={!!job} onClick={() => void analyze(q, "call")} className={`${pill} bg-[#f0f0f3] text-[#1e1e2a] hover:bg-[#e6e6eb]`}>{running("call") ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Mic size={16} aria-hidden="true" />}{q.call ? (en ? "Analyze call again" : "Reanalisar call") : (en ? "Analyze call" : "Analisar call")}</button>
              <button type="button" disabled={!!job} onClick={() => void download(q)} className={`${pill} border border-[#e6e6eb] text-[#1e1e2a] hover:bg-[#f7f7f9]`}>{running("transcript") ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Download size={16} aria-hidden="true" />}{en ? "Download transcript" : "Baixar transcrição"}</button>
            </div>
            {job && job.key === open && job.kind !== "transcript" && <p className="mt-3 text-xs text-[#70707d]">{en ? "This takes a few minutes and uses one analysis from your plan. Keep this page open." : "Leva alguns minutos e usa uma análise do seu plano. Mantenha a página aberta."}</p>}
            {jobError && <p role="alert" className="mt-3 text-sm text-[#a12b2b]">{jobError}</p>}
            {q.releaseUrl?.startsWith("https://") && <a href={q.releaseUrl} target="_blank" rel="noopener noreferrer" className="mt-3 inline-block text-sm text-[#5266eb] hover:underline">{en ? "Official release" : "Release oficial"}</a>}
          </div>}
        </Card>

        <Card title={en ? "Saved highlights" : "Destaques salvos"}>
          {saved.length === 0 ? <p className="text-sm text-[#70707d]">{en ? "Run a results or call analysis above and its highlights stay saved here." : "Rode a análise do resultado ou da call acima e os destaques ficam salvos aqui."}</p>
            : <div className="grid gap-5">{saved.map(item => <article key={keyOf(item)}>
              <h4 className="text-sm font-medium">{label(item)}</h4>
              {item.results && <section className="mt-2 rounded-xl border border-[#ededf0] p-4">
                <p className="flex items-center justify-between gap-2 text-sm"><span className="inline-flex items-center gap-2"><FileText size={15} aria-hidden="true" className="text-[#70707d]" />{en ? "Results" : "Resultado"}{item.results.highlights.score != null && <span className="rounded-full bg-[#e8ebfc] px-2 py-0.5 text-xs text-[#3b4bc8]">{en ? "Score" : "Nota"} {item.results.highlights.score}/5</span>}</span>
                  {onOpenAnalysis && <button type="button" onClick={() => onOpenAnalysis(item.results!.analysisId)} className="text-[#5266eb] hover:underline">{en ? "Open" : "Abrir"}</button>}</p>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6">{item.results.highlights.points.map(p => <li key={p}>{p}</li>)}</ul>
                {item.results.highlights.verdict && <p className="mt-2 flex gap-2 text-sm text-[#4a4a57]"><Sparkles size={15} aria-hidden="true" className="mt-1 shrink-0 text-[#5266eb]" />{item.results.highlights.verdict}</p>}
              </section>}
              {item.call && <section className="mt-2 rounded-xl border border-[#ededf0] p-4">
                <p className="flex items-center justify-between gap-2 text-sm"><span className="inline-flex items-center gap-2"><Mic size={15} aria-hidden="true" className="text-[#70707d]" />{en ? "Earnings call" : "Call"}{item.call.highlights.tone && <span className="rounded-full bg-[#f0f0f3] px-2 py-0.5 text-xs text-[#4a4a57]">{en ? "Tone" : "Tom"}: {item.call.highlights.tone}</span>}</span>
                  {onOpenAnalysis && <button type="button" onClick={() => onOpenAnalysis(item.call!.analysisId)} className="text-[#5266eb] hover:underline">{en ? "Open" : "Abrir"}</button>}</p>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6">{item.call.highlights.points.map(p => <li key={p}>{p}</li>)}</ul>
              </section>}
            </article>)}</div>}
        </Card>
      </div>}
    </div>
  </div>;
}
