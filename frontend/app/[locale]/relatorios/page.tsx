import Link from "next/link";
import type { Metadata } from "next";
import { ArrowRight } from "lucide-react";
import BrandLogo from "@/components/BrandLogo";
import { publishedReportsForLocale } from "@/lib/publishedReports";
import { PUBLIC_ANALYSES, analysisPath, periodLabel } from "@/lib/publicAnalyses";
import { SITE_URL, pageAlternates } from "@/lib/seo";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  const en = locale === "en";
  return {
    title: en ? "Free stock research reports and investment theses" : "Relatórios de ações grátis: análises e teses de investimento",
    description: en
      ? "Free in-depth reports on companies like Apple and NVIDIA: business quality, financials, risks and analyst views, with links to official sources."
      : "Relatórios gratuitos e aprofundados sobre empresas como Apple e NVIDIA: qualidade do negócio, finanças, riscos e visão dos analistas, com links para as fontes oficiais.",
    alternates: pageAlternates(locale, "/relatorios"),
  };
}

export default async function ReportsHub({ params }: Props) {
  const { locale } = await params;
  const en = locale === "en";
  const reports = publishedReportsForLocale(locale);
  const date = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString(en ? "en-US" : "pt-BR", { day: "numeric", month: "short", year: "numeric" });

  const itemList = {
    "@context": "https://schema.org",
    "@type": "ItemList",
    itemListElement: [
      ...reports.map(report => ({ url: `${SITE_URL}${report.url}`, name: `${report.company_name} (${report.symbol})` })),
      ...PUBLIC_ANALYSES.map(a => ({ url: `${SITE_URL}${analysisPath(a)}`, name: `${a.name} (${a.ticker}) ${periodLabel(a)}` })),
    ].map((item, index) => ({ "@type": "ListItem", position: index + 1, ...item })),
  };

  return (
    <div className="min-h-screen bg-[#0A0D14] text-gray-300 font-sans">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(itemList) }} />
      <nav className="border-b border-white/10">
        <div className="max-w-5xl mx-auto px-6 h-16 flex items-center justify-between">
          <Link href={`/${locale}`} className="flex items-center gap-2.5">
            <BrandLogo />
            <span className="text-xl font-bold tracking-tight text-white">FinAnalyser</span>
          </Link>
          <Link href={`/${locale}/dashboard`} className="rounded-full bg-white px-4 py-2 text-sm font-semibold text-black hover:bg-gray-200">
            {en ? "Analyze free" : "Analisar grátis"}
          </Link>
        </div>
      </nav>

      <main className="max-w-5xl mx-auto px-6 py-16">
        <h1 className="text-4xl md:text-5xl font-bold text-white tracking-tight">
          {en ? "Stock research reports" : "Relatórios de ações"}
        </h1>
        <p className="mt-4 max-w-2xl text-lg text-gray-400">
          {en
            ? "Free, in-depth reports on business quality, financials, risks and what analysts expect. Every figure links to its source."
            : "Relatórios gratuitos e aprofundados sobre qualidade do negócio, finanças, riscos e o que os analistas esperam. Cada número tem link para a fonte."}
        </p>

        <ul className="mt-12 grid gap-4 sm:grid-cols-2">
          {reports.map(report => (
            <li key={report.id}>
              <a href={report.url} className="group flex items-center gap-4 rounded-2xl border border-white/10 bg-white/[0.03] p-5 hover:border-white/30 hover:bg-white/[0.06] transition-colors">
                <img src={`/benefits/company-logos/${report.symbol}.webp`} alt="" width={48} height={48} className="h-12 w-12 rounded-xl bg-white object-contain p-1.5" />
                <div className="min-w-0 flex-1">
                  <h2 className="text-lg font-semibold text-white">
                    {report.company_name} <span className="text-gray-500 font-normal">({report.symbol})</span>
                  </h2>
                  <p className="text-sm text-gray-400">
                    {en ? "Investment thesis" : "Tese de investimento"} · {en ? "Quality" : "Qualidade"} {report.score}/5 · {date(report.as_of)}
                  </p>
                </div>
                <ArrowRight size={18} className="text-gray-500 group-hover:text-white transition-colors" aria-hidden="true" />
              </a>
            </li>
          ))}
        </ul>

        {(["quarterly", "call"] as const).map(kind => {
          const items = PUBLIC_ANALYSES.filter(a => a.kind === kind);
          if (!items.length) return null;
          return (
            <section key={kind} className="mt-14">
              <h2 className="text-2xl font-bold text-white">
                {kind === "call" ? (en ? "Earnings call analyses" : "Análises de calls de resultados") : (en ? "Quarterly results analyses" : "Análises de resultados trimestrais")}
              </h2>
              <ul className="mt-5 grid gap-3 sm:grid-cols-2">
                {items.map(a => (
                  <li key={a.id}>
                    <Link href={analysisPath(a)} className="group flex items-center justify-between gap-3 rounded-xl border border-white/10 bg-white/[0.03] px-4 py-3 hover:border-white/30 hover:bg-white/[0.06] transition-colors">
                      <span className="min-w-0">
                        <span className="font-semibold text-white">{a.name}</span>{" "}
                        <span className="text-gray-500">({a.ticker}) · {periodLabel(a)}</span>
                        {a.locale !== (en ? "en" : "pt") && <span className="ml-2 rounded bg-white/10 px-1.5 py-0.5 text-xs uppercase text-gray-300">{a.locale}</span>}
                      </span>
                      <span className="shrink-0 text-sm text-gray-400">{a.scores ? `${a.scores.nota_geral}/5` : ""}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}

        <section className="mt-16 rounded-2xl border border-white/10 bg-white/[0.03] p-8">
          <h2 className="text-2xl font-bold text-white">
            {en ? "Want this for any company?" : "Quer isso para qualquer empresa?"}
          </h2>
          <p className="mt-2 text-gray-400">
            {en
              ? "Pick a company and a quarter. FinAnalyser finds the official release and the AI highlights what matters. 10 free analyses."
              : "Escolha a empresa e o trimestre. O FinAnalyser encontra o release oficial e a IA destaca o que importa. 10 análises grátis."}
          </p>
          <Link href={`/${locale}/dashboard`} className="mt-6 inline-flex items-center gap-2 rounded-full bg-white px-5 py-2.5 font-semibold text-black hover:bg-gray-200">
            {en ? "Start free" : "Começar grátis"} <ArrowRight size={18} aria-hidden="true" />
          </Link>
        </section>
      </main>
    </div>
  );
}
