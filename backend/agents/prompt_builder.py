import json
import os
import hashlib

QUALITY_RULES = """FILTROS DE QUALIDADE (METODOLOGIA BYHOLDER):
- Foco em alocação de capital e geração de valor.
- Analise SBC (Stock Based Compensation) e vantagens competitivas quando houver evidência no documento.
- Em cada seção 1 a 4, desenvolva a análise em parágrafos: dado atual e comparação com período equivalente do ano anterior ou trimestre anterior quando disponíveis; principais causas da mudança; consequência para qualidade do resultado e risco. Calcule variações apenas com bases comparáveis e mostre a conta ou os valores usados.
- Abra cada bloco analítico com uma frase de destaque em negrito que traga a métrica, o valor do período e a comparação mais útil. Em seguida, explique os fatores que moveram o resultado, a qualidade/recorrência desse movimento e sua implicação. Não repita o mesmo número sem acrescentar interpretação.
- Vá além de adjetivos como 'forte' e 'sólido': explique o que melhorou, o que piorou e se o movimento parece recorrente ou pontual. Considere segmentos, preço/volume, custos, margens, caixa, capital de giro e endividamento apenas quando o documento trouxer dados.
- Nunca escreva frases sobre o que o release ou documento não informa, não traz, não detalha ou não permite avaliar (ex.: "o release não apresenta fluxo de caixa", "não é possível concluir", "the release does not provide"). Simplesmente omita a métrica ausente ou que não se aplica ao negócio (por exemplo, fluxo de caixa de um banco) e analise o que foi divulgado. Ausência de dado não é evidência negativa, nunca reduz a nota e não se inventa dado. Só delimite uma lacuna se ela impedir a nota de uma dimensão inteira (use N/A).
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
- Em cada bloco das seções 1 a 4, encadeie número atual e comparação útil, causa documentada e consequência para o negócio. Explique como preço, volume, mix, despesas, segmentos e resultado financeiro se compensaram. Não transforme uma sequência de indicadores em diagnóstico sem estabelecer essas relações. Atribua explicações da administração quando relevante; se a conexão for inferência da IA, deixe isso claro e não apresente hipótese como causa comprovada.
- Preserve período, base contábil, perímetro e denominador: trimestre, acumulado ou LTM; gerencial ou IFRS; reportado ou ajustado; receita bruta ou líquida. Explique diferenças materiais entre essas bases e não confunda mudança de apresentação com crescimento econômico. Identifique a data da divulgação, sem usar a data da reunião de resultados, do encerramento fiscal ou da cotação de referência como substituta.
- Investigue a composição antes de julgar: margem estável pode esconder ganhos absorvidos por despesas; queda de caixa pode refletir capital de giro, comparação excepcional ou investimentos; melhora de lucro pode vir do financeiro ou de efeitos pontuais. Explique essas relações somente com evidência e preserve pressões materiais mesmo quando houver uma explicação estratégica. Em caixa e dívida, diferencie disponibilidade bruta, dívida líquida e definições ajustadas, inclusive recebíveis descontados, arrendamentos e créditos de desinvestimentos quando divulgados.
- Use indicadores próprios do ciclo quando divulgados: vendas nas mesmas lojas e maturação no varejo; vendas, distratos, obras e margem a apropriar em incorporação; safra, entregas e recebimentos no agro; locação e renovação/venda de ativos em locadoras; prêmios, sinistralidade e solvência em seguros. Explique sua relação econômica sem presumir que sazonalidade ou expansão eliminam risco.
- Medidas ajustadas/não-GAAP: quando o documento divulgar lucro, EBITDA, margem ou fluxo de caixa ajustados (non-GAAP, recorrente, ex-itens) e a diferença para o número reportado for relevante para a leitura do resultado, traga os dois valores, cada um com sua comparação anual, nomeie a medida como a empresa a nomeia e cite os principais itens da conciliação com seus valores quando divulgados (por exemplo SBC, amortização de intangíveis adquiridos, reestruturação, impairment, efeitos cambiais, contingências ou ganhos e perdas pontuais). Diga se os ajustes parecem recorrentes ou pontuais e se o ajustado melhora ou piora a narrativa do reportado. Não trate o ajustado como superior ao reportado nem o use sozinho para sustentar a nota: itens chamados de não recorrentes que se repetem a cada trimestre e o SBC contínuo são custos reais. Use somente a conciliação do documento; não crie ajustes próprios nem estime medidas não divulgadas. Quando o ajuste for pequeno ou o documento não trouxer medida ajustada, não mencione o tema.
- Materialidade governa as ressalvas: não enumere dados ausentes nem acrescente um aviso genérico ao fim de cada parágrafo. Cite uma lacuna apenas quando impedir uma conclusão relevante ou a atribuição de uma nota, delimitando o que não se pode concluir. Falta de TIR numérica, SBC, payback ou rentabilidade isolada de uma iniciativa não é, por si só, contraponto ao desempenho observado. Não use ausência de informação como motivo para reduzir nota; use N/A quando uma dimensão inteira não puder ser avaliada.
- Tabelas são condicionadas à existência de dados comparáveis úteis, mesmo quando as instruções gerais sugerirem uma tabela. Não crie tabelas repletas de 'não divulgado', não misture receita, prêmios, reservas e lucro como se fossem participações na mesma receita e não repita números sem função explicativa."""

