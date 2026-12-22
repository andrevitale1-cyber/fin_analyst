"use client";
// Só para ver a tela sem entrar numa conta: nunca mesclar.
const getToken = async () => "teste";
const user = { id: "user_teste", publicMetadata: {}, primaryEmailAddress: null, emailAddresses: [] };
export const useAuth = () => ({ getToken, userId: user.id, isLoaded: true, isSignedIn: true }) as any;
export const useUser = () => ({ user, isLoaded: true, isSignedIn: true }) as any;
export const useClerk = () => ({}) as any;
export const UserButton = (_: any) => <span className="grid h-8 w-8 place-items-center rounded-full bg-orange-600 text-white">A</span>;
if (typeof window !== "undefined" && !(window as any).__mock) {
  (window as any).__mock = true;
  const real = window.fetch.bind(window), log: string[] = ((window as any).__calls = []);
  const NAMES: [string, string, string][] = [["Micron Technology", "MU", "Nasdaq"], ["CAVA GROUP, INC.", "CAVA", "NYSE"], ["RUBRIK, INC.", "RBRK", "NYSE"], ["VIVARA", "VIVA3", "B3"], ["MULTIPLAN EMPREENDIMENTOS IMOBILIARIOS", "MULT3", "B3"], ["TAESA", "TAEE11", "B3"], ["SK hynix", "000660.KS", "Coreia"], ["BERKSHIRE HATHAWAY INC", "BRK-B", "NYSE"], ["MUELLER INDUSTRIES INC", "MLI", "NYSE"]];
  const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
  window.fetch = async (input: any, init?: any) => {
    const url = String(input?.url ?? input);
    if (!url.includes("api-finanalyzer") && !url.includes("onrender.com")) return real(input, init);
    const u = new URL(url), p = u.pathname; log.push(p + u.search);
    await new Promise(r => setTimeout(r, 350));
    if (init?.signal?.aborted) throw new DOMException("aborted", "AbortError");
    if (p === "/api/company-suggestions") { const q = (u.searchParams.get("q") || "").toUpperCase(); return json(NAMES.filter(n => n[0].toUpperCase().includes(q) || n[1].includes(q)).map(([name, ticker, market]) => ({ name, ticker, market }))); }
    if (p === "/api/assets/favorites") return json({ favorites: [{ symbol: "CAVA", name: "Cava Group" }] });
    if (p === "/api/portfolio") return json({ positions: [], transactions: [], summary: null });
    if (p === "/api/check-access") return json({ has_access: true, analysis_remaining: 10 });
    let m = p.match(/^\/api\/assets\/([^/]+)\/profile$/);
    if (m) { const s = decodeURIComponent(m[1]); return json({ name: NAMES.find(n => n[1] === s)?.[0] ?? s, sector: "Setor de teste", industry: null, website: null, about: "Texto de teste da empresa " + s + ". ".repeat(1) + "Números de exemplo.", source: null }); }
    m = p.match(/^\/api\/assets\/([^/]+)$/);
    if (m) { const s = decodeURIComponent(m[1]); return json({ symbol: s, quote: { price: 47.5, changePercent: 1.2, currency: /\d$/.test(s) ? "BRL" : "USD", asOf: null, source: null, points: [] }, multiples: { marketCap: 4e9, pe: 20 }, quarters: [{ year: 2026, quarter: 3, released: true, releaseUrl: null, results: null, call: null }] }); }
    return json({ detail: "sem dados no teste" }, 404);
  };
}
