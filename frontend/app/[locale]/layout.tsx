import type { Metadata } from "next";
import localFont from "next/font/local";
import { ClerkProvider } from "@clerk/nextjs";
import { Analytics } from "@vercel/analytics/next";
import { NextIntlClientProvider } from 'next-intl';
import { getMessages } from 'next-intl/server';
import "../globals.css";
import CookieConsent from "../../components/CookieConsent";
import { SITE_URL, pageAlternates } from "@/lib/seo";

// Fonts live in the repo so builds don't download them from Google Fonts.
const inter = localFont({
  src: "../fonts/inter-latin-wght-normal.woff2",
  weight: "100 900",
});

const playfair = localFont({
  src: "../fonts/playfair-display-latin-wght-normal.woff2",
  weight: "400 900",
  variable: "--font-playfair",
});

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale } = await params;
  const isEnglish = locale === "en";

  return {
    metadataBase: new URL(SITE_URL),
    // Home canonical; legal pages override via their own layout.tsx.
    alternates: pageAlternates(locale, ""),
    title: {
      default: isEnglish
        ? "FinAnalyser | AI-powered financial statement analysis"
        : "FinAnalyser | Análise de resultados financeiros com IA",
      template: "%s | FinAnalyser",
    },
    description: isEnglish
      ? "Find official company earnings releases and earnings call transcripts automatically. Analyze financial performance with AI, clear metrics, and source links."
      : "Encontre releases de resultados e transcripts de empresas automaticamente. Analise o desempenho financeiro com IA, indicadores claros e links para as fontes.",
    applicationName: "FinAnalyser",
    icons: {
      icon: [
        { url: "/brand/favicon-v3-48.png", type: "image/png", sizes: "48x48" },
        { url: "/brand/favicon-v3-192.png", type: "image/png", sizes: "192x192" },
        { url: "/brand/favicon-v3-512.png", type: "image/png", sizes: "512x512" },
      ],
      shortcut: "/favicon.ico?v=3",
      apple: { url: "/brand/apple-touch-icon-v3.png", sizes: "180x180", type: "image/png" },
    },
    openGraph: {
      type: "website",
      siteName: "FinAnalyser",
      locale: isEnglish ? "en_US" : "pt_BR",
      title: isEnglish
        ? "FinAnalyser | AI-powered financial analysis"
        : "FinAnalyser | Análise financeira com inteligência artificial",
      description: isEnglish
        ? "Analyze company earnings releases and call transcripts with AI and traceable sources."
        : "Analise releases de resultados e transcripts de calls com IA e fontes verificáveis.",
    },
    twitter: {
      card: "summary_large_image",
      title: isEnglish
        ? "FinAnalyser | AI-powered financial analysis"
        : "FinAnalyser | Análise financeira com inteligência artificial",
      description: isEnglish
        ? "Find and analyze company earnings documents with AI and source links."
        : "Encontre e analise documentos financeiros com IA e links para as fontes.",
    },
  };
}

function siteJsonLd(locale: string) {
  const en = locale === "en";
  return [
    {
      "@context": "https://schema.org",
      "@type": "Organization",
      name: "FinAnalyser",
      url: SITE_URL,
      logo: `${SITE_URL}/brand/favicon-v3-512.png`,
    },
    {
      "@context": "https://schema.org",
      "@type": "SoftwareApplication",
      name: "FinAnalyser",
      url: `${SITE_URL}/${en ? "en" : "pt"}`,
      applicationCategory: "FinanceApplication",
      operatingSystem: "Web",
      inLanguage: en ? "en-US" : "pt-BR",
      offers: [
        { "@type": "Offer", name: en ? "Free" : "Grátis", price: "0", priceCurrency: "BRL" },
        { "@type": "Offer", name: "Premium", price: "29", priceCurrency: "BRL" },
      ],
    },
  ];
}

export default async function RootLayout({
  children,
  params,
}: Readonly<{
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}>) {
  const { locale } = await params;
  const messages = await getMessages();

  return (
    <ClerkProvider>
      <html lang={locale === "pt" ? "pt-BR" : locale} className={playfair.variable}>
        <body className={inter.className}>
          <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(siteJsonLd(locale)) }} />
          <CookieConsent locale={locale} />
          <NextIntlClientProvider messages={messages}>
            {children}
          </NextIntlClientProvider>
          <Analytics />
        </body>
      </html>
    </ClerkProvider>
  );
}
