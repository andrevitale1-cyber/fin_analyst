import type { NextConfig } from "next";
import createNextIntlPlugin from 'next-intl/plugin';
import { FULL_REPORTS_ENABLED, PUBLISHED_REPORTS, reportFile } from './lib/publishedReports';

const withNextIntl = createNextIntlPlugin('./i18n/request.ts');

const nextConfig: NextConfig = {
  typescript: { ignoreBuildErrors: true },
  // Friendly report URLs serve the static HTML; old file URLs 308 to them.
  async rewrites() {
    return {
      // While reports are off, the files in public/ answer 404: no page exists at this destination.
      beforeFiles: !FULL_REPORTS_ENABLED ? [{ source: "/published-reports/:path*", destination: "/pt/published-reports" }] : PUBLISHED_REPORTS.flatMap(report => (["pt", "en"] as const).map(locale => ({
        source: `/${locale}/relatorios/${report.slug}`,
        destination: reportFile(report, locale),
      }))),
    };
  },
  async redirects() {
    return [...PUBLISHED_REPORTS.flatMap(report => (["pt", "en"] as const).map(locale => ({
      source: reportFile(report, locale),
      destination: `/${locale}/relatorios/${report.slug}`,
      permanent: true,
    }))), {
      // One canonical host for SEO: www → apex (308).
      source: "/:path*",
      has: [{ type: "host", value: "www.finanalyser.com.br" }],
      destination: "https://finanalyser.com.br/:path*",
      permanent: true,
    }];
  },
};

export default withNextIntl(nextConfig);
