import { PUBLISHED_REPORTS } from "@/lib/publishedReports";
import { PUBLIC_ANALYSES, analysisPath, analysisTitle } from "@/lib/publicAnalyses";
import { SITE_URL } from "@/lib/seo";

export const dynamic = "force-static";

// llms.txt (https://llmstxt.org): a Markdown map of the site for AI assistants.
export function GET() {
  const reports = PUBLISHED_REPORTS.map(r =>
    `- [${r.company_name} (${r.symbol}) — relatório completo e tese de investimento](${SITE_URL}/pt/relatorios/${r.slug}) ([English](${SITE_URL}/en/relatorios/${r.slug}))`);
  const analyses = PUBLIC_ANALYSES.map(a => `- [${analysisTitle(a)}](${SITE_URL}${analysisPath(a)})`);
  const body = `# FinAnalyser

> FinAnalyser é uma ferramenta brasileira de análise de resultados trimestrais de empresas com IA. O usuário escolhe a empresa (B3 ou EUA) e o trimestre; o FinAnalyser busca o release oficial (SEC, relações com investidores ou B3), confere o período e a IA explica receita, margens, lucro, caixa e dívida, com nota de 1 a 5 e link para a fonte. Também analisa transcrições de calls de resultados e compara empresas lado a lado.

Para quem é: investidores pessoa física, analistas e estudantes que acompanham balanços de empresas brasileiras e americanas e querem entender um resultado em minutos, com a fonte oficial ao lado.

Planos: Grátis (10 análises de resultados ou calls, sem prazo) e Premium (R$ 29/mês, análises adicionais e relatórios detalhados). Conteúdo educativo; não é recomendação de investimento.

## Principais páginas

- [Início (português)](${SITE_URL}/pt): o que o FinAnalyser faz, exemplos e planos
- [Home (English)](${SITE_URL}/en)
- [Relatórios públicos](${SITE_URL}/pt/relatorios): relatórios completos e análises trimestrais gratuitas
- [Criar conta e analisar grátis](${SITE_URL}/pt/dashboard)

## Relatórios completos

${reports.join("\n")}

## Análises de resultados e calls

${analyses.join("\n")}

## Opcional

- [Política de privacidade](${SITE_URL}/pt/privacy)
- [Termos de uso](${SITE_URL}/pt/terms)
- [Sitemap](${SITE_URL}/sitemap.xml)
`;
  return new Response(body, { headers: { "Content-Type": "text/markdown; charset=utf-8" } });
}
