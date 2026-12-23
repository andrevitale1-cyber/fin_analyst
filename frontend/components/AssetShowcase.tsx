"use client";

import { useState } from "react";
import { AlertTriangle, ArrowRight, Briefcase, DollarSign, Heart, LineChart, Mic, Percent, TrendingUp } from "lucide-react";
import { Link } from "@/i18n/routing";
import { requestRedditGetStarted } from "@/lib/redditPixel";
import { KPI_COLORS, KpiCard, type Kpi } from "./AssetCharts";
import HistoryChart from "./HistoryChart";
import data from "./asset-showcase.json";
import styles from "./AssetShowcase.module.css";

// The asset page as an account sees it, with WEG's real numbers. Sources and how to refresh them: docs/asset-showcase.md.
type Kind = "m" | "pct" | "x";
type ColumnId = "revenue" | "ebitda" | "ebitdaMargin" | "netIncome" | "netMargin" | "roe" | "netDebt" | "netDebtEbitda" | "operatingCash" | "capex" | "freeCash";
type Row = { end: string; ttm?: boolean } & Record<ColumnId, number | null>;
type Metric = keyof typeof data.multiples;
const COLUMNS: [ColumnId, string, string, Kind, "result" | "balance" | "cash"][] = [
  ["revenue", "Receita líq.", "Net revenue", "m", "result"], ["ebitda", "EBITDA", "EBITDA", "m", "result"], ["ebitdaMargin", "Mrg. EBITDA", "EBITDA mrg.", "pct", "result"],
  ["netIncome", "Lucro líq.", "Net income", "m", "result"], ["netMargin", "Mrg. líq.", "Net mrg.", "pct", "result"], ["roe", "ROE", "ROE", "pct", "balance"],
  ["netDebt", "Dív. líq.", "Net debt", "m", "balance"], ["netDebtEbitda", "DL/EBITDA", "ND/EBITDA", "x", "balance"],
  ["operatingCash", "FCO", "OCF", "m", "cash"], ["capex", "Capex", "Capex", "m", "cash"], ["freeCash", "FCL", "FCF", "m", "cash"],
];
const TABS: [string, string, typeof DollarSign, [Metric, string, string, "money" | "x" | "pct" | "num", string, string][]][] = [
  ["Valuation", "Valuation", DollarSign, [
    ["marketCap", "Valor de mercado", "Market value", "money", "Preço da ação vezes o número de ações.", "Share price times the number of shares."],
    ["pe", "P/L", "P/E", "x", "Preço sobre o lucro por ação em 12 meses.", "Price over 12-month earnings per share."],
    ["pb", "P/VPA", "P/B", "x", "Preço sobre o patrimônio por ação.", "Price over book value per share."],
    ["evEbitda", "EV/EBITDA", "EV/EBITDA", "x", "Valor da firma sobre o EBITDA.", "Enterprise value over EBITDA."],
    ["psr", "P/Receita", "P/Sales", "x", "Valor de mercado sobre a receita.", "Market value over net revenue."],
    ["pFcl", "P/FCL", "P/FCF", "x", "Valor de mercado sobre o caixa livre.", "Market value over free cash flow."]]],
  ["Lucratividade", "Profitability", Percent, [
    ["grossMargin", "Margem bruta", "Gross margin", "pct", "O que sobra depois dos custos.", "What is left after costs."],
    ["ebitdaMargin", "Margem EBITDA", "EBITDA margin", "pct", "EBITDA sobre a receita líquida.", "EBITDA over net revenue."],
    ["netMargin", "Margem líquida", "Net margin", "pct", "Lucro líquido sobre a receita.", "Net income over net revenue."],
    ["roe", "ROE", "ROE", "pct", "Lucro líquido sobre o patrimônio.", "Net income over equity."],
    ["roic", "ROIC", "ROIC", "pct", "Retorno sobre o capital investido.", "Return on invested capital."],
    ["roa", "ROA", "ROA", "pct", "Lucro líquido sobre o ativo total.", "Net income over total assets."]]],
  ["Crescimento", "Growth", TrendingUp, [
    ["cagrRevenue5y", "CAGR receita 5 anos", "Revenue CAGR 5y", "pct", "Crescimento anual da receita.", "Yearly revenue growth."],
    ["cagrEbit5y", "CAGR lucro op. 5 anos", "EBIT CAGR 5y", "pct", "Crescimento anual do lucro operacional.", "Yearly operating profit growth."],
    ["cagrProfit5y", "CAGR lucro líq. 5 anos", "Earnings CAGR 5y", "pct", "Crescimento anual do lucro líquido.", "Yearly net income growth."],
    ["cagrFco5y", "CAGR FCO 5 anos", "OCF CAGR 5y", "pct", "Crescimento anual do caixa operacional.", "Yearly operating cash flow growth."]]],
  ["Alavancagem", "Leverage", AlertTriangle, [
    ["netDebtEbitda", "Dív. líq./EBITDA", "Net debt/EBITDA", "x", "Negativa quando há mais caixa que dívida.", "Negative when cash exceeds debt."],
    ["netDebtEquity", "Dív. líq./PL", "Net debt/Equity", "x", "Dívida líquida sobre o patrimônio.", "Net debt over equity."],
    ["debtEquity", "Dívida/PL", "Debt/Equity", "x", "Dívida bruta sobre o patrimônio.", "Gross debt over equity."],
    ["currentRatio", "Liquidez corrente", "Current ratio", "num", "Ativo sobre passivo de curto prazo.", "Current assets over current liabilities."],
    ["quickRatio", "Liquidez seca", "Quick ratio", "num", "Liquidez corrente sem os estoques.", "Current ratio without inventories."],
    ["interestCoverage", "Cobertura de juros", "Interest coverage", "x", "Quantas vezes o EBIT paga os juros.", "How many times EBIT pays the interest."]]],
];

