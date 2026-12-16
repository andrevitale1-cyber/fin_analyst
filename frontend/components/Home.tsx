"use client";

import { useEffect, useRef, useState } from "react";
import { useAuth } from "@clerk/nextjs";
import { useLocale } from "next-intl";
import { ArrowRight, Loader2, Search } from "lucide-react";
import AssetPage from "./AssetPage";
import { Avatar } from "./Portfolio";
import styles from "./Home.module.css";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "https://api-finanalyzer.onrender.com";
type Company = { name: string; ticker: string; market: string };
const POPULAR: Company[] = [["Microsoft", "MSFT"], ["NVIDIA", "NVDA"], ["Apple", "AAPL"], ["Alphabet", "GOOGL"], ["Amazon", "AMZN"], ["Meta", "META"], ["Petrobras", "PETR4"], ["WEG", "WEGE3"], ["Vivara", "VIVA3"]]
  .map(([name, ticker]) => ({ name, ticker, market: /\d$/.test(ticker) ? "B3" : "Nasdaq" }));
// The asset page reads B3 and US tickers; other exchanges' codes stay out of the list.
const OPENS = /^[A-Z]{4}\d{1,2}$|^[A-Z]{1,5}([.-][A-Z]{1,2})?$/;

export default function Home({ onOpenAnalysis, onUpgrade, onUsageChange }: { onOpenAnalysis?: (id: number) => void; onUpgrade?: () => void; onUsageChange?: () => void }) {
  const en = useLocale() === "en";
  const { getToken } = useAuth();
  const [q, setQ] = useState(""), [open, setOpen] = useState(false), [index, setIndex] = useState(-1), [symbol, setSymbol] = useState<string | null>(null);
  const [found, setFound] = useState<{ term: string; list: Company[] }>({ term: "", list: [] }), [searching, setSearching] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const key = (e: KeyboardEvent) => { const tag = document.activeElement?.tagName; if (e.key === "/" && tag !== "INPUT" && tag !== "TEXTAREA" && tag !== "SELECT") { e.preventDefault(); input.current?.focus(); } };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, []);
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

  // Suggestions count only for the text they were found for, so Enter never opens a company from an earlier query.
  const shown = q.trim().length >= 2 && found.term === q.trim() ? found.list : [];
  // The dashboard scrolls its main area, not the window.
  const choose = (ticker: string) => { setSymbol(ticker.toUpperCase()); setQ(""); setFound({ term: "", list: [] }); setOpen(false); setIndex(-1); (input.current?.closest("main") ?? document.scrollingElement)?.scrollTo(0, 0); };
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const pick = shown[index >= 0 ? index : 0], typed = q.trim().toUpperCase();
    if (pick) choose(pick.ticker);
    else if (OPENS.test(typed)) choose(typed);
  };
  if (symbol) return <AssetPage symbol={symbol} onBack={() => setSymbol(null)} backLabel={en ? "Home" : "Início"} onOpenAnalysis={onOpenAnalysis} onUpgrade={onUpgrade} onUsageChange={onUsageChange} />;

  return <section className={styles.home}>
    <h1 className={styles.title}>{en ? "Which company do you want to understand better?" : "Qual empresa você quer entender melhor?"}</h1>
    <form role="search" onSubmit={submit} className={styles.search}>
      <label className={styles.label}><span className="sr-only">{en ? "Search a company or ticker" : "Buscar empresa ou ticker"}</span><Search size={20} aria-hidden="true" />
        <input ref={input} value={q} role="combobox" aria-expanded={open && shown.length > 0} aria-controls="home-companies" aria-autocomplete="list" aria-activedescendant={open && index >= 0 ? `home-company-${index}` : undefined}
          autoComplete="off" spellCheck={false} placeholder={en ? "Search a company or ticker" : "Busque uma empresa ou ticker"}
          onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onChange={e => { setQ(e.target.value); setOpen(true); setIndex(-1); }}
          onKeyDown={e => { if (e.key === "ArrowDown") { e.preventDefault(); setIndex(i => Math.min(shown.length - 1, i + 1)); } else if (e.key === "ArrowUp") { e.preventDefault(); setIndex(i => Math.max(-1, i - 1)); } else if (e.key === "Escape") setOpen(false); }} />
      </label>
      {q.trim() ? <button type="submit" aria-label={en ? "Search" : "Buscar"} className={styles.go}>{searching ? <Loader2 size={18} className="animate-spin" aria-hidden="true" /> : <ArrowRight size={18} aria-hidden="true" />}</button> : <kbd aria-hidden="true" className={styles.kbd}>/</kbd>}
      {open && shown.length > 0 && <ul id="home-companies" role="listbox" className={styles.list}>{shown.map((c, i) => <li key={c.ticker} id={`home-company-${i}`} role="option" aria-selected={index === i} onMouseDown={e => e.preventDefault()} onClick={() => choose(c.ticker)} className={`${styles.option} ${index === i ? styles.active : ""}`}>
        <Avatar symbol={c.ticker.toUpperCase()} /><span className={styles.name}>{c.name}</span><span className={styles.ticker}>{c.ticker}</span>
      </li>)}</ul>}
    </form>
    <div className={styles.popular}>
      <p className={styles.popularTitle}>{en ? "Popular with investors" : "Populares entre investidores"}</p>
      <div className={styles.chips}>{POPULAR.map(c => <button key={c.ticker} type="button" className={styles.chip} onClick={() => choose(c.ticker)} aria-label={`${c.name} (${c.ticker})`}><Avatar symbol={c.ticker} />{c.name}</button>)}</div>
    </div>
  </section>;
}
