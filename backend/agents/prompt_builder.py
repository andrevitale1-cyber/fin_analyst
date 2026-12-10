import json
import os
import hashlib

QUALITY_RULES = """FILTROS DE QUALIDADE (METODOLOGIA BYHOLDER):
- Foco em alocação de capital e geração de valor.
- Analise SBC (Stock Based Compensation) e vantagens competitivas quando houver evidência no documento.
- Em cada seção 1 a 4, desenvolva a análise em parágrafos: dado atual e comparação com período equivalente do ano anterior ou trimestre anterior quando disponíveis; principais causas da mudança; consequência para qualidade do resultado e risco. Calcule variações apenas com bases comparáveis e mostre a conta ou os valores usados.
- Abra cada bloco analítico com uma frase de destaque em negrito que traga a métrica, o valor do período e a comparação mais útil. Em seguida, explique os fatores que moveram o resultado, a qualidade/recorrência desse movimento e sua implicação. Não repita o mesmo número sem acrescentar interpretação.
- Vá além de adjetivos como 'forte' e 'sólido': explique o que melhorou, o que piorou e se o movimento parece recorrente ou pontual. Considere segmentos, preço/volume, custos, margens, caixa, capital de giro e endividamento apenas quando o documento trouxer dados.
- Se faltar comparativo, fluxo de caixa, guidance ou outra métrica necessária, diga explicitamente o que não é possível concluir. Ausência de uma métrica não é evidência negativa; não invente dados nem penalize automaticamente uma dimensão sustentada por outras evidências relevantes.
- Priorize a composição e a contribuição dos segmentos de negócio para a receita e para seu crescimento. Não destaque concentração geográfica por padrão; mencione geografia apenas quando houver exposição comprovada e material a risco regulatório, comercial ou operacional.
- Não trate aquisições, capex estratégico, recompra ou dividendos como positivos/negativos automaticamente. Avalie preço, financiamento, efeitos recorrentes, diluição, obrigações contingentes, retorno esperado e execução apenas com evidências do release. Separe crescimento orgânico de crescimento adquirido."""

EDITORIAL_RULES = """PADRÃO EDITORIAL E FORMATAÇÃO:
- Use tom profissional, elegante, analítico e jornalístico. Construa uma narrativa fluida e foque em geração de valor.
- Use tabelas Markdown quando houver quebra de receitas por segmento, linhas de crédito ou revisão de guidance. Para segmentos, prefira as colunas segmento, receita, participação na receita, comparação anual e contribuição para o crescimento. Use bullet points para destaques operacionais, despesas e linhas de serviços/seguros quando houver dados.
- {number_style}
- Para instituições financeiras, trate de Margem Financeira (NII), ROE, Índice de Eficiência, Custo de Crédito, NPL/inadimplência e Basileia (CET1), se houver dados.
- Para varejo ou indústria, trate de Receita Líquida, EBITDA, Margem Bruta/EBITDA, Dívida Líquida/EBITDA e Vendas Mesmas Lojas (SSS), se houver dados.
- Contextualize aquisições separando crescimento orgânico da consolidação de M&As; não reduza a nota apenas pela existência de M&A.
- Todas as notas são inteiros: 1, 2, 3, 4 ou 5. Não use decimais nas notas."""

QUARTERLY_READING_RULES = """LEITURA ECONÔMICA DOS DESTAQUES TRIMESTRAIS:
- Identifique no documento como a empresa ganha dinheiro e a fase de seu ciclo operacional. Selecione os indicadores que explicam o resultado; não imponha métricas de bancos a seguradoras, de software a telecomunicações ou de outro modelo de negócio. Use somente os documentos fornecidos, incluindo suas notas e explicações.
- Em cada bloco das seções 1 a 4, encadeie número atual e comparação útil, causa documentada e consequência para o negócio. Explique como preço, volume, mix, despesas, segmentos e resultado financeiro se compensaram. Não transforme uma sequência de indicadores em diagnóstico sem estabelecer essas relações. Atribua explicações da administração quando relevante; se a conexão for inferência da IA, deixe isso claro e não apresente hipótese como causa comprovada. Todo juízo (margem menor, caixa abaixo do lucro) vem com a causa documentada; sem causa, descreva o número sem julgá-lo.
- Preserve período, base contábil, perímetro e denominador: trimestre, acumulado ou LTM; gerencial ou IFRS; reportado ou ajustado; receita bruta ou líquida. Explique diferenças materiais entre essas bases e não confunda mudança de apresentação com crescimento econômico. Identifique a data da divulgação, sem usar a data da reunião de resultados, do encerramento fiscal ou da cotação de referência como substituta.
- Investigue a composição antes de julgar: margem estável pode esconder ganhos absorvidos por despesas; queda de caixa pode refletir capital de giro, comparação excepcional ou investimentos; melhora de lucro pode vir do financeiro ou de efeitos pontuais. Explique essas relações somente com evidência e preserve pressões materiais mesmo quando houver uma explicação estratégica. Em caixa e dívida, diferencie disponibilidade bruta, dívida líquida e definições ajustadas, inclusive recebíveis descontados, arrendamentos e créditos de desinvestimentos quando divulgados.
- Use indicadores próprios do ciclo quando divulgados: vendas nas mesmas lojas e maturação no varejo; vendas, distratos, obras e margem a apropriar em incorporação; safra, entregas e recebimentos no agro; locação e renovação/venda de ativos em locadoras; prêmios, sinistralidade e solvência em seguros. Explique sua relação econômica sem presumir que sazonalidade ou expansão eliminam risco.
- Medidas ajustadas/não-GAAP: quando o documento divulgar lucro, EBITDA, margem ou fluxo de caixa ajustados (non-GAAP, recorrente, ex-itens) e a diferença para o número reportado for relevante para a leitura do resultado, traga os dois valores, cada um com sua comparação anual, nomeie a medida como a empresa a nomeia e cite os principais itens da conciliação com seus valores quando divulgados (por exemplo SBC, amortização de intangíveis adquiridos, reestruturação, impairment, efeitos cambiais, contingências ou ganhos e perdas pontuais). Diga se os ajustes parecem recorrentes ou pontuais e se o ajustado melhora ou piora a narrativa do reportado. Não trate o ajustado como superior ao reportado nem o use sozinho para sustentar a nota: itens chamados de não recorrentes que se repetem a cada trimestre e o SBC contínuo são custos reais. Use somente a conciliação do documento; não crie ajustes próprios nem estime medidas não divulgadas. Quando o ajuste for pequeno ou o documento não trouxer medida ajustada, não mencione o tema.
- Guidance: quando houver guidance formal, mantenha os intervalos como a empresa os apresenta (US$ 65,0 bi ± 2%; 74,8% ± 50 bps) e diga a variação do ponto médio contra o trimestre atual. Quando o guidance GAAP e o não-GAAP diferirem, explique em uma frase a origem da diferença segundo o documento. Diferencie guidance formal de sinais qualitativos e compare com o guidance anterior somente quando o documento trouxer essa comparação.
- Nunca escreva sobre dados ausentes: frases como "o release não informa", "não é possível identificar", "a fonte não quantifica" ou "não há decomposição" são proibidas; se o dado não existe, o tema simplesmente não aparece, sem aviso genérico ao fim do parágrafo. Falta de TIR numérica, SBC, payback ou rentabilidade isolada de uma iniciativa não é, por si só, contraponto ao desempenho observado. Não use ausência de informação como motivo para reduzir nota; quando uma dimensão inteira não puder ser avaliada, use N/A na etiqueta da nota, sem comentar a lacuna no texto.
- Tabelas são condicionadas à existência de dados comparáveis úteis, mesmo quando as instruções gerais sugerirem uma tabela. Não crie tabelas repletas de 'não divulgado', não misture receita, prêmios, reservas e lucro como se fossem participações na mesma receita e não repita números sem função explicativa."""

