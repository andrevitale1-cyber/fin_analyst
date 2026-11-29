export const SITE_URL = "https://finanalyser.com.br";

// Canonical + hreflang for a localized page; `path` is "" for home or "/privacy" etc.
export function pageAlternates(locale: string, path: string) {
  return {
    canonical: `${SITE_URL}/${locale === "en" ? "en" : "pt"}${path}`,
    languages: {
      "pt-BR": `${SITE_URL}/pt${path}`,
      en: `${SITE_URL}/en${path}`,
      "x-default": `${SITE_URL}/pt${path}`,
    },
  };
}
