"use client";

import { useLocale } from "next-intl";
import AudienceCards from "@/components/AudienceCards";
import LandingIntro from "@/components/LandingIntro";
import AnalysisStory from "@/components/AnalysisStory";
import SearchBenefit from "@/components/SearchBenefit";
import RatingHistoryBenefit from "@/components/RatingHistoryBenefit";
import ScoreScaleBenefit from "@/components/ScoreScaleBenefit";
import CompanyLogosBenefit from "@/components/CompanyLogosBenefit";
import AggregatedTableSection from "@/components/AggregatedTableSection";
import MetaAnalysisSection from "@/components/MetaAnalysisSection";
import CallAnalysisSection from "@/components/CallAnalysisSection";
import FullReportShowcase from "@/components/FullReportShowcase";
import { FULL_REPORTS_ENABLED } from "@/lib/publishedReports";
import ComparisonShowcase from "@/components/ComparisonShowcase";
import SiteCredit from "@/components/SiteCredit";
import PricingSection from "@/components/PricingSection";
import benefitsStyles from "@/components/BenefitsLayout.module.css";
import { Link } from "@/i18n/routing";
import { requestRedditGetStarted } from "@/lib/redditPixel";
import BrandLogo from "../../components/BrandLogo";
import { ArrowRight } from "lucide-react";
import NvidiaPromo from "@/components/NvidiaPromo";

export default function LandingPage() {
  const locale = useLocale();
  return (
    <LandingPageContent locale={locale} />
  );
}
function LandingPageContent({ locale }: { locale: string }) {

  return (
    <div className="min-h-screen bg-[#0A0D14] text-gray-100 font-sans antialiased selection:bg-blue-500/30 overflow-x-clip">

      <NvidiaPromo locale={locale} />

      <LandingIntro locale={locale} />

      <AudienceCards locale={locale} />

      <AnalysisStory locale={locale} />

      {/* --- SECÇÃO: FUNCIONALIDADES --- */}
      <div id="funcionalidades" className="flex flex-col">

        <section className="mx-2 rounded-2xl bg-[#f2f3f8] px-3 py-8 sm:mx-6 sm:px-12 sm:py-16">
          <div className="mx-auto max-w-[1280px]">
            <h2 className="mx-auto max-w-[1080px] text-center text-[28px] font-bold leading-[1.1] tracking-tight text-[#0a0a1f] sm:text-[56px]">
              {locale === "en" ? "Unlock" : "Descubra"}<br />
              <span className="bg-gradient-to-r from-[#3428ff] to-[#62a0ff] bg-clip-text text-transparent">{locale === "en" ? "FinAnalyser’s key benefits" : "os benefícios do FinAnalyser"}</span>
            </h2>
            <div className="mt-6 grid items-stretch gap-4 sm:mt-12 lg:grid-cols-2">
              <SearchBenefit locale={locale} />
              <RatingHistoryBenefit locale={locale} />
            </div>
            <div className={benefitsStyles.bottom}>
              <ScoreScaleBenefit locale={locale} />
              <div className={benefitsStyles.right}>
                <CompanyLogosBenefit locale={locale} />
                <div className={benefitsStyles.cta}>
                  <h3>{locale === "en" ? "Ready to turn reports into clearer insights?" : "Pronto para transformar relatórios em mais clareza?"}</h3>
                  <Link href="/dashboard" onClick={requestRedditGetStarted}>{locale === "en" ? "Get started" : "Começar agora"}<ArrowRight size={16} /></Link>
                </div>
              </div>
            </div>
          </div>
        </section>

        <AggregatedTableSection locale={locale} />
        <MetaAnalysisSection locale={locale} />
        <CallAnalysisSection locale={locale} />
        {FULL_REPORTS_ENABLED && <FullReportShowcase locale={locale} />}
        <ComparisonShowcase locale={locale} />

      </div>

      <PricingSection locale={locale} />

      {/* --- FOOTER --- */}
      <footer className="border-t border-white/10 bg-[#0A0D14] pt-24 pb-12">
        <div className="max-w-7xl mx-auto px-6">

          <div className="flex flex-col md:flex-row justify-between items-center gap-6 mb-16">
            <div className="flex items-center gap-4">
              <BrandLogo size={48} />
              <span className="text-2xl font-bold text-white tracking-tight">FinAnalyser</span>
            </div>

            <div className="flex gap-8">
              <a href="/terms" className="text-base text-gray-400 hover:text-white transition-colors font-medium">{locale === "en" ? "Terms of Use" : "Termos de Uso"}</a>
              <a href="/privacy" className="text-base text-gray-400 hover:text-white transition-colors font-medium">{locale === "en" ? "Privacy" : "Privacidade"}</a>
              <a href="/refund" className="text-base text-gray-400 hover:text-white transition-colors font-medium">{locale === "en" ? "Refund" : "Reembolso"}</a>
            </div>
          </div>

          <div className="border-t border-white/10 pt-12 text-sm text-gray-400 space-y-4 text-justify leading-relaxed font-light">
            <p>
              {locale === "en" ? (
                <><strong className="text-gray-300 font-semibold">IMPORTANT DISCLAIMER:</strong> FinAnalyser provides <strong className="text-gray-300 font-semibold">educational and informational content and is not investment advice</strong>. The analysis presented on this platform is generated by Artificial Intelligence algorithms and serves only as an <strong className="text-gray-300 font-semibold">auxiliary support tool</strong>. It <strong className="text-gray-300 font-semibold">does not replace human analysis</strong>, nor does it constitute a recommendation to buy or sell assets. FinAnalyser is not responsible for the accuracy, completeness, or timeliness of the data, nor for any investment decisions or financial losses resulting from the use of this information. Past performance does not guarantee future results.</>
              ) : (
                <><strong className="text-gray-300 font-semibold">AVISO IMPORTANTE SOBRE IA:</strong> O FinAnalyser oferece <strong className="text-gray-300 font-semibold">conteúdo educativo e informativo e não é recomendação de investimento</strong>. A análise apresentada nesta plataforma é gerada por algoritmos de Inteligência Artificial e serve apenas como uma <strong className="text-gray-300 font-semibold">ferramenta auxiliar de suporte</strong>. Ela <strong className="text-gray-300 font-semibold">não substitui a análise humana</strong>, nem constitui recomendação de compra ou venda de ativos. O FinAnalyser não se responsabiliza pela precisão, integridade ou atualização dos dados, nem por quaisquer decisões de investimento ou prejuízos financeiros decorrentes do uso destas informações. Rentabilidade passada não representa garantia de rentabilidade futura.</>
              )}
            </p>
            <p className="text-center pt-10 text-gray-500 font-medium">
              {locale === "en" ? "© 2026 FinAnalyser Inc. All rights reserved." : "© 2026 FinAnalyser Inc. Todos os direitos reservados."}
            </p>
          </div>
          <SiteCredit locale={locale} />
        </div>
      </footer>
    </div>
  );
}
