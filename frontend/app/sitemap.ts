import type { MetadataRoute } from "next";
import { PUBLISHED_REPORTS } from "@/lib/publishedReports";
import { SITE_URL as siteUrl, pageAlternates } from "@/lib/seo";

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
  const reports = PUBLISHED_REPORTS.flatMap((report) => {
    const pt = `${siteUrl}${report.url}`;
    const en = pt.replace(/\.html$/, "-en.html");
    return [pt, en].map((url) => ({
      url,
      lastModified: report.as_of,
      changeFrequency: "monthly" as const,
      priority: 0.8,
      alternates: { languages: { "pt-BR": pt, en, "x-default": pt } },
    }));
  });
  return [...pages, ...reports];
}
