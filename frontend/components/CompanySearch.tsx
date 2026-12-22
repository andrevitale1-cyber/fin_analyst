"use client";

import { type FormEvent, type Ref, useEffect, useRef, useState } from "react";
import { useAuth } from "@clerk/nextjs";
import { useLocale } from "next-intl";
import { ArrowRight, Loader2, Search, X } from "lucide-react";
import CompanyLogo from "./CompanyLogo";
import { FULL_B3, QUICK, norm } from "./TickerPicker";
import styles from "./CompanySearch.module.css";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "https://api-finanalyzer.onrender.com";
type Company = { name: string; ticker: string; market: string };
// The asset page reads B3 and US tickers; other exchanges' codes stay out of the list.
const OPENS = /^([A-Z]{4}|B3SA)\d{1,2}$|^[A-Z]{1,5}([.-][A-Z]{1,2})?$/;

/** Runs when "/" is pressed outside a field. */
export function useSlash(action: () => void) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => { const tag = document.activeElement?.tagName; if (e.key === "/" && tag !== "INPUT" && tag !== "TEXTAREA" && tag !== "SELECT") { e.preventDefault(); action(); } };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  });
}

/** The company search of Home and of the asset page. With onClose it is the panel that opens over the asset page. */
export default function CompanySearch({ id, onChoose, onClose, ref }: { id: string; onChoose: (ticker: string) => void; onClose?: () => void; ref?: Ref<HTMLInputElement> }) {
  const en = useLocale() === "en";
  const { getToken } = useAuth();
  const [q, setQ] = useState(""), [open, setOpen] = useState(false), [index, setIndex] = useState(-1);
  const [found, setFound] = useState<{ term: string; list: Company[] }>({ term: "", list: [] }), [searching, setSearching] = useState(false);
  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setSearching(true);
      try {
        const token = await getToken();
        const response = await fetch(`${API}/api/company-suggestions?q=${encodeURIComponent(term)}`, { signal: controller.signal, headers: token ? { Authorization: `Bearer ${token}` } : {} });
        const body = response.ok ? await response.json() : [];
        setFound({ term, list: (Array.isArray(body) ? body : []).filter((c: Company) => c && OPENS.test(String(c.ticker).toUpperCase())).slice(0, 6) });
      } catch (e) { if ((e as Error).name !== "AbortError") setFound({ term, list: [] }); }
      finally { if (!controller.signal.aborted) setSearching(false); }
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [q, getToken]);

  // The same list as New analysis: its quick companies first, then the catalogue, then a typed full B3 ticker.
  // Catalogue rows count only for the text they were found for, so Enter never opens a company from an earlier query.
  const term = q.trim(), typed = term.toUpperCase();
  const quick = term ? QUICK.filter(c => norm(`${c.name} ${c.ticker}`).includes(norm(term))) : [];
  const catalogue = term.length >= 2 && found.term === term ? found.list : [];
  const listed = [...quick, ...catalogue.filter(c => !quick.some(k => k.ticker === c.ticker))].slice(0, 8);
  const shown = [...listed, ...(FULL_B3.test(typed) && !listed.some(c => c.ticker.toUpperCase() === typed) ? [{ name: en ? "Open this B3 ticker" : "Abrir este ticker da B3", ticker: typed, market: "B3" }] : [])];
  const waiting = term.length >= 2 && found.term !== term;
  // In the panel the list stays when a phone's keyboard is put away, which takes the focus off the field.
  const listing = term.length > 0 && (open || !!onClose);
  const choose = (ticker: string) => { setQ(""); setFound({ term: "", list: [] }); setOpen(false); setIndex(-1); onChoose(ticker.toUpperCase()); };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const pick = shown[index >= 0 ? index : 0];
    if (pick) choose(pick.ticker);
    else if (OPENS.test(typed)) choose(typed);
  };

  return <form role="search" onSubmit={submit} className={`${styles.search} ${onClose ? styles.panel : ""}`}>
    <label className={styles.label}><span className="sr-only">{en ? "Search a company or ticker" : "Buscar empresa ou ticker"}</span><Search size={20} aria-hidden="true" />
      <input ref={ref} value={q} role="combobox" aria-expanded={listing && shown.length > 0} aria-controls={`${id}-list`} aria-autocomplete="list" aria-activedescendant={listing && index >= 0 ? `${id}-${index}` : undefined}
        autoComplete="off" spellCheck={false} placeholder={en ? "Search a company or ticker" : "Busque uma empresa ou ticker"}
        onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onChange={e => { setQ(e.target.value); setOpen(true); setIndex(-1); }}
        onKeyDown={e => { if (e.key === "ArrowDown") { e.preventDefault(); setIndex(i => Math.min(shown.length - 1, i + 1)); } else if (e.key === "ArrowUp") { e.preventDefault(); setIndex(i => Math.max(-1, i - 1)); } else if (e.key === "Escape") setOpen(false); }} />
    </label>
    {term ? <button type="submit" aria-label={en ? "Search" : "Buscar"} className={styles.go}>{searching ? <Loader2 size={18} className="animate-spin" aria-hidden="true" /> : <ArrowRight size={18} aria-hidden="true" />}</button> : !onClose && <kbd aria-hidden="true" className={styles.kbd}>/</kbd>}
    {onClose && <button type="button" onClick={onClose} aria-label={en ? "Close search" : "Fechar busca"} className={styles.close}><X size={20} aria-hidden="true" /></button>}
    {listing && (shown.length > 0 || term.length >= 2) && <div className={styles.list}>
      {shown.length === 0 && <p role="status" className={styles.empty}>{waiting ? <><Loader2 size={14} className="animate-spin" aria-hidden="true" />{en ? "Searching…" : "Buscando…"}</> : (en ? "No company found. B3 tickers need their number, like PETR4." : "Nenhuma empresa encontrada. Tickers da B3 levam o número, como PETR4.")}</p>}
      <ul id={`${id}-list`} role="listbox">{shown.map((c, i) => <li key={`${c.market}-${c.ticker}`} id={`${id}-${i}`} role="option" aria-selected={index === i} onMouseDown={e => e.preventDefault()} onMouseEnter={() => setIndex(i)} onClick={() => choose(c.ticker)} className={`${styles.option} ${index === i ? styles.active : ""}`}>
        <CompanyLogo small symbol={c.ticker} company={c.name} /><span className={styles.ticker}>{c.ticker}</span><span className={styles.name}>{c.name}</span><span className={styles.market}>{c.market}</span>
      </li>)}</ul>
    </div>}
  </form>;
}

