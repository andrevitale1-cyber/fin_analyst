"use client";

import { useEffect, useRef, useState } from "react";
import { useAuth } from "@clerk/nextjs";
import { useLocale } from "next-intl";
import { ArrowRight, Heart, Loader2, Search } from "lucide-react";
import AssetPage from "./AssetPage";
import { Avatar } from "./Portfolio";
import CompanyLogo from "./CompanyLogo";
import { FULL_B3, QUICK, norm } from "./TickerPicker";
import styles from "./Home.module.css";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "https://api-finanalyzer.onrender.com";
type Company = { name: string; ticker: string; market: string };
type Period = { year?: number; quarter?: number; date: string; estimated?: boolean };
type Card = { analysis: { year: number; quarter: number; score: number | null } | null; last: Period | null; next: Period | null };
const POPULAR: Company[] = [["Microsoft", "MSFT"], ["NVIDIA", "NVDA"], ["Apple", "AAPL"], ["Alphabet", "GOOGL"], ["Amazon", "AMZN"], ["Meta", "META"], ["Petrobras", "PETR4"], ["WEG", "WEGE3"], ["Vivara", "VIVA3"]]
  .map(([name, ticker]) => ({ name, ticker, market: /\d$/.test(ticker) ? "B3" : "Nasdaq" }));
// The asset page reads B3 and US tickers; other exchanges' codes stay out of the list.
const OPENS = /^([A-Z]{4}|B3SA)\d{1,2}$|^[A-Z]{1,5}([.-][A-Z]{1,2})?$/;