QUARTERLY_CONCLUSION_RULES = """Produza uma síntese econômica integrada e compacta, em vez de uma segunda passagem por todas as seções. Antes da reação de mercado, use no máximo um parágrafo curto de 60–100 palavras se houver um mecanismo importante que exija explicação adicional; caso contrário, vá diretamente à reação de mercado. Não crie blocos separados para expansão, digital, investimentos, balanço e riscos apenas para preencher tópicos.

Depois do parágrafo de reação do mercado exigido abaixo, encerre com um único parágrafo iniciado por "Conclusão IA:" / "AI Conclusion:", com 150–190 palavras, ou menos quando a fonte for limitada. Só o rótulo deve ficar em negrito. Siga sempre esta ordem: (1) classifique o trimestre e dê a mensagem central em uma frase: o que ele revelou sobre o negócio além da variação do lucro; (2) o motor principal, com dois ou três números, e como outros fatores o absorveram, reforçaram ou compensaram; (3) a qualidade do resultado: reportado versus ajustado (não-GAAP) quando a diferença for relevante e a conversão em caixa; (4) o que o guidance formal indica para o próximo período, em uma frase com números, quando houver; (5) a condição que mais importa para a evolução do negócio ou o principal fator que limita o resultado. Sustente a interpretação com valores e variações ao longo do parágrafo: em um documento completo, selecione em geral 4 a 7 evidências numéricas materiais, sem transformar essa referência em cota quando faltarem dados. Combine o resultado central com os números que explicam seus motores, compensações e principal limitação; não deixe a conclusão composta apenas de afirmações qualitativas nem repita todos os destaques. Formate de modo compacto, com a unidade e a base da comparação: "R$ 2,43 bilhões (-5,1% a/a)", "prêmios -19,0% a/a", "margem de 7,8% (-0,1 p.p.)" ou "captação de R$ 1,7 bilhão, ante saída de R$ 3,9 bilhões". Esses exemplos são somente de redação, nunca dados para copiar: use exclusivamente os números do documento da empresa e período analisados. Não misture números do trimestre com acumulados sem identificá-los. Use a moeda original e, em inglês, adapte separadores e abreviações ao idioma. Valores e variações devem integrar a explicação econômica, sem fórmulas, páginas ou lista de indicadores.

Dê peso proporcional aos fatos: distinga margem praticamente estável de deterioração relevante e explique efeitos de base, capital de giro e investimentos antes de julgar o caixa. Reconheça capacidade financeira quando comprovada, sem usá-la para apagar fraqueza operacional. Não force equilíbrio entre positivos e negativos nem termine com ressalvas genéricas sobre dados ausentes. Sustente a nota pelo desempenho e pelos riscos materiais, não por uma lista de indicadores não divulgados.

Diferencie sinais de maturação, contratos e guidance de receita ou lucro realizados, sem repetir essa advertência para cada iniciativa. Não invente metas, prazos, causalidade, vantagens competitivas ou expectativas de consenso. Retome o julgamento da reação de mercado em uma frase curta conforme as regras abaixo, sem usá-lo para alterar as notas. Use linguagem direta e proporcional, sem metáforas dramáticas, adjetivos promocionais ou recomendação de compra/venda. Na seção 6, imprima somente a nota geral e a classificação; toda justificativa deve estar na conclusão."""

QUARTERLY_FIELDS = {'revenue': 'Analise Receita Líquida, Carteira de Crédito ou Volume de Vendas. Discuta preço versus volume e '
            'desconstrua o crescimento pelo mix de negócios: valor, participação de cada segmento na '
            'receita, variação comparável e contribuição para o crescimento total. Inclua tabela Markdown '
            'quando os dados permitirem. Não substitua a participação dos segmentos na receita por uma '
            'divisão geográfica.',
 'margins': 'Analise EBITDA, Margem Financeira, Índice de Eficiência ou Resultado Operacional. Explique '
            'alavancagem operacional, diluição ou pressão de custos.',
 'capital_risk': 'Para bancos, analise qualidade do crédito, inadimplência acima de 90 dias, custo do '
                 'crédito e Basileia. Para empresas não financeiras, analise fluxo de caixa livre, Dívida '
                 'Líquida/EBITDA, perfil da dívida e despesas financeiras.',
 'net_income': 'Analise lucro líquido e ROE quando disponível. Identifique efeitos não recorrentes, marcação '
               'a mercado ou créditos tributários e conecte o lucro à eficiência descrita anteriormente.'}

