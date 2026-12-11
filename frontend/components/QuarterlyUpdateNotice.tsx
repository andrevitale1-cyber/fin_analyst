"use client";

import { useEffect, useState } from "react";
import { Sparkles, X } from "lucide-react";

// Announcement for the improved quarterly analysis; shown for 10 days from 2026-12-10.
const ENDS_AT = Date.parse("2026-12-21T00:00:00-03:00");
const DISMISSED = "quarterly-update-notice-2026-12";

export default function QuarterlyUpdateNotice({ locale }: { locale: string }) {
  const english = locale === "en";
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let dismissed = false;
    try { dismissed = localStorage.getItem(DISMISSED) === "1"; } catch { /* storage blocked: still show */ }
    if (dismissed || Date.now() >= ENDS_AT) return;
    const timer = window.setTimeout(() => setOpen(true), 0);
    return () => clearTimeout(timer);
  }, []);

  if (!open) return null;
  const close = () => {
    setOpen(false);
    try { localStorage.setItem(DISMISSED, "1"); } catch { /* ignore */ }
  };

  return <div role="status" className="mb-6 flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50 p-4 text-slate-800">
    <Sparkles size={20} className="mt-0.5 shrink-0 text-sky-600" aria-hidden="true" />
    <div className="min-w-0 flex-1 text-sm leading-6">
      <p className="font-semibold text-slate-900">{english ? "The quarterly analysis got better" : "A análise trimestral ficou melhor"}</p>
      <p>{english
        ? "We rebuilt how the AI scores results: clearer verdicts, denser numbers and a wider score range, with more 5s for outstanding quarters and more 1s for weak ones. Pick a company below and run a new analysis to see the difference."
        : "Reformulamos como a IA avalia os resultados: veredito mais direto, números mais densos e notas mais distribuídas, com mais 5 para trimestres excepcionais e mais 1 para os fracos. Escolha uma empresa abaixo e gere uma nova análise para ver a diferença."}</p>
    </div>
    <button onClick={close} aria-label={english ? "Dismiss" : "Fechar aviso"} className="rounded-md p-1 text-slate-500 transition hover:bg-sky-100 hover:text-slate-800"><X size={18} /></button>
  </div>;
}
