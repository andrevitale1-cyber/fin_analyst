import Link from "next/link";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ArrowRight, ExternalLink } from "lucide-react";
import BrandLogo from "@/components/BrandLogo";
import AnalysisText from "@/components/AnalysisText";
import { SITE_URL } from "@/lib/seo";
import { PUBLIC_ANALYSES, analysisPath, analysisSummary, analysisTitle, findAnalysis, periodLabel, type PublicAnalysis } from "@/lib/publicAnalyses";

type Props = { params: Promise<{ locale: string; slug: string }> };

export const staticParamsFor = (kind: PublicAnalysis["kind"]) => () =>
  PUBLIC_ANALYSES.filter(a => a.kind === kind).map(a => ({ locale: a.locale, slug: a.slug }));

export const metadataFor = (kind: PublicAnalysis["kind"]) => async ({ params }: Props): Promise<Metadata> => {
  const { locale, slug } = await params;
  const a = findAnalysis(kind, locale, slug);
  if (!a) return {};
  const url = `${SITE_URL}${analysisPath(a)}`;
  return {
    title: analysisTitle(a),
    description: analysisSummary(a),
    alternates: { canonical: url },
    openGraph: { type: "article", url, title: analysisTitle(a), description: analysisSummary(a) },
  };
};

const SCORE_LABELS = {
  en: { receita_nota: "Revenue", lucro_nota: "Earnings", divida_nota: "Debt", rentabilidade_nota: "Profitability" },
  pt: { receita_nota: "Receita", lucro_nota: "Lucro", divida_nota: "Dívida", rentabilidade_nota: "Rentabilidade" },
};

export function pageFor(kind: PublicAnalysis["kind"]) {
  return async function PublicAnalysisPage({ params }: Props) {
    const { locale, slug } = await params;
    const a = findAnalysis(kind, locale, slug);
    if (!a) notFound();
    const en = a.locale === "en";
    const url = `${SITE_URL}${analysisPath(a)}`;
    const jsonLd = {
      "@context": "https://schema.org",
      "@type": "Article",
      headline: analysisTitle(a),
      description: analysisSummary(a),
      inLanguage: en ? "en-US" : "pt-BR",
      datePublished: a.analyzed_at,
      mainEntityOfPage: url,
      author: { "@type": "Organization", name: "FinAnalyser", url: SITE_URL },
      publisher: { "@type": "Organization", name: "FinAnalyser", url: SITE_URL },
      about: { "@type": "Corporation", name: a.name, tickerSymbol: a.ticker },
      ...(a.source ? { isBasedOn: a.source.url } : {}),
    };
    const scores = a.scores && Object.entries(SCORE_LABELS[en ? "en" : "pt"]).map(([key, label]) => [label, a.scores![key as keyof typeof a.scores]] as const);

    return (
      <div className="min-h-screen bg-slate-50 text-slate-700">
        <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }} />
        <nav className="border-b border-slate-200 bg-white">
          <div className="max-w-3xl mx-auto px-6 h-16 flex items-center justify-between">
            <Link href={`/${locale}`} className="flex items-center gap-2.5">
              <BrandLogo />
              <span className="text-lg font-bold tracking-tight text-slate-900">FinAnalyser</span>
            </Link>
            <Link href={`/${locale}/dashboard`} className="rounded-full bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700">
              {en ? "Analyze free" : "Analisar grátis"}
            </Link>
          </div>
        </nav>

        <main className="max-w-3xl mx-auto px-6 py-10">
          <p className="text-sm text-slate-500">
            <Link href={`/${locale}/relatorios`} className="hover:text-slate-900 underline-offset-2 hover:underline">{en ? "Results analyses" : "Análises de resultados"}</Link>
            {" › "}{a.name}
          </p>
          <h1 className="mt-3 text-3xl md:text-4xl font-bold tracking-tight text-slate-900">{analysisTitle(a)}</h1>
          <p className="mt-3 text-sm text-slate-500">
            {en ? "AI analysis of the official " : "Análise por IA do "}
            {a.kind === "call" ? (en ? "earnings call" : "call de resultados") : (en ? "earnings release" : "release de resultados")}
            {" · "}{periodLabel(a)}{" · "}{en ? "analyzed " : "analisado em "}{new Date(`${a.analyzed_at}T12:00:00Z`).toLocaleDateString(en ? "en-US" : "pt-BR", { day: "numeric", month: "short", year: "numeric" })}
          </p>

          {scores && (
            <dl className="mt-6 grid grid-cols-2 sm:grid-cols-5 gap-3">
              <div className="rounded-xl bg-slate-900 p-4 text-white">
                <dt className="text-xs uppercase tracking-wide text-slate-300">{en ? "Quarter score" : "Nota do trimestre"}</dt>
                <dd className="mt-1 text-2xl font-bold">{a.scores!.nota_geral ?? "–"}<span className="text-sm text-slate-400">/5</span></dd>
              </div>
              {scores.map(([label, value]) => (
                <div key={label} className="rounded-xl border border-slate-200 bg-white p-4">
                  <dt className="text-xs uppercase tracking-wide text-slate-500">{label}</dt>
                  <dd className="mt-1 text-2xl font-bold text-slate-900">{value ?? "–"}<span className="text-sm text-slate-400">/5</span></dd>
                </div>
              ))}
            </dl>
          )}

          <article className="mt-8 rounded-2xl border border-slate-200 bg-white p-6 md:p-8 text-[17px] leading-8 whitespace-pre-line">
            <AnalysisText text={a.text} />
          </article>

          {a.source && (
            <p className="mt-4 text-sm text-slate-500">
              {en ? "Source: " : "Fonte: "}
              <a href={a.source.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-sky-700 underline underline-offset-2">
                {a.source.title} <ExternalLink size={13} aria-hidden="true" />
              </a>
            </p>
          )}

          <section className="mt-10 rounded-2xl bg-slate-900 p-8 text-white">
            <h2 className="text-2xl font-bold">{en ? `Analyze ${a.name} or any other company` : `Analise ${a.name} ou qualquer outra empresa`}</h2>
            <p className="mt-2 text-slate-300">
              {en
                ? "Pick a company and a quarter. FinAnalyser finds the official release and the AI highlights what matters. 10 free analyses."
                : "Escolha a empresa e o trimestre. O FinAnalyser encontra o release oficial e a IA destaca o que importa. 10 análises grátis."}
            </p>
            <Link href={`/${locale}/dashboard`} className="mt-6 inline-flex items-center gap-2 rounded-full bg-white px-5 py-2.5 font-semibold text-slate-900 hover:bg-slate-200">
              {en ? "Start free" : "Começar grátis"} <ArrowRight size={18} aria-hidden="true" />
            </Link>
          </section>
        </main>
      </div>
    );
  };
}
