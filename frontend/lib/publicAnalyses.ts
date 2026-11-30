import analyses from "@/data/public-analyses.json";

// Snapshot written by scripts/export-public-analyses.py.
export type PublicAnalysis = (typeof analyses)[number];
export const PUBLIC_ANALYSES: PublicAnalysis[] = analyses;

export const analysisPath = (a: PublicAnalysis) => `/${a.locale}/${a.kind === "call" ? "calls" : "resultados"}/${a.slug}`;

export const findAnalysis = (kind: PublicAnalysis["kind"], locale: string, slug: string) =>
  PUBLIC_ANALYSES.find(a => a.kind === kind && a.locale === locale && a.slug === slug);

export const periodLabel = (a: PublicAnalysis) =>
  a.locale === "en" ? `Q${a.quarter} ${a.year}` : `${a.quarter}T${String(a.year).slice(2)}`;

export function analysisTitle(a: PublicAnalysis) {
  const who = `${a.name} (${a.ticker})`;
  if (a.locale === "en") return a.kind === "call" ? `${who} ${periodLabel(a)} earnings call analysis` : `${who} ${periodLabel(a)} earnings analysis`;
  return a.kind === "call" ? `${who}: análise da teleconferência do ${periodLabel(a)}` : `${who}: análise do resultado do ${periodLabel(a)}`;
}

// First sentence of the analysis, without Markdown, cut for a meta description.
export function analysisSummary(a: PublicAnalysis, limit = 155) {
  const plain = a.text.replace(/\*\*/g, "").replace(/^[#\-\d. ]+/gm, "").replace(/\s+/g, " ").trim();
  return plain.length <= limit ? plain : `${plain.slice(0, limit).replace(/\s+\S*$/, "")}…`;
}
