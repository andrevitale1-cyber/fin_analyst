"use client";

import { UserButton } from "@/lib/clerkTeste";
import { useLocale, useTranslations } from "next-intl";
import { ChevronLeft, History, House, LayoutDashboard, Menu, Scale, Table2, Wallet, X } from "lucide-react";
import BrandLogo from "./BrandLogo";
import LanguageSwitcher from "./LanguageSwitcher";
import RecentAnalyses from "./RecentAnalyses";

export default function DashboardSidebar({ active, open, collapsed, onClose, onCollapse, onNavigate, onSelectAnalysis, children }: {
  active: string; open: boolean; collapsed: boolean; onClose: () => void; onCollapse: (value: boolean) => void;
  onNavigate: (view: "home" | "dashboard" | "table" | "history" | "reports" | "comparison" | "portfolio") => void; children?: React.ReactNode;
  onSelectAnalysis?: (item: any) => void;
}) {
  const locale = useLocale();
  const t = useTranslations("Dashboard");
  const items = [["home", House, "home"], ["dashboard", LayoutDashboard, "newAnalysis"], ["table", Table2, "aggregatedTable"], ["comparison", Scale, "comparison"], ["portfolio", Wallet, "portfolio"], ["history", History, "history"]] as const;
  return <>
    {open && <div className="fixed inset-0 z-40 bg-black/60 md:hidden" onClick={onClose} />}
    <aside aria-label={locale === "en" ? "Main navigation" : "Navegação principal"} className={`fixed inset-y-0 left-0 z-50 flex w-72 shrink-0 flex-col overflow-y-auto scrollbar-none border-r border-white/10 bg-[#0b1526] p-6 text-white transition-transform md:sticky md:top-0 md:h-screen md:translate-x-0 ${open ? "translate-x-0" : "-translate-x-full"} ${collapsed ? "md:w-20 md:px-3" : ""}`}>
      <div className="mb-10 flex items-center justify-between gap-2">
        <a href={`/${locale}`} aria-label={locale === "en" ? "FinAnalyser home" : "Início FinAnalyser"} className="flex min-w-0 items-center gap-3 rounded-lg focus-visible:outline-2 focus-visible:outline-sky-400">
          <BrandLogo />
          {!collapsed && <span className="text-xl font-bold tracking-tight">FinAnalyser<span className="text-blue-500">.AI</span></span>}
        </a>
        <button onClick={onClose} aria-label={locale === "en" ? "Close menu" : "Fechar menu"} className="p-1 text-slate-400 md:hidden"><X size={21}/></button>
        {!collapsed && <button onClick={() => onCollapse(true)} aria-label={locale === "en" ? "Collapse menu" : "Recolher menu"} className="hidden p-1 text-slate-400 hover:text-white md:block"><ChevronLeft size={20}/></button>}
      </div>
      {collapsed && <button onClick={() => onCollapse(false)} aria-label={t("sidebar.menu")} className="mb-4 hidden h-10 items-center justify-center rounded-xl hover:bg-white/10 md:flex"><Menu size={20}/></button>}
      {/* Real links, so a right click, a middle click or Ctrl/Cmd+click opens the view in a new tab; a plain click stays on this page. */}
      <nav className="space-y-2">{items.map(([view, Icon, label]) => <a key={view} href={`/${locale}/dashboard${view === "home" ? "" : `?view=${view === "dashboard" ? "new" : view}`}`} onClick={e => { if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return; e.preventDefault(); onClose(); onNavigate(view); }} aria-current={active === view ? "page" : undefined} title={t(`nav.${label}`)} className={`flex w-full items-center gap-3 rounded-xl px-3 py-3 text-sm font-medium transition ${collapsed ? "justify-center" : "text-left"} ${active === view ? "bg-sky-500/15 text-sky-300" : "text-slate-400 hover:bg-white/5 hover:text-white"}`}><Icon size={20}/>{!collapsed && t(`nav.${label}`)}</a>)}</nav>
      {!collapsed && <RecentAnalyses key={active} onSelect={onSelectAnalysis}/>}
      <div className="mt-auto">{!collapsed && children}</div>
      <div className="mt-4 space-y-3 border-t border-white/10 pt-4">
        <LanguageSwitcher compact={collapsed} dark />
        <UserButton showName={!collapsed} appearance={{elements:{userButtonOuterIdentifier:"!text-white", avatarBox:"h-9 w-9"}}}/>
      </div>
    </aside>
  </>;
}
