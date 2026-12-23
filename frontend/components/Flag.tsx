// Small round country flags, set on the corner of an icon the way Wise marks a currency, or standing for the country itself.
import type { ReactNode } from "react";
import type { Country } from "../lib/countryFlag";

const NAMES: Record<Country, string> = { BR: "Brasil", US: "EUA", CA: "Canadá", GB: "Reino Unido", IE: "Irlanda", CH: "Suíça", NL: "Países Baixos", LU: "Luxemburgo", DE: "Alemanha", FR: "França", JP: "Japão", IL: "Israel", CN: "China", TW: "Taiwan" };

const field = (fill: string) => <rect width="20" height="20" fill={fill} />;
const third = 20 / 3;
const bands = (colors: string[], upright = false) => <>{colors.map((c, i) => <rect key={c} x={upright ? i * third : 0} y={upright ? 0 : i * third} width={upright ? third : 20} height={upright ? 20 : third} fill={c} />)}</>;

// Each on a 20 by 20 square, cut to a circle.
const FLAGS: Record<Country, ReactNode> = {
  BR: <>
    {field("#009b3a")}
    <path d="M10 3.2 17.6 10 10 16.8 2.4 10z" fill="#fedf00" />
    <circle cx="10" cy="10" r="3.7" fill="#002776" />
    <path d="M6.5 9.3c2.3-.4 4.8-.1 7 1" stroke="#fff" strokeWidth=".7" fill="none" />
  </>,
  US: <>
    {field("#fff")}
    {[0, 2, 4, 6, 8, 10, 12].map(i => <rect key={i} y={i * 20 / 13} width="20" height={20 / 13} fill="#b22234" />)}
    <rect width="10" height={20 / 13 * 7} fill="#3c3b6e" />
  </>,
  CA: <>{field("#fff")}<path d="M0 0h4v20H0zM16 0h4v20h-4z" fill="#d52b1e" /><path d="M10 4.4 10.9 6.1 12.1 5.5 11.7 8.6 13.3 7 13.6 7.9 15.1 7.6 14.5 9.3 15.3 9.8 12.6 11.9 12.9 12.8 10.3 12.5 10.3 15.2 9.7 15.2 9.7 12.5 7.1 12.8 7.4 11.9 4.7 9.8 5.5 9.3 4.9 7.6 6.4 7.9 6.7 7 8.3 8.6 7.9 5.5 9.1 6.1z" fill="#d52b1e" /></>,
  GB: <>
    {field("#012169")}
    <path d="M0 0 20 20M20 0 0 20" stroke="#fff" strokeWidth="4" />
    <path d="M0 0 20 20M20 0 0 20" stroke="#c8102e" strokeWidth="1.4" />
    <path d="M10 0v20M0 10h20" stroke="#fff" strokeWidth="6" />
    <path d="M10 0v20M0 10h20" stroke="#c8102e" strokeWidth="3.4" />
  </>,
  IE: bands(["#169b62", "#fff", "#ff883e"], true),
  FR: bands(["#002654", "#fff", "#ce1126"], true),
  NL: bands(["#ae1c28", "#fff", "#21468b"]),
  LU: bands(["#ed2939", "#fff", "#00a1de"]),
  DE: bands(["#000", "#dd0000", "#ffce00"]),
  CH: <>{field("#da291c")}<path d="M10 4.6v10.8M4.6 10h10.8" stroke="#fff" strokeWidth="3.4" /></>,
  JP: <>{field("#fff")}<circle cx="10" cy="10" r="5" fill="#bc002d" /></>,
  IL: <>{field("#fff")}<path d="M0 2.8h20v2.6H0zM0 14.6h20v2.6H0z" fill="#0038b8" /><path d="M10.00 6.40 13.12 11.80 6.88 11.80zM10.00 13.60 6.88 8.20 13.12 8.20z" stroke="#0038b8" strokeWidth=".8" fill="none" /></>,
  CN: <>{field("#ee1c25")}<path d="M6.60 4.80 7.36 7.15 9.83 7.15 7.84 8.60 8.60 10.95 6.60 9.50 4.60 10.95 5.36 8.60 3.37 7.15 5.84 7.15zM10.52 4.94 10.96 4.23 10.43 3.59 11.24 3.79 11.68 3.09 11.74 3.92 12.55 4.12 11.77 4.43 11.83 5.27 11.29 4.63zM12.08 6.87 12.79 6.43 12.60 5.62 13.23 6.16 13.94 5.72 13.63 6.50 14.26 7.04 13.43 6.97 13.11 7.75 12.92 6.93zM12.08 9.36 12.91 9.27 13.08 8.46 13.42 9.22 14.25 9.13 13.63 9.69 13.97 10.45 13.25 10.04 12.63 10.60 12.80 9.78zM10.50 11.29 11.28 11.58 11.80 10.92 11.77 11.76 12.55 12.05 11.74 12.27 11.71 13.11 11.25 12.41 10.44 12.64 10.96 11.98z" fill="#ffff00" /></>,
  TW: <>{field("#fe0000")}<path d="M0 0h10v10H0z" fill="#000095" /><path d="M8.90 5.60 7.63 6.14 8.46 7.25 7.08 7.08 7.25 8.46 6.14 7.63 5.60 8.90 5.06 7.63 3.95 8.46 4.12 7.08 2.74 7.25 3.57 6.14 2.30 5.60 3.57 5.06 2.74 3.95 4.12 4.12 3.95 2.74 5.06 3.57 5.60 2.30 6.14 3.57 7.25 2.74 7.08 4.12 8.46 3.95 7.63 5.06z" fill="#fff" /></>,
};

export function Flag({ country, size = 14, className = "" }: { country: Country; size?: number; className?: string }) {
  return <svg width={size} height={size} viewBox="0 0 20 20" role="img" aria-label={NAMES[country]} className={`shrink-0 rounded-full ${className}`}>
    <defs><clipPath id={`flag-${country}`}><circle cx="10" cy="10" r="10" /></clipPath></defs>
    <g clipPath={`url(#flag-${country})`}>{FLAGS[country]}</g>
  </svg>;
}

// The country of a ticker: B3 codes carry their class number; the rest of the app trades in the US.
export const countryOf = (symbol: string): Country => /^([A-Z]{4}|B3SA)\d{1,2}$/.test(symbol.toUpperCase()) ? "BR" : "US";
