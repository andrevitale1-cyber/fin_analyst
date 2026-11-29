import type { NextConfig } from "next";
import createNextIntlPlugin from 'next-intl/plugin';

const withNextIntl = createNextIntlPlugin('./i18n/request.ts');

const nextConfig: NextConfig = {
  // One canonical host for SEO: www → apex (308).
  async redirects() {
    return [{
      source: "/:path*",
      has: [{ type: "host", value: "www.finanalyser.com.br" }],
      destination: "https://finanalyser.com.br/:path*",
      permanent: true,
    }];
  },
};

export default withNextIntl(nextConfig);
