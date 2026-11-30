import type { MetadataRoute } from "next";
import { PUBLISHED_REPORTS } from "@/lib/publishedReports";
import { SITE_URL as siteUrl, pageAlternates } from "@/lib/seo";
import { PUBLIC_ANALYSES, analysisPath } from "@/lib/publicAnalyses";

const publicPages = ["", "/relatorios", "/privacy", "/terms", "/refund"];

export default function sitemap(): MetadataRoute.Sitemap {
  const pages = publicPages.flatMap((page) =>
    (["pt", "en"] as const).map((locale) => ({
      url: `${siteUrl}/${locale}${page}`,
      changeFrequency: page === "" || page === "/relatorios" ? "weekly" as const : "yearly" as const,
      priority: page === "" ? 1 : page === "/relatorios" ? 0.9 : 0.3,
      alternates: { languages: pageAlternates(locale, page).languages },
    })),
  );
  const reports = PUBLISHED_REPORTS.flatMap((report) =>
    (["pt", "en"] as const).map((locale) => ({
      url: `${siteUrl}/${locale}/relatorios/${report.slug}`,
      lastModified: report.as_of,
      changeFrequency: "monthly" as const,
      priority: 0.8,
      alternates: { languages: pageAlternates(locale, `/relatorios/${report.slug}`).languages },
    })),
  );
  const analyses = PUBLIC_ANALYSES.map((a) => ({
    url: `${siteUrl}${analysisPath(a)}`,
    lastModified: a.analyzed_at,
    changeFrequency: "yearly" as const,
    priority: 0.6,
  }));
  return [...pages, ...reports, ...analyses];
}
