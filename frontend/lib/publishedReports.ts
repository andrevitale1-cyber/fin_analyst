// Off: no page, link, sitemap entry or static file serves a full report. The backend has its own switch, FULL_REPORTS_ENABLED.
export const FULL_REPORTS_ENABLED = false as boolean;

// Editorial HTML editions retain their original audit status; no automatic audit is bypassed.
export const PUBLISHED_REPORTS = !FULL_REPORTS_ENABLED ? [] : [{
  id: "editorial-nvda-20261022",
  company: "NVDA",
  company_name: "NVIDIA Corporation",
  symbol: "NVDA",
  period: "Company overview",
  scope: "company" as const,
  locale: "pt" as const,
  kind: "company" as const,
  created_at: "2026-10-22T15:00:00Z",
  as_of: "2026-10-22",
  score: 5,
  is_public: true,
  url: "/published-reports/nvda-20261022.html",
  slug: "nvidia-nvda",
}, {
  id: "editorial-aapl-20261022", company: "AAPL", company_name: "Apple Inc.", symbol: "AAPL",
  period: "Company overview", scope: "company" as const, locale: "pt" as const, kind: "company" as const,
  created_at: "2026-10-22T15:00:00Z", as_of: "2026-10-22", score: 4, is_public: true,
  url: "/published-reports/aapl-20261022.html", slug: "apple-aapl",
}];

export function publishedReportsForLocale(locale: string) {
  return PUBLISHED_REPORTS.map(report => ({
    ...report,
    locale: locale === "en" ? "en" as const : "pt" as const,
    url: `/${locale === "en" ? "en" : "pt"}/relatorios/${report.slug}`,
  }));
}

export function publishedReportForCompany(company: string, locale = "pt") {
  const normalized = company.trim().toUpperCase().replace(/[^A-Z0-9]/g, "");
  const aliases: Record<string, string> = { NVIDIA: "NVDA", NVIDIACORPORATION: "NVDA", APPLE: "AAPL", APPLEINC: "AAPL" };
  return publishedReportsForLocale(locale).find(report => report.company === (aliases[normalized] || normalized));
}

// Static HTML file behind each locale's friendly URL (served via rewrites in next.config.ts).
export const reportFile = (report: { url: string }, locale: string) =>
  locale === "en" ? report.url.replace(/\.html$/, "-en.html") : report.url;