export default function Home({ onOpenAnalysis, onNewAnalysis, onUpgrade, onUsageChange }: { onOpenAnalysis?: (id: number) => void; onNewAnalysis?: (company: { name: string; ticker: string; market: string }) => void; onUpgrade?: () => void; onUsageChange?: () => void }) {
  const en = useLocale() === "en";
  const { getToken } = useAuth();
  const [q, setQ] = useState(""), [open, setOpen] = useState(false), [index, setIndex] = useState(-1), [symbol, setSymbol] = useState<string | null>(null);
  const [found, setFound] = useState<{ term: string; list: Company[] }>({ term: "", list: [] }), [searching, setSearching] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const [favorites, setFavorites] = useState<Company[]>([]), [favoritesRead, setFavoritesRead] = useState(false);
  const [cards, setCards] = useState<Record<string, Card> | null>(null), [cardsFailed, setCardsFailed] = useState(false);

  useEffect(() => {
    const key = (e: KeyboardEvent) => { const tag = document.activeElement?.tagName; if (e.key === "/" && tag !== "INPUT" && tag !== "TEXTAREA" && tag !== "SELECT") { e.preventDefault(); input.current?.focus(); } };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, []);
  // The user's favorite companies come first; popular ones fill the rest of the row. Read again on each return to Home.
  useEffect(() => {
    if (symbol) return;
    let live = true;
    (async () => {
      try {
        const token = await getToken();
        if (!token) return;
        const response = await fetch(`${API}/api/assets/favorites`, { cache: "no-store", headers: { Authorization: `Bearer ${token}` } });
        const body = response.ok ? await response.json() : null;
        if (live && body && Array.isArray(body.favorites)) { setFavorites(body.favorites.filter((f: { symbol?: unknown }) => typeof f.symbol === "string").map((f: { symbol: string; name?: string }) => ({ name: f.name || f.symbol, ticker: f.symbol, market: /\d$/.test(f.symbol) ? "B3" : "Nasdaq" }))); setFavoritesRead(true); }
        if (!live || !body?.favorites?.length) return;
        // The cards' score and results dates come slower than the list, so the cards show first and fill in.
        const overview = await fetch(`${API}/api/favorites/overview`, { cache: "no-store", headers: { Authorization: `Bearer ${token}` } });
        const details = overview.ok ? await overview.json() : null;
        if (!live) return;
        if (details && Array.isArray(details.favorites)) { setCards(Object.fromEntries(details.favorites.map((f: Card & { symbol: string }) => [f.symbol, f]))); setCardsFailed(false); }
        else setCardsFailed(true);
      } catch { if (live) setCardsFailed(true); /* the popular list stays */ }
    })();
    return () => { live = false; };
  }, [getToken, symbol]);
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
  // The dashboard scrolls its main area, not the window.
  const choose = (ticker: string) => { setSymbol(ticker.toUpperCase()); setQ(""); setFound({ term: "", list: [] }); setOpen(false); setIndex(-1); (input.current?.closest("main") ?? document.scrollingElement)?.scrollTo(0, 0); };
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const pick = shown[index >= 0 ? index : 0], typed = q.trim().toUpperCase();
    if (pick) choose(pick.ticker);
    else if (OPENS.test(typed)) choose(typed);
  };
  const chips = [...favorites.map(c => ({ ...c, favorite: true })), ...POPULAR.filter(c => !favorites.some(f => f.ticker === c.ticker)).map(c => ({ ...c, favorite: false }))].slice(0, Math.max(POPULAR.length, favorites.length));
  if (symbol) return <AssetPage symbol={symbol} onBack={() => setSymbol(null)} backLabel={en ? "Home" : "Início"} onOpenAnalysis={onOpenAnalysis} onNewAnalysis={onNewAnalysis} onUpgrade={onUpgrade} onUsageChange={onUsageChange} />;

  return <section className={styles.home}>
    <div className={styles.hero}>
      <h1 className={styles.title}>{en ? "Which company do you want to understand better?" : "Qual empresa você quer entender melhor?"}</h1>
      <form role="search" onSubmit={submit} className={styles.search}>
        <label className={styles.label}><span className="sr-only">{en ? "Search a company or ticker" : "Buscar empresa ou ticker"}</span><Search size={20} aria-hidden="true" />
          <input ref={input} value={q} role="combobox" aria-expanded={open && shown.length > 0} aria-controls="home-companies" aria-autocomplete="list" aria-activedescendant={open && index >= 0 ? `home-company-${index}` : undefined}
            autoComplete="off" spellCheck={false} placeholder={en ? "Search a company or ticker" : "Busque uma empresa ou ticker"}
            onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onChange={e => { setQ(e.target.value); setOpen(true); setIndex(-1); }}
            onKeyDown={e => { if (e.key === "ArrowDown") { e.preventDefault(); setIndex(i => Math.min(shown.length - 1, i + 1)); } else if (e.key === "ArrowUp") { e.preventDefault(); setIndex(i => Math.max(-1, i - 1)); } else if (e.key === "Escape") setOpen(false); }} />
        </label>
        {q.trim() ? <button type="submit" aria-label={en ? "Search" : "Buscar"} className={styles.go}>{searching ? <Loader2 size={18} className="animate-spin" aria-hidden="true" /> : <ArrowRight size={18} aria-hidden="true" />}</button> : <kbd aria-hidden="true" className={styles.kbd}>/</kbd>}
        {open && term.length > 0 && (shown.length > 0 || term.length >= 2) && <div className={styles.list}>
          {shown.length === 0 && <p role="status" className={styles.empty}>{waiting ? <><Loader2 size={14} className="animate-spin" aria-hidden="true" />{en ? "Searching…" : "Buscando…"}</> : (en ? "No company found. B3 tickers need their number, like PETR4." : "Nenhuma empresa encontrada. Tickers da B3 levam o número, como PETR4.")}</p>}
          <ul id="home-companies" role="listbox">{shown.map((c, i) => <li key={`${c.market}-${c.ticker}`} id={`home-company-${i}`} role="option" aria-selected={index === i} onMouseDown={e => e.preventDefault()} onMouseEnter={() => setIndex(i)} onClick={() => choose(c.ticker)} className={`${styles.option} ${index === i ? styles.active : ""}`}>
            <CompanyLogo small symbol={c.ticker} company={c.name} /><span className={styles.ticker}>{c.ticker}</span><span className={styles.name}>{c.name}</span><span className={styles.market}>{c.market}</span>
          </li>)}</ul>
        </div>}
      </form>
      <div className={styles.popular}>
        <p className={styles.popularTitle}>{favorites.length ? (en ? "Your favorites and popular companies" : "Suas favoritas e populares") : (en ? "Popular with investors" : "Populares entre investidores")}</p>
        <div className={styles.chips}>{chips.map(c => <button key={c.ticker} type="button" className={styles.chip} onClick={() => choose(c.ticker)} aria-label={`${c.name} (${c.ticker})${c.favorite ? (en ? ", favorite" : ", favorita") : ""}`}><Avatar symbol={c.ticker} />{c.name}{c.favorite && <Heart size={13} aria-hidden="true" className="text-[#e0457b]" fill="#e0457b" />}</button>)}</div>
      </div>
    </div>
    {favoritesRead && <Favorites list={favorites} cards={cards} failed={cardsFailed} en={en} onOpen={choose} />}
  </section>;
}

