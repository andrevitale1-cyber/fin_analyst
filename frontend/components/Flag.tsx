// Small round country flags, set on the corner of an icon the way Wise marks a currency.
export type Country = "BR" | "US";

export function Flag({ country, size = 14, className = "" }: { country: Country; size?: number; className?: string }) {
  const label = country === "BR" ? "Brasil" : "EUA";
  return <svg width={size} height={size} viewBox="0 0 20 20" role="img" aria-label={label} className={`shrink-0 rounded-full ring-2 ring-white ${className}`}>
    <defs><clipPath id={`flag-${country}`}><circle cx="10" cy="10" r="10" /></clipPath></defs>
    <g clipPath={`url(#flag-${country})`}>
      {country === "BR" ? <>
        <rect width="20" height="20" fill="#009b3a" />
        <path d="M10 3.2 17.6 10 10 16.8 2.4 10z" fill="#fedf00" />
        <circle cx="10" cy="10" r="3.7" fill="#002776" />
        <path d="M6.5 9.3c2.3-.4 4.8-.1 7 1" stroke="#fff" strokeWidth=".7" fill="none" />
      </> : <>
        <rect width="20" height="20" fill="#fff" />
        {[0, 2, 4, 6, 8, 10, 12].map(i => <rect key={i} y={i * 20 / 13 * 2} width="20" height={20 / 13} fill="#b22234" />)}
        <rect width="10" height={20 / 13 * 7} fill="#3c3b6e" />
      </>}
    </g>
  </svg>;
}

// The country of a ticker: B3 codes carry their class number; the rest of the app trades in the US.
export const countryOf = (symbol: string): Country => /^([A-Z]{4}|B3SA)\d{1,2}$/.test(symbol.toUpperCase()) ? "BR" : "US";