SCORE_RUBRIC = """- 5 (Excelente): desempenho excepcional, amplamente sustentado por crescimento, margens e caixa realizados, sem deterioração material comprovada. A nota não exige provar que o resultado se repetirá ou que não existem riscos.
- 4 (Bom): execução positiva e criação de valor, com pressões ou ressalvas pontuais que não dominam o trimestre.
- 3 (Regular): resultado misto; ganhos e fraquezas relevantes se compensam ou a execução permanece sem melhora clara.
- 2 (Ruim): deterioração relevante em indicadores centrais, conversão de caixa, risco de crédito/alavancagem ou execução, sem evidência suficiente de que seja apenas temporária.
- 1 (Muito Ruim): deterioração disseminada, falha operacional grave ou risco material de liquidez/solvência."""

MARKET_REACTION_RULES = """Antes da Conclusão IA, inclua uma seção iniciada por **Reação do mercado:** / **Market reaction:**, com dois parágrafos curtos e até 170 palavras no total quando houver dados.
O sistema insere automaticamente, logo abaixo desse título, uma tabela com todas as janelas, datas, preços e variações do CONTEXTO DE MERCADO VERIFICADO. Não escreva tabela, lista nem a sequência completa de datas, preços e percentuais: o texto interpreta a tabela. Escreva o título sozinho em sua própria linha e comece os parágrafos na linha seguinte.
No primeiro parágrafo, interprete o desempenho ANTERIOR ao resultado nas janelas de preReleasePerformance: 5d (5 pregões), 3mo (3 meses), ytd (do fechamento do ano anterior até a véspera da divulgação) e 1y (1 ano). Todas terminam no último fechamento ANTERIOR à divulgação, nunca na data atual. Cite no máximo o percentual mais relevante para o argumento; se uma janela for null, não invente nem substitua por outro período. Julgue retrospectivamente se a valorização ou desvalorização anterior parece coerente ou exagerada à luz do resultado e das perspectivas divulgadas, com justificativa; não chame desempenho anterior de reação à notícia nem atribua todo o movimento de meses ao resultado.
No segundo parágrafo, se já existir firstSessionAfter, compare o fechamento do último pregão anterior à divulgação com o fechamento do primeiro pregão posterior. Use a variação calculada nextVsPreRelease; não confunda com a variação diária nextVsPrevious. Dia seguinte significa próximo pregão, incluindo fins de semana e feriados. Informe a data da divulgação e a variação nextVsPreRelease; os preços e as datas de cada pregão já estão na tabela. Considere também sinceRelease.changePercent, o acumulado desde o fechamento anterior à divulgação até o último fechamento disponível na data da análise, citando-o apenas se o julgamento depender dele. Se esse término for o mesmo primeiro pregão, trate-os como uma única variação. Identifique os números como variação de preço, sem afirmar retorno total com dividendos.
Com preços, datas e fundamentos disponíveis, dê obrigatoriamente um julgamento fundamentalista direto: **queda exagerada** / **excessive sell-off** (movimento pessimista exagerado), **alta exagerada** / **excessive rally** (movimento otimista exagerado) ou **reação justa** / **fair reaction** (movimento coerente). Justifique por que a direção e a intensidade parecem exageradas ou coerentes com pelo menos dois fatos materiais do resultado, considerando também seu efeito de longo prazo: guidance, demanda, contratos/backlog, adoção, vantagens competitivas, capex, financiamento, diluição e riscos de execução. Inclua o contraponto mais relevante. Não limite o julgamento ao lucro líquido ou ao FCL de um trimestre; considere itens não recorrentes e a maturação dos investimentos. Não trate capex como positivo automaticamente nem anúncios qualitativos como receita contratada; separe projeções de resultados realizados.
Quando a primeira reação e o acumulado posterior terminarem em dias diferentes, classifique os dois movimentos separadamente; eles podem ter direções e julgamentos diferentes. Não force a mesma classificação para uma queda inicial e uma recuperação posterior.
O horário exato da divulgação, consenso de analistas e benchmark NÃO são pré-requisitos para esse julgamento fundamentalista da janela definida. A ausência deles não justifica classificar como inconclusiva nem evitar o veredito. Se publicationTimeVerified for false, descreva a comparação como janela ao redor da divulgação, pois ela pode conter negociação anterior à notícia no próprio dia do release. Não invente surpresa contra consenso, causalidade exclusiva, valor justo da ação ou certeza sobre retornos futuros. O acumulado posterior pode refletir outras notícias; não o atribua integralmente ao resultado. Apresente a classificação como avaliação da IA baseada no resultado e nas perspectivas divulgadas, não como recomendação de compra/venda. Se postReleasePending for true, apresente o desempenho anterior e diga que a reação posterior ainda não pode ser julgada por falta de fechamento após a divulgação; não invente a reação de um pregão futuro ou de um candle ainda aberto. Se faltarem preços ou fundamentos essenciais, diga brevemente que não foi possível avaliar aquela janela, sem inventar um veredito.
Não mencione Twelve Data, brapi, Alpaca, nome do provedor, URL ou citação de fonte nessa seção ou na conclusão; a origem permanece nos dados internos. Retome o julgamento em uma frase na Conclusão IA, sem usar a oscilação da ação para modificar as notas operacionais. Quando a reação posterior estiver pendente, não afirme na conclusão que o mercado já reagiu ao resultado."""


