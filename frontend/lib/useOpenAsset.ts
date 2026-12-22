import { useCallback, useEffect, useState } from "react";

const inHistory = (): string | null => typeof window === "undefined" ? null : window.history.state?.asset ?? null;

/** The company open in a view. Each one is an entry in the browser's history, so Back returns to the one before it. */
export function useOpenAsset() {
  const [symbol, setSymbol] = useState(inHistory);
  useEffect(() => {
    const sync = () => setSymbol(inHistory());
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, []);
  // The dashboard scrolls its main area, not the window.
  useEffect(() => { document.querySelector("main")?.scrollTo(0, 0); }, [symbol]);
  const open = useCallback((next: string | null) => { window.history.pushState({ asset: next }, ""); setSymbol(next); }, []);
  return [symbol, open] as const;
}