QUARTERLY_CONCLUSION_RULES = """Produza uma síntese econômica integrada e compacta, em vez de uma segunda passagem por todas as seções. Antes da reação de mercado, use no máximo um parágrafo curto de 60–100 palavras se houver um mecanismo importante que exija explicação adicional; caso contrário, vá diretamente à reação de mercado. Não crie blocos separados para expansão, digital, investimentos, balanço e riscos apenas para preencher tópicos.

Depois do parágrafo de reação do mercado exigido abaixo, encerre com um único parágrafo iniciado por "Conclusão IA:" / "AI Conclusion:", com 150–190 palavras, ou menos quando a fonte for limitada. Só o rótulo deve ficar em negrito. Abra com um veredito direto (ex.: "entregou um resultado excelente/bom/regular/ruim no trimestre") e identifique a mensagem central; quando a nota não for 5 ou 1, explique em uma frase o que a impede de ser mais alta ou mais baixa, apoiada em um fato medido no trimestre. Diga o que o trimestre revelou sobre o negócio além da variação do lucro. Construa uma cadeia de raciocínio: principal motor operacional; como outros fatores absorveram, reforçaram ou compensaram esse motor; impacto na rentabilidade e no caixa; implicação para a execução futura. Sustente a interpretação com valores e variações ao longo do parágrafo: em um documento completo, selecione em geral 4 a 7 evidências numéricas materiais, sem transformar essa referência em cota quando faltarem dados. Combine o resultado central com os números que explicam seus motores, compensações e principal limitação; não deixe a conclusão composta apenas de afirmações qualitativas nem repita todos os destaques. Formate de modo compacto, com a unidade e a base da comparação: "R$ 2,43 bilhões (-5,1% a/a)", "prêmios -19,0% a/a", "margem de 7,8% (-0,1 p.p.)" ou "captação de R$ 1,7 bilhão, ante saída de R$ 3,9 bilhões". Esses exemplos são somente de redação, nunca dados para copiar: use exclusivamente os números do documento da empresa e período analisados. Não misture números do trimestre com acumulados sem identificá-los. Use a moeda original e, em inglês, adapte separadores e abreviações ao idioma. Valores e variações devem integrar a explicação econômica, sem fórmulas, páginas ou lista de indicadores.

Dê peso proporcional aos fatos: distinga margem praticamente estável de deterioração relevante e explique efeitos de base, capital de giro e investimentos antes de julgar o caixa. Reconheça capacidade financeira quando comprovada, sem usá-la para apagar fraqueza operacional. Não force equilíbrio entre positivos e negativos nem termine com ressalvas genéricas sobre dados ausentes. Sustente a nota pelo desempenho e pelos riscos materiais, não por uma lista de indicadores não divulgados.

Feche com a condição que mais importa para a evolução do negócio ou o principal fator que limita o resultado, quando houver evidência para isso. Diferencie sinais de maturação, contratos e guidance de receita ou lucro realizados, sem repetir essa advertência para cada iniciativa. Não invente metas, prazos, causalidade, vantagens competitivas ou expectativas de consenso. Retome o julgamento da reação de mercado em uma frase curta conforme as regras abaixo, sem usá-lo para alterar as notas. Use linguagem direta e proporcional, sem metáforas dramáticas, adjetivos promocionais ou recomendação de compra/venda. Na seção 6, imprima somente a nota geral e a classificação; toda justificativa deve estar na conclusão."""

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