METRIC_MENU_EN = 'Choose the metrics from how this company makes money; the examples below are a menu, not a checklist. Bring in any other operating metric management emphasizes, and never force or list metrics the call does not discuss. Typical examples: retail (same-store sales, stores opened/closed, ticket, digital share, mature vs. new stores); banks (NII, cost of risk, NPL, ROE, efficiency ratio, CET1); insurers (written premiums, loss ratio, combined ratio, solvency); software/internet (ARR, net retention, churn, RPO, users); industrials (volumes, price, utilization, backlog, orders); real estate developers (launches, net sales, cancellations, backlog margin); commodities (production, cash cost, realized price); utilities (tariffs, losses, regulatory asset base); healthcare (beneficiaries, medical loss ratio); airlines (RASK, CASK, load factor).'
METRIC_MENU_PT = 'Escolha as métricas conforme a forma como esta empresa ganha dinheiro; os exemplos abaixo são um cardápio, não uma lista obrigatória. Traga qualquer outra métrica operacional que a administração destacar e nunca force nem liste métricas que a call não discute. Exemplos típicos: varejo (vendas mesmas lojas, aberturas e fechamentos de lojas, ticket médio, participação do digital, lojas maduras versus novas); bancos (margem financeira, custo de crédito, inadimplência, ROE, índice de eficiência, Basileia/CET1); seguradoras (prêmios emitidos, sinistralidade, índice combinado, solvência); software e internet (ARR, retenção líquida, churn, RPO, usuários); indústria (volumes, preço, utilização da capacidade, backlog, pedidos); incorporadoras (lançamentos, vendas líquidas, distratos, margem a apropriar); commodities (produção, custo caixa, preço realizado); utilities (tarifas, perdas, base de ativos regulatória); saúde (beneficiários, sinistralidade); aéreas (RASK, CASK, taxa de ocupação).'


