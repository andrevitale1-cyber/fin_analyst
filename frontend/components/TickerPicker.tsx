"use client";

import { useEffect, useState } from "react";
import { Loader2, X } from "lucide-react";
import CompanyLogo from "./CompanyLogo";

type Company = { name: string; ticker: string; market: string };
type Authorized = (path: string, init?: RequestInit) => Promise<Response>;

// Companies the New analysis search offers before the catalogue answers.
export const QUICK: Company[] = [
  { name: "Petrobras", ticker: "PETR4", market: "B3" }, { name: "Petrobras", ticker: "PETR3", market: "B3" },
  { name: "Vale", ticker: "VALE3", market: "B3" }, { name: "Itaú Unibanco", ticker: "ITUB4", market: "B3" },
  { name: "Bradesco", ticker: "BBDC4", market: "B3" }, { name: "Banco do Brasil", ticker: "BBAS3", market: "B3" },
  { name: "WEG", ticker: "WEGE3", market: "B3" }, { name: "Ambev", ticker: "ABEV3", market: "B3" },
  { name: "Apple", ticker: "AAPL", market: "Nasdaq" }, { name: "Microsoft", ticker: "MSFT", market: "Nasdaq" },
  { name: "NVIDIA", ticker: "NVDA", market: "Nasdaq" }, { name: "Amazon", ticker: "AMZN", market: "Nasdaq" },
];
export const norm = (value: string) => value.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
// B3 tickers carry their class number (PETR4, HGLG11), so a typed one can be taken even when the catalogue misses it, like a fund.
export const FULL_B3 = /^([A-Z]{4}|B3SA)\d{1,2}$/;

/** The ticker of a trade, picked from the same company search as New analysis, with the company's logo. */
export default function TickerPicker({ value, onChange, authorized, en, id, anyTicker = false }: { value: string; onChange: (ticker: string) => void; authorized: Authorized; en: boolean; id: string; anyTicker?: boolean }) {
  // Results and the request in flight keep the term they belong to, so an older search never shows for a newer one.
  const [text, setText] = useState(""), [got, setGot] = useState<{ term: string; rows: Company[] } | null>(null);
  const [open, setOpen] = useState(false), [index, setIndex] = useState(-1);
  const term = text.trim(), typed = term.toUpperCase();
  // Until the search for this very term answers, the list is still searching, never "nothing found".
  const found = got?.term === term ? got.rows : [], loading = !value && term.length >= 2 && got?.term !== term;

  useEffect(() => {
    if (value || term.length < 2) return;
    let live = true;
    const timer = setTimeout(() => {
      authorized(`/api/company-suggestions?q=${encodeURIComponent(term)}`).then(r => r.ok ? r.json() : [])
        .then(rows => { if (live) setGot({ term, rows: Array.isArray(rows) ? rows : [] }); })
        .catch(() => { if (live) setGot({ term, rows: [] }); });
    }, 250);
    return () => { live = false; clearTimeout(timer); };
  }, [term, value, authorized]);

  const quick = term ? QUICK.filter(c => norm(`${c.name} ${c.ticker}`).includes(norm(term))) : [];
  const options = [...quick, ...found.filter(c => !quick.some(q => q.ticker === c.ticker))].slice(0, 8);
  // Where any ticker will do (comparisons take ETFs and US tickers the catalogue may not list), a typed one can be used as is.
  const typedOption = !options.some(c => c.ticker.toUpperCase() === typed) ? (FULL_B3.test(typed) ? [{ name: en ? "Use this B3 ticker" : "Usar este ticker da B3", ticker: typed, market: "B3" }]
    : anyTicker && /^[A-Z0-9][A-Z0-9.&-]{0,14}$/.test(typed) ? [{ name: en ? "Use this ticker" : "Usar este ticker", ticker: typed, market: "" }] : []) : [];
  const all = [...options, ...typedOption];
  const choose = (c: Company) => { onChange(c.ticker.toUpperCase()); setText(""); setOpen(false); setIndex(-1); };

  if (value) return <div className="mt-1 flex h-10 items-center gap-2 rounded-lg border border-[#dcdce3] px-2.5">
    <CompanyLogo small symbol={value} company={value} /><span className="flex-1 text-base font-medium text-[#1e1e2a]">{value}</span>
    <button type="button" onClick={() => onChange("")} aria-label={en ? "Change ticker" : "Trocar ticker"} className="rounded-full p-1 text-[#70707d] hover:bg-[#f0f0f3]"><X size={15} /></button>
  </div>;

  return <div className="relative mt-1">
    <input id={id} required role="combobox" aria-expanded={open && all.length > 0} aria-controls={`${id}-list`} aria-autocomplete="list"
      aria-activedescendant={open && index >= 0 ? `${id}-opt-${index}` : undefined} autoComplete="off" spellCheck={false}
      placeholder={en ? "Company or ticker" : "Empresa ou ticker"} value={text}
      onChange={e => { setText(e.target.value); setOpen(true); setIndex(-1); }} onFocus={() => setOpen(true)} onBlur={() => setOpen(false)}
      onKeyDown={e => {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (all.length) setIndex(i => (i + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length); }
        else if (e.key === "Enter") { e.preventDefault(); if (open && all.length) choose(all[index >= 0 ? index : 0]); else setOpen(true); }  // Enter picks from the open list, never saves the form
        else if (e.key === "Escape") setOpen(false);
      }}
      onInvalid={e => e.currentTarget.setCustomValidity(en ? "Pick the company from the list." : "Escolha a empresa na lista.")} onInput={e => e.currentTarget.setCustomValidity("")}
      className="block h-10 w-full rounded-lg border border-[#dcdce3] px-3 text-base text-[#1e1e2a] focus:border-[#5266eb] focus:outline-none focus:ring-2 focus:ring-[#5266eb]/20" />
    {open && term.length > 0 && <div className="absolute left-0 right-0 top-full z-30 mt-1 w-[min(320px,calc(100vw-4rem))] overflow-hidden rounded-xl border border-[#e6e6eb] bg-white shadow-xl">
      {loading && all.length === 0 && <p role="status" className="flex items-center gap-2 px-3 py-2.5 text-sm text-[#70707d]"><Loader2 size={14} className="animate-spin" aria-hidden="true" />{en ? "Searching…" : "Buscando…"}</p>}
      {!loading && all.length === 0 && term.length >= 2 && <p role="status" className="px-3 py-2.5 text-sm text-[#70707d]">{en ? "No company found. B3 tickers need their number, like PETR4." : "Nenhuma empresa encontrada. Tickers da B3 levam o número, como PETR4."}</p>}
      <ul id={`${id}-list`} role="listbox" className="max-h-60 overflow-y-auto">{all.map((c, i) => <li key={`${c.market}-${c.ticker}`} id={`${id}-opt-${i}`} role="option" aria-selected={index === i}
        onMouseDown={e => e.preventDefault()} onMouseEnter={() => setIndex(i)} onClick={() => choose(c)}
        className={`flex cursor-pointer items-center gap-2.5 px-3 py-2.5 text-sm ${index === i ? "bg-[#f3f4fe]" : "hover:bg-[#f7f7f9]"}`}>
        <CompanyLogo small symbol={c.ticker} company={c.name} /><span className="font-semibold text-[#1e1e2a]">{c.ticker}</span>
        <span className="min-w-0 flex-1 truncate text-[#70707d]">{c.name}</span><span className="shrink-0 text-xs text-[#9a9aa6]">{c.market}</span>
      </li>)}</ul>
    </div>}
  </div>;
}