const label = (p: { year?: number; quarter?: number }, en: boolean) => p.year && p.quarter ? (en ? `Q${p.quarter} ${String(p.year).slice(2)}` : `${p.quarter}T${String(p.year).slice(2)}`) : "";
const before = (a: { year?: number; quarter?: number }, b: { year?: number; quarter?: number }) => !!(a.year && a.quarter && b.year && b.quarter) && a.year * 4 + a.quarter < b.year * 4 + b.quarter;
// Dates come as YYYY-MM-DD; read them as local days so they don't shift a day back west of UTC.
const day = (iso: string, en: boolean) => { const [y, m, d] = iso.split("-").map(Number); return new Intl.DateTimeFormat(en ? "en-US" : "pt-BR", { day: "numeric", month: "short", year: "numeric" }).format(new Date(y, m - 1, d)); };

// "The ones you like most": a card per favorite with the score of its newest results analysis and its results dates.
function Favorites({ list, cards, failed, en, onOpen }: { list: Company[]; cards: Record<string, Card> | null; failed: boolean; en: boolean; onOpen: (ticker: string) => void }) {
  return <section className={styles.favorites} aria-labelledby="home-favorites">
    <h2 id="home-favorites" className={styles.favoritesTitle}>{en ? "The ones you like most" : "As que você mais gosta"}</h2>
    {list.length === 0 ? <p className={styles.noFavorites}><Heart size={16} aria-hidden="true" className="shrink-0 text-[#e0457b]" />{en ? "No favorites yet. Open a company and tap Add to favorites to follow its score and results dates here." : "Nenhuma favorita ainda. Abra uma empresa e toque em Favoritar para acompanhar aqui a nota e as datas de resultado."}</p>
      : <ul className={styles.cards}>{list.map(c => {
        const card = cards?.[c.ticker], a = card?.analysis, last = card?.last, next = card?.next;
        const pending = !card && !failed;
        return <li key={c.ticker}><button type="button" className={styles.card} onClick={() => onOpen(c.ticker)}>
          <span className={styles.cardHead}><Avatar symbol={c.ticker} /><span className={styles.cardName}>{c.name}</span><span className={styles.ticker}>{c.ticker}</span></span>
          {pending ? <span className={styles.cardWait}><Loader2 size={14} className="animate-spin" aria-hidden="true" />{en ? "Loading…" : "Carregando…"}</span>
            : !card ? <span className={styles.cardWait}>{en ? "Could not load the details" : "Não foi possível carregar os detalhes"}</span>
            : <>
              <span className={styles.score}>{a?.score != null ? <><b>{a.score.toLocaleString(en ? "en-US" : "pt-BR", { maximumFractionDigits: 1 })}</b><small>/5</small></> : <b className={styles.noScore}>–</b>}
                <span>{!a ? (en ? "Not analyzed yet" : "Ainda sem análise") : `${a.score == null ? (en ? "No score · " : "Sem nota · ") : ""}${en ? "Analysis of" : "Análise do"} ${label(a, en)}`}
                  {a && last && before(a, last) && <em>{en ? `${label(last, en)} not analyzed yet` : `${label(last, en)} ainda sem análise`}</em>}</span></span>
              <span className={styles.dates}>
                <span><small>{en ? "Last results" : "Último resultado"}</small>{last ? `${label(last, en) ? label(last, en) + " · " : ""}${day(last.date, en)}` : (en ? "Not found" : "Não encontrado")}</span>
                <span><small>{en ? "Next results" : "Próximo resultado"}</small>{next ? `${label(next, en) ? label(next, en) + " · " : ""}${day(next.date, en)}${next.estimated ? (en ? " (estimate)" : " (estimativa)") : ""}` : (en ? "No date yet" : "Sem data ainda")}</span>
              </span>
            </>}
        </button></li>;
      })}</ul>}
  </section>;
}