/** The magnifier in the asset page's bar: opens the same search over the page, without leaving it. */
export function AssetSearch({ symbol, onOpen }: { symbol: string; onOpen: (ticker: string) => void }) {
  const en = useLocale() === "en";
  const dialog = useRef<HTMLDialogElement>(null), input = useRef<HTMLInputElement>(null);
  const [round, setRound] = useState(0);  // each opening starts with an empty field
  // The focus happens inside the tap itself: iOS only brings the keyboard up then.
  const show = () => { if (!dialog.current?.open) dialog.current?.showModal(); input.current?.focus(); };
  const close = () => dialog.current?.close();
  useSlash(show);
  const name = en ? "Search another company" : "Buscar outra empresa";
  return <>
    <button type="button" onClick={show} aria-haspopup="dialog" aria-label={name} title={name} className={styles.trigger}><Search size={18} aria-hidden="true" /><span>{en ? "Search company" : "Buscar empresa"}</span><kbd aria-hidden="true">/</kbd></button>
    <dialog ref={dialog} aria-label={name} onClose={() => setRound(n => n + 1)} onClick={e => { if (e.target === e.currentTarget) close(); }} className={styles.dialog}>
      <CompanySearch key={round} id="asset-company" ref={input} onClose={close} onChoose={ticker => { close(); if (ticker !== symbol) onOpen(ticker); }} />
    </dialog>
  </>;
}