class PromptBuilder:
    @staticmethod
    def scoring_version():
        return hashlib.sha256((QUALITY_RULES + SCORE_RUBRIC + EDITORIAL_RULES + json.dumps(QUARTERLY_FIELDS)).encode()).hexdigest()[:12]

    def __init__(self):
        # Ajustando caminhos para a estrutura do backend
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.sector_map_path = os.path.join(base_dir, "data", "sector_map.json")
        self.patterns_path = os.path.join(base_dir, "data", "patterns.json")
        self.sectors = self._load_json(self.sector_map_path)
        self.patterns = self._load_json(self.patterns_path)

    def _load_json(self, path):
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def get_sector(self, ticker):
        for sector, tickers in self.sectors.items():
            if ticker.upper() in tickers:
                return sector
        return "geral"

    def build_call_prompt(self, empresa, periodo, locale="pt"):
        sector_rules = self.sector_rules(empresa)
        market_rules = MARKET_REACTION_RULES.replace("Conclusão IA", "Conclusão da IA")
        if locale == "en":
            return f"""Analyze {empresa}'s {periodo} earnings call as a senior company analyst. Write in English and use only the supplied transcript. Write 1,000–3,000 words, scaled to how much material the call contains; go below 1,000 only when the source is limited, never pad with repetition. Never invent numbers or past-call comparisons. Clearly distinguish reported facts from AI interpretation. Attribute relevant statements to speakers and use short quotes only when useful. Assess tone from management's words and answers only, never from voice, emotion, or body language. An unanswered question means the transcript lacks an answer; do not claim concealment. Compare guidance with prior guidance only when the transcript supports it, and call it raised, maintained, or lowered only with a sourced comparison. Use Markdown **bold** for every section title and generously, for easy scanning, on the words a reader must not miss: figures, percentages, guidance, dates, company and segment names, management decisions and targets, risks, tone labels, and the key short phrase of each bullet or paragraph (aim for two to four bolded spans per paragraph); do not bold whole sentences or paragraphs. Do not write filler sentences that only say the call or transcript did not quantify, detail or disclose something (for example the cost impact of a plan or the price/volume/mix split of a sales change); mention a gap only when it changes the investment reading, and then in at most one short clause.

For each material statement with a verified elapsed timestamp in the supplied transcript, append [mm:ss] or [hh:mm:ss] immediately after that information, including short supporting quotes in the conclusion. Keep the source timestamp precision; do not imply the same timestamp supports other statements in the paragraph. Use only timestamps shown in the source or verified synchronization. Never estimate from text position, invent timing, or confuse clock time with elapsed recording time. When timing is unavailable, omit the marker without adding a disclaimer or a separate timestamp section.

{METRIC_MENU_EN}
{sector_rules}

Use exactly these sections, in this order:
**1. What explains the results** — one bullet per material driver (usually three to six). State the key driver, why it matters, and a bounded AI reading. Cover material revenue, profit, margin, cash, segment and operating-metric changes.
**2. Figures and metrics from the call** — when management cites at least three comparable figures, a Markdown table with the columns Metric | Value | Comparison | Management comment, using only figures said in the call with their stated comparison basis (y/y, q/q, YTD). Pick the rows from the metric menu above. Without enough figures, write one sentence instead of a table.
**3. Capital allocation** — capex, store or capacity expansion, M&A, dividends and buybacks, debt and leverage, and the return or payback management attributes to them. Separate commitments from intentions; say in one sentence when the call does not discuss it.
**4. Guidance, projections, clues, conditions, and uncertainties** — distinguish formal guidance and its assumptions from qualitative clues. Include material forward demand, orders, capacity, capex, pricing and competition. Note changes in priorities, message or guidance versus the prior quarter only when the transcript itself states the comparison.
**5. Risks, dependencies, and evasive points** — material risks and external dependencies management cites (supply, rates, regulation, competition, labor, FX), and questions answered vaguely or topics left unaddressed, stating what remains unknown without claiming concealment.
**6. Q&A** — every material question and answer or unresolved issue, grouped by theme, with the analyst's concern and the substance of management's answer. Explain what information is missing when management does not answer.
**7. Key metrics to follow in the next results** — a Markdown table with 3 to 8 rows and exactly these columns: Metric | Current baseline | What management said | Type | Horizon | How to check next quarter. Each row is a commitment, target, expectation or risk management stated in the call that the next results can confirm or refute. Current baseline is the figure for this quarter as said in the call (or "not stated"); What management said is a short paraphrase or quote with its timestamp when available; Type is formal guidance, target, qualitative expectation, or risk to monitor; Horizon is the stated period (next quarter, FY2026, 2027, until 2030) or "not stated"; How to check next quarter names the figure or event that would show management was right or wrong. Never invent targets or numbers: write "not quantified" when management gave none. Order rows by materiality.
**Market reaction:** — write this label alone on its own line, without a number, exactly as shown, right before the conclusion; follow the market-reaction rules below. The system inserts the price table under it.
**8. AI Conclusion** — about 150–250 words; begin with “Predominant tone:” and choose optimistic, confident, cautious, defensive, mixed, or inconclusive. Give up to two brief textual examples, describe whether confidence is clear or conditional, and note a prepared-remarks/Q&A difference only if material. End with the main business message and the single most important item from section 7, without repeating the table.

MARKET REACTION RULES (write in English and keep the English label **Market reaction:**):
{market_rules}"""

        return f"""Analise a earnings call de {empresa} referente a {periodo} como analista sênior da empresa. Escreva em português e use apenas a transcrição fornecida. Escreva entre 1.000 e 3.000 palavras, proporcional ao conteúdo da call; fique abaixo de 1.000 apenas quando a fonte for limitada, sem preencher espaço com repetições. Nunca invente números nem comparações com calls anteriores. Separe claramente fatos reportados de interpretação da IA. Identifique falas relevantes pelo nome do interlocutor e use citações curtas apenas quando forem úteis. Avalie o tom somente pelas palavras e respostas da administração, nunca pela voz, emoção ou linguagem corporal. Uma pergunta sem resposta indica que a transcrição não traz a resposta; não alegue ocultação. Compare o guidance com o anterior somente quando houver suporte na transcrição, e classifique-o como elevado, mantido ou reduzido apenas com comparação citada. Use Markdown **negrito** em todos os títulos de seção e, de forma generosa para facilitar a leitura, nas palavras que o leitor não pode perder: números, percentuais, guidance, datas, nomes de empresas e segmentos, decisões e metas da gestão, riscos, rótulos de tom e a frase-chave curta de cada bullet ou parágrafo (mire em dois a quatro trechos em negrito por parágrafo); não coloque frases ou parágrafos inteiros em negrito. Não escreva frases de enchimento que apenas digam que a call ou a transcrição não quantificou, detalhou ou divulgou algo (por exemplo o impacto de custo de um plano ou a divisão entre preço, volume e mix nas vendas); mencione uma lacuna só quando ela mudar a leitura do investidor, e então em no máximo uma oração curta.

Para cada informação material com tempo decorrido verificado na transcrição fornecida, acrescente [mm:ss] ou [hh:mm:ss] imediatamente após essa informação, inclusive nas citações curtas que fundamentam a conclusão. Preserve a precisão da minutagem da fonte; não sugira que a mesma marcação sustenta outras informações do parágrafo. Use apenas timestamps presentes na fonte ou em sincronização verificada. Nunca estime pela posição do texto, invente minutagens ou confunda horário do dia com tempo decorrido da gravação. Quando não houver minutagem, omita a marcação sem acrescentar um aviso nem uma seção separada de timestamps.

{METRIC_MENU_PT}
{sector_rules}

Use exatamente estas seções, nesta ordem:
**1. O que explica os resultados** — um bullet por fator material (normalmente três a seis). Indique o principal fator, por que importa e uma leitura da IA com limites claros. Cubra mudanças materiais em receita, lucro, margem, caixa, segmentos e métricas operacionais.
**2. Números e indicadores citados na call** — quando a administração citar pelo menos três números comparáveis, uma tabela Markdown com as colunas Indicador | Valor | Comparação | Comentário da gestão, usando apenas números ditos na call com a base de comparação informada (a/a, t/t, acumulado). Escolha as linhas pelo cardápio de métricas acima. Sem números suficientes, escreva uma frase em vez da tabela.
**3. Alocação de capital** — capex, expansão de lojas ou capacidade, M&A, dividendos e recompras, dívida e alavancagem, e o retorno ou payback que a administração atribui a eles. Separe compromissos de intenções; diga em uma frase quando a call não tratar do tema.
**4. Guidance, projeções, sinais, condições e incertezas** — diferencie guidance formal e suas premissas de sinais qualitativos. Inclua informações materiais sobre demanda futura, pedidos, capacidade, capex, preços e concorrência. Aponte mudanças de prioridades, discurso ou guidance em relação ao trimestre anterior somente quando a própria transcrição trouxer a comparação.
**5. Riscos, dependências e pontos evasivos** — riscos materiais e dependências externas citados pela administração (oferta, juros, regulação, concorrência, mão de obra, câmbio) e perguntas respondidas de forma vaga ou temas não abordados, dizendo o que segue desconhecido sem alegar ocultação.
**6. Perguntas e respostas** — todas as perguntas e respostas materiais ou questões não resolvidas, agrupadas por tema, com a preocupação do analista e a substância da resposta da administração. Explique qual informação falta quando a administração não responder.
**7. Métricas para acompanhar nos próximos resultados** — uma tabela Markdown com 3 a 8 linhas e exatamente estas colunas: Indicador | Base atual | O que a gestão disse | Tipo | Horizonte | Como conferir no próximo trimestre. Cada linha é um compromisso, meta, expectativa ou risco citado na call que os próximos resultados podem confirmar ou desmentir. Base atual é o número deste trimestre dito na call (ou "não informado"); O que a gestão disse é uma paráfrase curta ou citação, com minutagem quando houver; Tipo é guidance formal, meta, expectativa qualitativa ou risco a monitorar; Horizonte é o prazo citado (próximo trimestre, 2026, 2027, até 2030) ou "não informado"; Como conferir no próximo trimestre indica o número ou evento que mostrará se a gestão acertou ou errou. Nunca invente metas nem números: escreva "não quantificado" quando a gestão não os der. Ordene as linhas por relevância.
**Reação do mercado:** — escreva este rótulo sozinho em sua própria linha, sem número, exatamente assim, logo antes da conclusão; siga as regras de reação do mercado abaixo. O sistema insere a tabela de preços logo abaixo dele.
**8. Conclusão da IA** — cerca de 150–250 palavras; comece com “Tom predominante:” e escolha otimista, confiante, cauteloso, defensivo, misto ou inconclusivo. Apresente até duas evidências textuais breves e diga se a confiança da administração é clara ou condicional. Compare falas preparadas e Q&A somente se houver diferença material. Termine com a principal mensagem sobre o negócio e o item mais importante da seção 7, sem repetir a tabela.

REGRAS DA REAÇÃO DO MERCADO:
{market_rules}"""

    def sector_rules(self, ticker):
        sector = self.get_sector(ticker)
        # Regras complementares por setor.
        sector_rules = ""
        if sector == "tecnologia_telecom":
            sector_rules = "- OBRIGATÓRIO: Análise detalhada da Rule of 40 (Crescimento + Margem Operacional).\n- Avaliação de métricas de recorrência e retenção (Churn)."
        elif sector == "industrial_logistica":
            sector_rules = "- OBRIGATÓRIO: Avaliação de Backlog e eficiência do Ciclo Financeiro.\n- Análise da conversão de EBITDA em Fluxo de Caixa Livre."
        elif sector == "financeiro":
            sector_rules = "- OBRIGATÓRIO: Análise de NPL (Inadimplência), Índice de Basileia e Eficiência Bancária."
        elif sector == "utilidades":
            sector_rules = "- OBRIGATÓRIO: Avaliação da relação Dívida Líquida/EBITDA e previsibilidade regulatória."

        return sector_rules

    def company_extraction_rules(self, ticker):
        fields = "\n".join(f"{key}: {value}" for key, value in QUARTERLY_FIELDS.items())
        return f"""Collect the source inputs needed for these shared quarterly/full-report fields:
{fields}
SECTOR: {self.get_sector(ticker)}
{self.sector_rules(ticker)}
Extract only disclosed facts, comparisons and source quotes. Do not write paragraphs, assess quality,
assign scores, apply weighting formulas or produce editorial tables. Preserve reported versus guidance,
organic versus acquired growth, recurring versus nonrecurring effects, cash costs and dilution.
If a metric is not disclosed, record a concise gap rather than inventing it."""

    def company_field_rules(self, ticker, locale="pt"):
        quality = QUALITY_RULES.replace("Em cada seção 1 a 4", "Nos campos de receita, margens, capital/risco e lucro")
        quality = quality.replace("evidências do release", "evidências dos documentos fornecidos")
        number_style = ("Use the original currency and scale in prose, with up to two decimal places; never convert currencies."
                        if locale == "en" else "Use a moeda original, com até duas casas decimais e unidades legíveis; não converta moedas.")
        fields = "\n".join(f"{key}: {value}" for key, value in QUARTERLY_FIELDS.items())
        return f"""SHARED QUARTERLY ANALYSIS METHODOLOGY — applicable overlapping fields only.
Output prose in {'English' if locale == 'en' else 'Portuguese'}, even when methodology instructions are in Portuguese.
Apply these rules to financials, business/segments, capital allocation, risks, outlook and verdict.
Keep company-wide, multi-year coverage; do not limit the full report to a selected quarter.
Use comparable disclosed annual/quarterly periods and seasonality; do not mix their time horizons.
Structured financial tables/charts remain in the existing JSON fields, not new Markdown/HTML chart sections.
Only apply sector metrics when disclosed and appropriate to the business; never invent a missing ratio.
Category scores retain the full report's existing factors and server aggregation; do not import the quarterly
40/25/20/15 overall-score formula, final-quarter rating labels, or the numbered quarterly output structure.
{quality}
OVERLAPPING FIELD INSTRUCTIONS:
{fields}
SECTOR: {self.get_sector(ticker)}
{self.sector_rules(ticker)}
{EDITORIAL_RULES.format(number_style=number_style)}
QUALITATIVE CATEGORY RATING SCALE:
{SCORE_RUBRIC.replace("trimestre", "período analisado")}
Explain structural growth, competitive durability, cash conversion and capital allocation with disclosed evidence.
Do not punish M&A, SBC or growth investment automatically: weigh cash costs, dilution, recurring effects and execution.
Separate quantified backlog/contracts/guidance from recognized revenue/profit. Do not reward vague announcements.
Keep scores stable when the facts and analytical horizon are essentially unchanged. Avoid double counting.
For outlook/verdict, connect long-term drivers, segment mix, investment, cash, balance-sheet risks and watchpoints.
Use concise paragraphs beginning with a specific **bold insight**. Distinguish facts, calculations and AI judgment.
Within these overlapping fields, do not add a buy/sell or cheap/expensive claim; valuation remains a separate agent.
For full reports, the existing structured JSON fields take precedence over the quarterly Markdown-table format:
put revenue composition in breakdowns, numeric highlights in metrics and annual comparisons in financial_history.
Keep prose values readable, but preserve full currency units in numeric JSON fields. Cite the existing source IDs;
include a page/table reference only when actually identifiable, never invent one.
"""

    def build_prompt(self, ticker, pdf_text, locale="pt", periodo=None):
        sector = self.get_sector(ticker)
        # Prose-only overrides here keep QUALITY_RULES (and the scoring versions hashed from it) unchanged.
        quality_rules = QUALITY_RULES.replace(' e mostre a conta ou os valores usados', ' internamente, sem exibir fórmulas ou memória de cálculo').replace(
            'outra métrica necessária, diga explicitamente o que não é possível concluir.',
            'outra métrica, não escreva sobre a lacuna: o tema simplesmente não aparece.')

        sector_rules = self.sector_rules(ticker)

        english = locale == "en"
        language_instruction = (
            "OUTPUT LANGUAGE: English. Write every part of the analysis in clear, idiomatic English, including the introduction, section headings, score labels, classification, conclusion, and all prose. Keep the machine-readable labels exactly as specified in the English output template below. Do not mix Portuguese into the analysis.\n\n"
            if english else "IDIOMA DA RESPOSTA: português brasileiro. Escreva toda a análise, incluindo introdução, títulos, notas, classificação e conclusão, em português brasileiro, mesmo que o documento esteja em inglês. Preserve nomes próprios, siglas e dados financeiros. Não misture inglês no texto.\n\n"
        )
        section_labels = [
            "Section 1: Operating Performance and Top Line",
            "Section 2: Profitability and Margins",
            "Section 3: Capital Structure and Risk Management",
            "Section 4: Net Income Summary",
            "Section 5: Strategic Conclusion and Outlook",
            "Section 6: Final Rating",
        ] if english else [
            "Seção 1: Evolução Operacional e Top Line",
            "Seção 2: Rentabilidade e Margens",
            "Seção 3: Estrutura de Capital e Gestão de Risco",
            "Seção 4: Sumário Executivo do Lucro Líquido",
            "Seção 5: Conclusão Estratégica e Outlook",
            "Seção 6: Nota Final",
        ]
        score_labels = [f"Section Score {i}: X/5" for i in range(1, 5)] if english else [f"Nota Seção {i}: X/5" for i in range(1, 5)]
        overall_label = "Overall Score: X/5" if english else "Nota Geral: X/5"
        classification_label = "Quarter Classification: Excellent, Good, Fair, Poor, or Very Poor" if english else "Classificação do Trimestre: Excelente, Bom, Regular, Ruim ou Muito Ruim"
        section_rule = "Use the exact section and score labels shown in the required structure below." if english else "MANTENHA AS ETIQUETAS 'Seção 1:', 'Seção 2:', 'Seção 3:', 'Seção 4:', 'Seção 5:' e 'Seção 6:' EXATAMENTE ASSIM."
        data_heading = "DATA FOR ANALYSIS:" if english else "DADOS PARA ANÁLISE:"
        number_style = ('Use the source currency and units as reported, with up to two decimal places (e.g., "$11.87 billion", "a 13.1% increase", "a 0.6 percentage-point expansion"). Every value shows its currency and scale, and every change makes its direction explicit with a sign (+62%, −1.2 p.p.) or a clear verb (rose, fell). Do not convert currencies.'
                        if english else 'Escreva valores por extenso com até duas casas decimais, como "R$ 11,87 bilhões", "aumento de 13,1%" e "expansão de 0,6 p.p.", sempre com vírgula decimal e com moeda e escala visíveis. Toda variação deixa a direção explícita, com sinal (+62%, −1,2 p.p.) ou verbo claro (subiu, caiu). Não use LaTeX.')

        editorial_rules = EDITORIAL_RULES.format(number_style=number_style)
        prompt = f"""
{language_instruction}
ATUE COMO UM ANALISTA SÊNIOR DE EQUITY RESEARCH.
Sua missão é realizar uma análise fundamentalista profunda da empresa {ticker.upper()}.
Período solicitado: {periodo or 'identifique no documento'}.

REGRAS CRÍTICAS:
1. USE APENAS OS DADOS FORNECIDOS ABAIXO. Se os dados forem insuficientes, diga 'Dados insuficientes' em vez de inventar números ou empresas.
2. NUNCA USE 'Empresa Fictícia S.A.' ou dados de exemplo.
3. {section_rule}
4. Confirme o período do documento antes de analisar. Se divergir do período solicitado, destaque a divergência; não misture trimestres nem apresente dados de outro período como se fossem do solicitado.
5. Diferencie fatos divulgados, cálculos derivados e interpretação. Informe períodos, unidades e bases comparáveis, mas não imprima páginas, números de tabelas, fórmulas, divisões ou memória de cálculo. Faça a conferência internamente; apresente o valor e a variação prontos para leitura.
6. Se uma categoria não tiver evidência suficiente mesmo após consultar os anexos fornecidos, escreva sua etiqueta de nota seguida de N/A. Não atribua 3/5 ou outra nota neutra por falta de dados. As demais categorias continuam avaliáveis. Fundamente a nota geral somente nas dimensões com evidência, redistribuindo seus pesos; se não houver base global suficiente, use N/A também na nota geral.

{quality_rules}

{QUARTERLY_READING_RULES}

CRITÉRIOS DAS NOTAS:
Avalie a qualidade do resultado trimestral e sua contribuição para o negócio, não a atratividade da ação nem sua cotação. Use sempre a mesma régua entre novas análises da mesma empresa. Para a nota geral, atribua internamente notas de 1 a 5 a quatro dimensões e calcule: 40% capacidade estrutural de crescimento e durabilidade competitiva (tendência de demanda, share, backlog, contratos, parcerias e guidance com evidência), 25% execução operacional realizada no trimestre e no ciclo recente, 20% rentabilidade e conversão em caixa (considerando investimentos de crescimento e itens não recorrentes), e 15% balanço, diluição e riscos de execução/concentração. Arredonde a média ponderada para o inteiro mais próximo e explique os fatores que a puxam para cima ou para baixo; não conte o mesmo fato duas vezes. Leading indicators divulgados pela empresa podem sustentar nota mais alta antes de aparecerem na DRE, desde que sejam concretos, quantificados e plausíveis; identifique-os como prospectivos e não os contabilize como receita ou lucro já realizados. Um lucro líquido pressionado por aquisições, SBC ou custos extraordinários não deve, isoladamente, sobrepor uma trajetória operacional de longo prazo robusta, mas seus efeitos de caixa, diluição, contingências e execução devem reduzir a nota na proporção do risco. Não premie anúncios vagos, pipeline não contratado ou guidance sem base verificável. Compare períodos e considere sazonalidade:
{SCORE_RUBRIC}
A nota geral avalia a qualidade do resultado e da execução demonstrados pelo trimestre, sem exigir certeza sobre a resiliência em um ciclo completo. Na dimensão estrutural, considere a força comprovada e a amplitude da demanda; backlog, participação de mercado e concentração não divulgados não são falhas nem justificam desconto automático. Avalie guidance como perspectiva, não como resultado realizado. Na dimensão de riscos, reduza a nota proporcionalmente a deteriorações comprovadas e materialmente relevantes; riscos cíclicos possíveis, capex de expansão, crescimento de recebíveis ou SBC não são, por si sós, prova de deterioração. Não duplique a penalização de um mesmo risco entre dimensões. Uma nota 5 reconhece um resultado excepcional e não garante sua repetição nem elimina a necessidade de monitorar riscos. Se o release não permitir fundamentar uma dimensão, não invente sua nota: redistribua proporcionalmente seu peso entre as dimensões efetivamente avaliáveis, sem comentar a lacuna no texto; se a evidência for insuficiente para um julgamento global, não invente uma nota.

CALIBRAÇÃO ILUSTRATIVA, NÃO USE COMO DADO DO DOCUMENTO: crescimento anual acima de 160% em todas as unidades, margem e geração de caixa excepcionais, posição de caixa líquida e guidance quantitativo forte podem justificar dimensões 5, 5, 5 e 4, respectivamente, resultando em 4,85 arredondado para 5/5. Riscos de ciclo, investimentos, recebíveis e diluição devem ser discutidos, mas não reduzem automaticamente o resultado a 4/5 sem evidência de impacto material. Não atribua 5 por empresa ou exemplo: aplique a régua aos fatos verificáveis do trimestre analisado.

A nota final deve refletir o conjunto ponderado, não ser automaticamente alta por crescimento de receita nem cair apenas por um trimestre fraco de lucro contábil. Explique em termos concretos os fatores que sustentam a nota e os riscos materiais. Mantenha a mesma nota quando os fatos e o horizonte analisado forem essencialmente os mesmos; não varie a nota por diferenças de redação.

REGRAS SETORIAIS PARA {sector.upper()}:
{sector_rules}

{editorial_rules}

ESTRUTURA OBRIGATÓRIA (USE OS NOMES DAS SEÇÕES ABAIXO):
Comece exatamente com <!-- compact-quarterly -->. As etiquetas de seção e notas abaixo servem à extração de dados e serão removidas da apresentação. Não escreva introdução, tabelas, listas ou títulos adicionais. Esta regra específica prevalece sobre sugestões gerais de tabelas ou bullets.
O texto público deve ter 4 a 6 parágrafos de destaques, de aproximadamente 60–90 palavras cada, seguidos de uma única Conclusão IA e da nota final. Abra cada destaque com uma frase em negrito contendo indicador, valor e comparação; complete o mesmo parágrafo com as causas e a interpretação, sem subtítulos. Distribua os destaques entre atividade/receita, margens/resultado operacional, financeiro/lucro, caixa e dívida, conforme a relevância e os dados do negócio. Preserve as quatro etiquetas de notas, mesmo quando um destaque complementar tratar de resultado financeiro ou caixa.

{section_labels[0]}
Escreva um parágrafo sobre atividade e receita, usando os indicadores adequados ao negócio. Explique crescimento, mix e comparação sem construir tabela nem demonstrar contas.
{score_labels[0]}

{section_labels[1]}
Escreva um parágrafo sobre resultado operacional e margens. Explique os fatores que se compensaram. Se o EBITDA ou a margem ajustados forem divulgados e diferirem materialmente do reportado, mostre os dois e os principais itens do ajuste. Se material, acrescente um parágrafo próprio sobre resultado financeiro, antes de seguir.
{score_labels[1]}

{section_labels[3]}
Escreva um parágrafo sobre lucro, separando reportado e ajustado (non-GAAP) com os valores de cada um e os principais itens da conciliação quando o ajuste for relevante, e explicando efeitos materiais. Não repita a análise das margens ou todas as contas anteriores.
{score_labels[3]}

{section_labels[2]}
Quando divulgados e materiais, escreva um parágrafo próprio sobre fluxo de caixa operacional e livre (na definição da empresa), com valores e comparação com o mesmo trimestre do ano anterior, e outro sobre dívida e alavancagem. Não deixe a queda ou expansão relevante do caixa apenas implícita na conclusão. Caixa operacional abaixo do lucro não é negativo por si só: explique a diferença pelos componentes (capital de giro em fase de crescimento, ganhos sem efeito caixa, impostos) antes de qualquer juízo. Explique capital de giro e investimentos e indique claramente quais componentes são somados ou abatidos da dívida ajustada. Para instituições financeiras, use capital/solvência e os indicadores adequados ao negócio.
{score_labels[2]}

{section_labels[4]}
{QUARTERLY_CONCLUSION_RULES}

FORMATO FINAL ESPECÍFICO: não escreva parágrafo estratégico adicional. Depois dos destaques e da reação de mercado, escreva somente um parágrafo de Conclusão IA com 150–190 palavras, no máximo 190; use menos se a fonte for limitada. Não inclua páginas, tabelas de origem ou fórmulas em nenhuma parte. O parágrafo deve interpretar o conjunto, sem recapitular todos os indicadores. Termine pela principal condição ou limitação material da evolução do negócio; não acrescente ressalvas genéricas. Esta orientação de tamanho prevalece sobre os limites anteriores.

{MARKET_REACTION_RULES}

{section_labels[5]}
{overall_label}
{classification_label} (corresponding to the final score)

{data_heading}
Se houver um documento anexado, use-o como fonte primária. Caso contrário, use o texto abaixo:
{pdf_text[:40000]}
"""
        return prompt