SCORE_RUBRIC = """- 5 (Excelente): resultado muito acima do normal, com crescimento de receita e lucro/EBITDA claramente fortes (aceleração, expansão de margem ou ROE elevado e crescente), caixa e balanço sólidos e nenhuma deterioração material medida no trimestre. O 5 não exige aceleração nem crescimento extremo: em empresas maduras e de alta rentabilidade, crescimento consistente de receita, resultado operacional/EBITDA e lucro, com margem ou ROE estáveis ou melhores e qualidade de crédito ou alavancagem sob controle, já é 5. Ressalvas estruturais permanentes (SBC contínuo, dívida estável ou em queda, concentração em um motor de crescimento, risco de ciclo, guidance como projeção) não rebaixam um 5. A nota não exige provar que o resultado se repetirá.
- 4 (Bom): execução positiva e criação de valor, mas com uma pressão material medida no trimestre (margem em queda, caixa ou lucro abaixo do crescimento da receita, alavancagem em alta) ou crescimento apenas moderado. Oscilações pequenas (poucos décimos de ponto percentual em inadimplência, ROE ou margem, ou variação trimestre contra trimestre típica de sazonalidade) não são pressão material: julgue sobretudo pela comparação anual.
- 3 (Regular): resultado misto; ganhos e fraquezas relevantes se compensam ou a execução permanece sem melhora clara.
- 2 (Ruim): deterioração relevante em indicadores centrais, conversão de caixa, risco de crédito/alavancagem ou execução, sem evidência suficiente de que seja apenas temporária.
- 1 (Muito Ruim): lucro, receita ou margens em queda forte, deterioração de crédito (inadimplência, custo do crédito ou provisões em alta, ROE em queda acentuada), guidance reduzido, falha operacional grave ou risco material de liquidez/solvência. Use 1 sem hesitar quando a deterioração for disseminada, mesmo que a empresa siga lucrativa."""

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
        market_rules = MARKET_REACTION_RULES.replace("Conclusão IA", "Conclusão da IA").replace("diluição e riscos de execução", "diluição e execução")
        if locale == "en":
            return f"""Analyze {empresa}'s {periodo} earnings call as a senior analyst writing for an individual investor who follows the company but did not listen to the call. Write in English. Write 900–2,000 words, scaled to how much material there is; never pad.

SOURCES. You receive, when available: the earnings release for this quarter, the previous quarter's release (with the guidance it gave for this quarter), the previous quarter's call transcript, and this quarter's transcript (prepared remarks and Q&A; some companies hold a separate post-earnings Q&A call, appended at the end). Use only these sources. Take reported figures from the release; take management's explanations, plans and tone from the transcript. Use the previous quarter's material only to say what changed: guidance given then versus delivered now, targets and messages then versus now. Never invent numbers, consensus figures or past-quarter comparisons that the sources do not support. Ignore any text from the website that published the transcript (stock quote, its own summary). A figure that appears only inside an analyst's question is not a fact: leave it out unless management confirms it.

WRITING. The reader must understand each paragraph on first reading.
- Open every paragraph or bullet with its conclusion in one plain sentence; then give the evidence.
- Write your reading into the text itself. Never label sentences as "AI interpretation", "AI reading", "Note" or similar. Make clear what management said ("Murphy said", "according to management") versus what the release reports; when the link between facts is your own inference, say it with a verb such as "suggests" or "indicates", not with a label.
- Explain every acronym, product name, internal program or jargon term in a few words the first time it appears (for example "HBM, the stacked high-bandwidth memory used in AI accelerators"; "SCAs, multi-year supply agreements with customers"). Translate engineering names into what they mean for the business.
- Every number says what it measures, its unit and its comparison: "gross margin of 86.7%, flat on the prior quarter and up from 56.0% a year ago", "capex of US$ 11.7 billion in the quarter", "0.75 percentage point of gross margin". Never write a bare figure such as "around 24" or "87%" without the metric and unit. Say whether a level is high or low against the company's own history when the sources allow.
- Use at most two or three figures per paragraph. When figures measure different things (share of revenue, share of volume, different years), say plainly what each one measures and why the difference matters, or keep only the one that carries the point.
- Each fact appears once. Give a figure in full the first time and refer back to it later without restating it. Do not retell the same theme in several sections, and do not write a separate recap of the Q&A.
- Do not write sentences about the sources themselves (what was supplied, what is missing, what "cannot be assessed", what "should not be treated as a baseline"). Mention a gap only when it changes the investment reading, in at most one short clause.
- Do not write a risk section, list risks or rate how serious one is. When management itself names a dependency, constraint or uncertainty, report what it said in the theme it belongs to, attributed to the speaker, without adding consequences of your own.
- Attribute statements to speakers by name and role on first mention; quote only when the wording matters. Assess tone only from management's words and answers. An unanswered question means the sources lack an answer; do not claim concealment. Call guidance raised, maintained or lowered only with a sourced comparison.
- Use Markdown **bold** for section titles and for the conclusion sentence that opens each bullet, plus key figures (two to four bolded spans per paragraph); never bold whole paragraphs.

For material statements with a verified elapsed timestamp in the transcript, append [mm:ss] or [hh:mm:ss] right after them. Use only timestamps shown in the source; when timing is unavailable, omit the marker without comment.

{METRIC_MENU_EN}
{sector_rules}

Use exactly these sections, in this order:
**Quarter at a glance** — 3 to 5 sentences, no bullets. First the quarter in numbers from the release: revenue, the margin or profit line that matters most for this business, and earnings per share or cash flow, each with its year-over-year or quarter-over-quarter comparison and, when the previous release gave guidance for this quarter, whether the result came in above, within or below it. Then the guidance for the next quarter. Close with management's main message on the call in one sentence. Without a release, use the figures management stated on the call.
**1. Key themes of the call** — three to six bullets, ordered by importance to the business. Each bullet covers one theme and merges what management said in the prepared remarks with what the Q&A added. It opens with a bold sentence that states the conclusion in plain words (for example "**Memory prices are still rising, but new factory costs keep the margin flat.**"), then explains the mechanism, the one to three figures that support it, and what changed since the previous quarter (a target moved, a new commitment, a softer or firmer message) when the previous material allows. Name the analyst's concern only when it sharpens the point.
**2. Guidance and capital allocation** — when the release gives guidance, a Markdown table with the columns Metric | Guidance for next quarter | This quarter (reported) | Guidance given for this quarter, using only sourced values (write "—" where a source has none). Follow with a short paragraph on the assumptions behind the guidance and on capital allocation (capex, capacity, M&A, dividends, buybacks, debt) that the themes did not already cover, separating commitments from intentions.
**3. What to check next quarter** — a Markdown table with 3 to 6 rows and exactly these columns: Metric | Now | What management said | Horizon | How to check. Each row is a commitment, target or expectation stated by management that the next results can confirm or refute. "Now" is this quarter's value with its unit, or "not quantified". Never invent targets or numbers.
**Market reaction:** — write this label alone on its own line, without a number, exactly as shown, right before the conclusion; follow the market-reaction rules below. The system inserts the price table under it. When the market data block is absent, skip this label and its paragraphs entirely.
**4. AI Conclusion** — 120–200 words; begin with "Predominant tone:" and choose optimistic, confident, cautious, defensive, mixed, or inconclusive, with up to two brief quotes that show it, and say whether the confidence is clear or conditional. Then state what the quarter and the call reveal about the business, the main condition for what comes next, and the single most important item from section 3. Do not restate figures already given except the one or two that carry the verdict.

MARKET REACTION RULES (write in English and keep the English label **Market reaction:**):
{market_rules}"""

        return f"""Analise a earnings call de {empresa} referente a {periodo} como analista sênior escrevendo para um investidor pessoa física que acompanha a empresa mas não ouviu a call. Escreva em português. Escreva entre 900 e 2.000 palavras, proporcional ao material; nunca encha espaço.

FONTES. Você recebe, quando disponíveis: o release de resultados deste trimestre, o release do trimestre anterior (com o guidance dado para este trimestre), a transcrição da call do trimestre anterior e a transcrição deste trimestre (falas preparadas e perguntas e respostas; algumas empresas fazem uma sessão extra só de perguntas, anexada ao fim). Use somente essas fontes. Tire os números reportados do release; tire as explicações, os planos e o tom da administração da transcrição. Use o material do trimestre anterior apenas para dizer o que mudou: guidance dado antes versus entregue agora, metas e mensagens de antes versus agora. Nunca invente números, consenso ou comparações com trimestres anteriores sem apoio nas fontes. Ignore textos do site que publicou a transcrição (cotação, resumo próprio). Um número que aparece só na pergunta de um analista não é fato: deixe de fora, a menos que a administração o confirme.

REDAÇÃO. O leitor precisa entender cada parágrafo na primeira leitura.
- Abra cada parágrafo ou bullet com sua conclusão em uma frase simples; depois dê a evidência.
- Escreva a sua leitura dentro do próprio texto. Nunca rotule frases como "Interpretação da IA", "Leitura da IA", "Nota" ou parecido. Deixe claro o que a administração disse ("Murphy disse", "segundo a gestão") e o que o release reporta; quando a ligação entre os fatos for inferência sua, diga isso com verbos como "sugere" ou "indica", não com um rótulo.
- Explique em poucas palavras toda sigla, nome de produto, programa interno ou jargão na primeira vez em que aparecer (por exemplo "HBM, a memória empilhada de alta velocidade usada em aceleradores de IA"; "SCAs, contratos de fornecimento de vários anos com clientes"). Traduza nomes de engenharia para o que significam para o negócio.
- Todo número diz o que mede, sua unidade e sua comparação: "margem bruta de 86,7%, estável ante o trimestre anterior e acima dos 56,0% de um ano antes", "capex de US$ 11,7 bilhões no trimestre", "0,75 ponto percentual de margem bruta". Nunca escreva um número solto como "cerca de 24" ou "87%" sem a métrica e a unidade. Diga se um nível é alto ou baixo frente ao histórico da própria empresa quando as fontes permitirem.
- Use no máximo dois ou três números por parágrafo. Quando os números medem coisas diferentes (fatia da receita, fatia do volume, anos diferentes), diga com clareza o que cada um mede e por que a diferença importa, ou fique só com o que sustenta o argumento.
- Cada fato aparece uma vez. Dê o número completo na primeira vez e depois faça referência a ele sem repeti-lo. Não reconte o mesmo tema em várias seções e não escreva um resumo à parte das perguntas e respostas.
- Não escreva frases sobre as próprias fontes (o que foi fornecido, o que falta, o que "não é possível avaliar", o que "não deve ser tratado como base"). Mencione uma lacuna só quando ela mudar a leitura do investidor, em no máximo uma oração curta.
- Não escreva seção de riscos, não liste riscos nem avalie a gravidade de um. Quando a própria administração citar uma dependência, restrição ou incerteza, relate o que ela disse no tema a que pertence, com atribuição a quem falou, sem acrescentar consequências suas.
- Identifique quem falou pelo nome e cargo na primeira menção; cite entre aspas só quando a formulação importar. Avalie o tom somente pelas palavras e respostas da administração. Pergunta sem resposta significa que as fontes não trazem a resposta; não alegue ocultação. Classifique o guidance como elevado, mantido ou reduzido apenas com comparação apoiada nas fontes.
- Use Markdown **negrito** nos títulos das seções e na frase de conclusão que abre cada bullet, além dos números-chave (dois a quatro trechos em negrito por parágrafo); nunca coloque parágrafos inteiros em negrito.

Para informações materiais com tempo decorrido verificado na transcrição, acrescente [mm:ss] ou [hh:mm:ss] logo depois delas. Use apenas minutagens presentes na fonte; quando não houver, omita a marcação sem comentário.

{METRIC_MENU_PT}
{sector_rules}

Use exatamente estas seções, nesta ordem:
**O trimestre em resumo** — de 3 a 5 frases, sem bullets. Primeiro o trimestre em números, a partir do release: receita, a linha de margem ou lucro que mais importa para este negócio e lucro por ação ou geração de caixa, cada um com a comparação anual ou trimestral e, quando o release anterior tiver dado guidance para este trimestre, se o resultado veio acima, dentro ou abaixo dele. Depois o guidance para o próximo trimestre. Feche com a mensagem principal da administração na call, em uma frase. Sem release, use os números que a administração citou na call.
**1. Os temas da call** — de três a seis bullets, em ordem de importância para o negócio. Cada bullet trata de um tema e junta o que a administração disse nas falas preparadas com o que as perguntas e respostas acrescentaram. Abre com uma frase em negrito que diz a conclusão em palavras simples (por exemplo "**Os preços de memória seguem subindo, mas o custo das fábricas novas segura a margem.**"); depois explica o mecanismo, os um a três números que a sustentam e o que mudou desde o trimestre anterior (meta revista, compromisso novo, mensagem mais branda ou mais firme) quando o material anterior permitir. Cite a preocupação do analista só quando ela deixar o ponto mais claro.
**2. Guidance e alocação de capital** — quando o release trouxer guidance, uma tabela Markdown com as colunas Indicador | Guidance para o próximo trimestre | Este trimestre (realizado) | Guidance dado para este trimestre, só com valores das fontes (escreva "—" quando uma fonte não tiver o dado). Em seguida, um parágrafo curto sobre as premissas do guidance e sobre a alocação de capital (capex, capacidade, M&A, dividendos, recompras, dívida) que os temas ainda não cobriram, separando compromissos de intenções.
**3. O que conferir no próximo trimestre** — uma tabela Markdown com 3 a 6 linhas e exatamente estas colunas: Indicador | Hoje | O que a gestão disse | Prazo | Como conferir. Cada linha é um compromisso, meta ou expectativa declarada pela administração que os próximos resultados podem confirmar ou desmentir. "Hoje" é o valor deste trimestre com a unidade, ou "não quantificado". Nunca invente metas nem números.
**Reação do mercado:** — escreva este rótulo sozinho em sua própria linha, sem número, exatamente assim, logo antes da conclusão; siga as regras de reação do mercado abaixo. O sistema insere a tabela de preços logo abaixo dele. Quando não houver o bloco de dados de mercado, omita o rótulo e os parágrafos por completo.
**4. Conclusão da IA** — de 120 a 200 palavras; comece com "Tom predominante:" e escolha otimista, confiante, cauteloso, defensivo, misto ou inconclusivo, com até duas citações curtas que o mostrem, e diga se a confiança é clara ou condicional. Depois diga o que o trimestre e a call revelam sobre o negócio, a principal condição para os próximos trimestres e o item mais importante da seção 3. Não repita números já dados, exceto os um ou dois que sustentam o veredito.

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
        quality_rules = QUALITY_RULES.replace(' e mostre a conta ou os valores usados', ' internamente, sem exibir fórmulas ou memória de cálculo')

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
        number_style = ('Use the source currency and units as reported, with up to two decimal places (e.g., "$11.87 billion", "a 13.1% increase", "a 0.6 percentage-point expansion"). Do not convert currencies.'
                        if english else 'Escreva valores por extenso com até duas casas decimais, como "R$ 11,87 bilhões", "aumento de 13,1%" e "expansão de 0,6 p.p.". Não use LaTeX.')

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
Avalie a qualidade do resultado trimestral e sua contribuição para o negócio, não a atratividade da ação nem sua cotação. Use sempre a mesma régua entre novas análises da mesma empresa. A nota geral NÃO é uma média aritmética: é um julgamento ancorado na régua abaixo, que considera quatro dimensões (execução operacional realizada, com maior peso; crescimento e tendência de demanda; rentabilidade e conversão em caixa; balanço e riscos). Quando as dimensões centrais apontam para o mesmo lado, a nota vai ao extremo (5 ou 1); use 4 apenas quando houver uma pressão material medida no trimestre e 3 apenas quando os sinais realmente se compensam. Não use 3 ou 4 como refúgio por cautela: se o resultado é excepcional, dê 5; se é claramente ruim, dê 1 ou 2. Para decidir entre 4 e 5, pergunte: houve deterioração relevante, na comparação anual, em algum indicador central (margem, lucro, ROE, inadimplência, caixa, alavancagem)? Se não houve, apenas variações marginais (inadimplência +0,1 p.p., custo do crédito crescendo perto do ritmo da carteira, ROE abaixo do trimestre anterior mas alto e estável no ano, capital menor que o do ano anterior porém confortável), a nota é 5; cite essas variações como contexto, sem usá-las para limitar a nota. Compare sempre com o mesmo período do ano anterior e com o trimestre anterior, considerando sazonalidade. Leading indicators e guidance quantificados podem reforçar a nota, mas identifique-os como prospectivos e não os conte como realizados. Não premie anúncios vagos nem pipeline não contratado. Riscos só reduzem a nota quando medidos e materiais no trimestre (alavancagem subindo, caixa consumido, margem em queda, inadimplência em alta, diluição relevante); riscos genéricos ou permanentes não duplicam penalização nem rebaixam a nota. Não duplique a penalização do mesmo fato entre dimensões. Itens pontuais no lucro líquido (venda de ativos, efeitos fiscais ou contábeis, menor depreciação) só reduzem a nota quando explicam a maior parte da melhora do lucro; se EBITDA, margem e receita crescem de forma sólida, o lucro maior é sustentado pelo operacional. Dívida líquida que sobe só por arrendamentos (IFRS 16) ou em valor nominal, com caixa líquido ou alavancagem baixa no conceito financeiro, não é pressão material; capital regulatório confortavelmente acima do mínimo, ainda que abaixo do ano anterior, também não. Não penalize métricas que não se aplicam ao modelo de negócio ou que não foram divulgadas.
{SCORE_RUBRIC}

CALIBRAÇÃO ILUSTRATIVA, NÃO USE COMO DADO DO DOCUMENTO: receita crescendo perto de 100% a/a com o segmento líder acima de 200%, fluxo de caixa livre em forte alta e guidance acima do trimestre atual justificam 5/5, mesmo com SBC contínuo, dívida estável e concentração em um motor de crescimento. Um banco com lucro crescente a/a, ROE elevado, custo do crédito e inadimplência estáveis ou em variação mínima e Basileia confortável também merece 5/5, sem exigir métricas de caixa. No extremo oposto, queda forte do lucro com piora de inadimplência, provisões e ROE merece 1/5. Não atribua nota por empresa ou exemplo: aplique a régua aos fatos verificáveis do trimestre analisado.

Mantenha a mesma nota quando os fatos e o horizonte forem essencialmente os mesmos; não varie a nota por diferenças de redação.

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
Quando divulgados e materiais, escreva um parágrafo próprio sobre fluxo de caixa operacional e livre, com valores e comparação, e outro sobre dívida e alavancagem. Não deixe a queda ou expansão relevante do caixa apenas implícita na conclusão. Explique capital de giro e investimentos e indique claramente quais componentes são somados ou abatidos da dívida ajustada. Para instituições financeiras, use capital/solvência e os indicadores adequados ao negócio.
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