export default function AssetShowcase({ locale }: { locale: string }) {
  const en = locale === "en", lang = en ? "en-US" : "pt-BR";
  const [period, setPeriod] = useState<"annual" | "quarterly">("annual"), [tab, setTab] = useState(0);
  const number = (v: number, digits: number) => new Intl.NumberFormat(lang, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v);
  const day = (iso: string) => en ? `${iso.slice(5, 7)}/${iso.slice(8)}/${iso.slice(0, 4)}` : `${iso.slice(8)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}`;
  const cell = (v: number | null, kind: Kind) => v == null ? "—" : kind === "pct" ? `${number(v, 1)}%` : kind === "x" ? number(v, 2) : number(v / 1e6, 0);
  // The asset page's own colors: a net debt below zero is cash, so it reads green.
  const tone = (v: number | null, kind: Kind, id: string) => v == null ? "" : id === "netDebt" ? (v > 0 ? styles.negative : styles.positive) : id === "netDebtEbitda" ? styles.positive : v < 0 ? styles.negative : kind === "m" ? styles.positive : "";
  const metric = (id: Metric, kind: "money" | "x" | "pct" | "num") => { const v = data.multiples[id];
    return kind === "money" ? (en ? `R$${number(v / 1e9, 1)}B` : `R$ ${number(v / 1e9, 1)} bi`) : `${number(v, kind === "num" ? 2 : 1)}${kind === "x" ? "x" : kind === "pct" ? "%" : ""}`; };
  const rows = data[period] as Row[];
  const name = (row: Row) => row.ttm ? `${row.end.slice(5, 7)}/${row.end.slice(2, 4)} ${en ? "LTM" : "12m"}` : period === "annual" ? row.end.slice(0, 4) : `${en ? "Q" : ""}${Number(row.end.slice(5, 7)) / 3}${en ? " " : "T"}${row.end.slice(2, 4)}`;
  const roe = data.roe.map(p => p.value), sorted = [...roe].sort((a, b) => a - b), mean = roe.reduce((a, b) => a + b, 0) / roe.length;
  const percent = (v: number | null) => v == null ? "—" : `${number(v, 1)}%`;
  const dates = en ? `WEG · price on ${day(data.priceDate)} · statements through ${day(data.balanceDate)}` : `WEG · cotação de ${day(data.priceDate)} · balanço até ${day(data.balanceDate)}`;
  const features: [typeof LineChart, string, string][] = en ? [
    [LineChart, "Quotes with comparison", "Put the stock beside other companies, Ibovespa and the CDI rate."],
    [Mic, "Results and calls", "Each quarter's release and call, with your saved analyses beside them."],
    [Briefcase, "Portfolio", "Record your trades and follow positions and dividends."],
    [Heart, "Favorites", "Keep the companies you follow one tap from the home page."],
  ] : [
    [LineChart, "Cotação com comparação", "Coloque a ação ao lado de outras empresas, do Ibovespa e do CDI."],
    [Mic, "Resultados e calls", "O release e a call de cada trimestre, junto das suas análises salvas."],
    [Briefcase, "Carteira", "Registre suas operações e acompanhe posições e proventos."],
    [Heart, "Favoritas", "Deixe as empresas que você acompanha a um toque da página inicial."],
  ];

  return <section id="dados" className={styles.section} aria-labelledby="asset-showcase-heading">
    <div className={styles.container}>
      <header className={styles.intro}>
        <h2 id="asset-showcase-heading">{en ? "Every company’s numbers " : "Os números de cada empresa "}<span>{en ? "on a single page" : "em uma só página"}</span></h2>
        <p>{en ? "Financial statements, multiples and KPIs of companies listed in Brazil and the United States, ready to look up." : "Balanços, múltiplos e KPIs de empresas da B3 e dos Estados Unidos, prontos para consultar."}</p>
      </header>

      <div className={styles.frame}><div className={styles.screen}>
        <div className={styles.screenHeader}>
          <div className={styles.company}><img src="/benefits/company-logos/WEGE3.SA.webp" alt="" width={40} height={40} loading="lazy" /><div><h3>{en ? "Financial statements" : "Demonstrativos"}</h3><p>WEG · WEGE3</p></div></div>
          <div role="group" aria-label={en ? "Period of the table" : "Período da tabela"} className={styles.toggle}>
            {(["annual", "quarterly"] as const).map(p => <button key={p} type="button" aria-pressed={period === p} onClick={() => setPeriod(p)}>{p === "annual" ? (en ? "Annual" : "Anual") : (en ? "Quarterly" : "Trimestral")}</button>)}
          </div>
        </div>
        <div className={styles.tableScroll} tabIndex={0} role="region" aria-label={en ? "WEG's financial statements" : "Demonstrativos da WEG"}>
          <table>
            <thead><tr><th scope="col">{period === "annual" ? (en ? "Year" : "Ano") : (en ? "Quarter" : "Trimestre")}</th>{COLUMNS.map(([id, pt, enName, , group]) => <th key={id} scope="col" className={styles[group]}>{en ? enName : pt}</th>)}</tr></thead>
            <tbody>{rows.map(row => <tr key={`${row.end}${row.ttm ? "ttm" : ""}`} className={row.ttm ? styles.latest : undefined}><th scope="row">{name(row)}</th>{COLUMNS.map(([id, , , kind]) => { const v = row[id]; return <td key={id} className={tone(v, kind, id)}>{cell(v, kind)}</td>; })}</tr>)}</tbody>
          </table>
        </div>
        <p className={styles.note}>{en ? "In millions of reais, from the company's official statements. The free plan shows the last 2 years and 3 quarters; Premium shows the whole history." : "Em milhões de reais, a partir dos balanços oficiais da empresa. O plano grátis mostra os últimos 2 anos e 3 trimestres; o Premium, todo o histórico."}</p>
      </div></div>

      <div className={styles.grid}>
        <article className={`${styles.card} ${styles.multiples}`}>
          <div className={styles.visual}>
            <div role="tablist" aria-label={en ? "Indicator groups" : "Grupos de indicadores"} className={`${styles.tabs} no-scrollbar`}>
              {TABS.map(([pt, enName, Icon], i) => <button key={pt} type="button" role="tab" id={`asset-tab-${i}`} aria-controls="asset-tabpanel" aria-selected={tab === i} onClick={e => { setTab(i); e.currentTarget.scrollIntoView({ block: "nearest", inline: "center" }); }}><Icon size={15} aria-hidden="true" />{en ? enName : pt}</button>)}
            </div>
            <div id="asset-tabpanel" role="tabpanel" aria-labelledby={`asset-tab-${tab}`}><dl className={styles.tiles}>
              {TABS[tab][3].map(([id, pt, enName, kind, help, enHelp]) => <div key={id}><dt>{en ? enName : pt}</dt><dd>{metric(id, kind)}</dd><dd className={styles.help}>{en ? enHelp : help}</dd></div>)}
            </dl></div>
            <p className={styles.note}>{dates}</p>
          </div>
          <div className={styles.copy}><h3>{en ? "Multiples, with the explanation beside them" : "Múltiplos com a explicação ao lado"}</h3><p>{en ? `${data.indicators} indicators of price, dividends, profitability, growth and debt.` : `${data.indicators} indicadores de preço, proventos, lucratividade, crescimento e dívida.`}</p></div>
        </article>

        <article className={`${styles.card} ${styles.history}`}>
          <div className={styles.visual}>
            <p className={styles.chartTitle}>ROE · WEG</p>
            <HistoryChart en={en} mean={mean} label={en ? "WEG's ROE, yearly history" : "ROE da WEG, série histórica anual"} series={[{ points: data.roe, color: "#5266eb", name: "ROE", format: percent, kind: "line" }]} />
            <dl className={styles.stats}>{([[en ? "Latest" : "Atual", roe[roe.length - 1]], [en ? "Minimum" : "Mínimo", sorted[0]], [en ? "Average" : "Média", mean], [en ? "Maximum" : "Máximo", sorted[sorted.length - 1]]] as [string, number][]).map(([label, v]) => <div key={label}><dt>{label}</dt><dd>{percent(v)}</dd></div>)}</dl>
            <p className={styles.note}>{en ? "Years 2016 to 2025 and the 12 months through 09/2026. The dashed line is the average." : "Anos de 2016 a 2025 e 12 meses até 09/2026. A linha tracejada é a média."}</p>
          </div>
          <div className={styles.copy}><h3>{en ? "Ten years of history" : "Dez anos de histórico"}</h3><p>{en ? "Open an indicator to see how it moved over the years." : "Abra um indicador e veja como ele andou ao longo dos anos."}</p></div>
        </article>

        <article className={`${styles.card} ${styles.kpis}`}>
          <div className={styles.copy}><h3>{en ? "The KPIs of each business, by quarter" : "Os KPIs de cada negócio, por trimestre"}</h3><p>{en ? `Stores, beds, occupancy: the numbers ${data.kpiCompanies} companies publish in their official releases, in charts.` : `Lojas, leitos, ocupação: os números que ${data.kpiCompanies} empresas publicam nos releases oficiais, em gráficos.`}</p></div>
          <div className={`${styles.kpiRow} no-scrollbar`} tabIndex={0} role="region" aria-label={en ? "KPI examples" : "Exemplos de KPIs"}>
            {data.kpis.map(({ symbol, company, kpi }, i) => <div key={symbol} className={styles.kpi}><p><strong>{company}</strong> {symbol}</p><ul><KpiCard kpi={kpi as Kpi} color={KPI_COLORS[i]} en={en} /></ul></div>)}
          </div>
        </article>
      </div>

      <ul className={styles.features}>{features.map(([Icon, title, text]) => <li key={title}><Icon size={20} aria-hidden="true" /><h3>{title}</h3><p>{text}</p></li>)}</ul>
      <Link className={styles.start} href="/dashboard" onClick={requestRedditGetStarted}>{en ? "Look up a company" : "Consultar uma empresa"}<ArrowRight size={16} aria-hidden="true" /></Link>
    </div>
  </section>;
}
