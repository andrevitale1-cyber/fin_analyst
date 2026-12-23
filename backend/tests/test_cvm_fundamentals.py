import json
import io
import zipfile
from datetime import date

import pytest

import asset_market
import cvm_fundamentals

CNPJ = '62.144.175/0001-20'
HEAD = 'CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;GRUPO_DFP;MOEDA;ESCALA_MOEDA;ORDEM_EXERC;DT_INI_EXERC;DT_FIM_EXERC;CD_CONTA;DS_CONTA;VL_CONTA;ST_CONTA_FIXA'


def line(ref, start, end, code, desc, value, version=1, cnpj=CNPJ, scale='MIL'):
    return f'{cnpj};{ref};{version};BANCO PINE;20575;x;REAL;{scale};ÚLTIMO;{start};{end};{code};{desc};{value};S'


def archive(kind, year, dre, bpa, bpp, shares, versions=((1,),), encoding='utf-8', individual=None, consolidated=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        refs = sorted({r.split(';')[1] for r in dre + bpa + bpp})
        z.writestr(f'{kind}_cia_aberta_{year}.csv', 'CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM\n'
                   + '\n'.join(f'{CNPJ};{r};1;BANCO PINE;20575' for r in refs)
                   + f'\n11.111.111/0001-11;{refs[0]};1;OUTRA;99')
        z.writestr(f'{kind}_cia_aberta_DRE_con_{year}.csv', (HEAD + '\n' + '\n'.join(dre)).encode(encoding))
        z.writestr(f'{kind}_cia_aberta_BPA_con_{year}.csv', (HEAD + '\n' + '\n'.join(bpa)).encode(encoding))
        z.writestr(f'{kind}_cia_aberta_BPP_con_{year}.csv', (HEAD + '\n' + '\n'.join(bpp)).encode(encoding))
        for scope, statement, lines in ((s, *item) for s, extra in (('ind', individual), ('con', consolidated)) for item in (extra or {}).items()):
            z.writestr(f'{kind}_cia_aberta_{statement}_{scope}_{year}.csv', (HEAD + '\n' + '\n'.join(lines)).encode(encoding))
        z.writestr(f'{kind}_cia_aberta_composicao_capital_{year}.csv',
                   'CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;QT_ACAO_ORDIN_CAP_INTEGR;QT_ACAO_PREF_CAP_INTEGR;QT_ACAO_TOTAL_CAP_INTEGR;'
                   'QT_ACAO_ORDIN_TESOURO;QT_ACAO_PREF_TESOURO;QT_ACAO_TOTAL_TESOURO\n'
                   + '\n'.join(f'{CNPJ};{ref};1;BANCO PINE;{n // 2};{n - n // 2};{n};0;{t};{t}' for ref, n, t in shares))
    buffer.seek(0)
    return zipfile.ZipFile(buffer)


def balance(ref, assets, equity):
    return ([line(ref, '', ref, '1', 'Ativo Total', assets)],
            [line(ref, '', ref, '2.08', 'Patrimônio Líquido Consolidado', equity),
             line(ref, '', ref, '2.08.09', 'Participação dos Acionistas Não Controladores', 10)])


def net(ref, value):
    return [line(ref, ref[:4] + '-01-01', ref, '3.11', 'Lucro ou Prejuízo Líquido Consolidado do Período', value + 5),
            line(ref, ref[:4] + '-01-01', ref, '3.11.01', 'Atribuído a Sócios da Empresa Controladora', value),
            line(ref, ref[:4] + '-01-01', ref, '3.01', 'Receitas da Intermediação Financeira', value * 10)]


@pytest.fixture
def archives(monkeypatch):
    years = {}
    def itr(year):
        if year not in years.get('itr', {}):
            raise OSError('missing')
        return years['itr'][year]
    def dfp(year):
        if year not in years.get('dfp', {}):
            raise OSError('missing')
        return years['dfp'][year]
    import cvm_financials
    from agents import cvm_itr
    monkeypatch.setattr(cvm_itr, '_archive', itr)
    monkeypatch.setattr(cvm_financials, 'archive', dfp)
    return years


def test_quarters_from_year_to_date_filings(archives):
    # 2025 annual (DFP), 2025 Q1-Q3 and 2026 Q1-Q3 (ITR): quarters are differences of year-to-date totals.
    b25 = balance('2025-12-31', 9000, 1010)
    archives['dfp'] = {2025: archive('dfp', 2025, net('2025-12-31', 400), *b25, [('2025-12-31', 1000, 0)])}
    itr25, itr26 = [], []
    for ref, value in (('2025-03-31', 90), ('2025-06-30', 190), ('2025-09-30', 300)):
        itr25 += net(ref, value)
    for ref, value in (('2026-03-31', 110), ('2026-06-30', 230), ('2026-09-30', 360)):
        itr26 += net(ref, value)
    # A comparative line for last year inside this year's filing is ignored.
    itr26.append(line('2026-09-30', '2025-01-01', '2025-09-30', '3.11.01', 'Atribuído a Sócios da Empresa Controladora', 999))
    b26 = balance('2026-09-30', 10000, 1210)
    archives['itr'] = {2025: archive('itr', 2025, itr25, *balance('2025-09-30', 8000, 900), [('2025-09-30', 1000, 0)]),
                       2026: archive('itr', 2026, itr26, *b26, [('2026-09-30', 1100, 100)])}
    rows, complete = cvm_fundamentals.quarters(None, CNPJ, date(2026, 12, 16))
    assert complete is False  # this year's DFP is missing for another reason than a 404
    by_end = {r['end'].isoformat(): r for r in rows}
    assert [by_end[e]['netIncome'] for e in ('2025-12-31', '2026-03-31', '2026-06-30', '2026-09-30')] == [100000, 110000, 120000, 130000]
    last = rows[-1]
    assert last['end'] == date(2026, 9, 30) and last['shares'] == 1000 and last['sharesOn'] == 550 and last['sharesPn'] == 450 and last['equity'] == 1200000 and last['assets'] == 10000000
    multiples = asset_market.metrics_at(rows, len(rows) - 1, 10.0, last['shares'], None)
    assert multiples['marketCap'] == 10000
    assert multiples['pe'] == pytest.approx(10000 / ((100 + 110 + 120 + 130) * 1000))
    assert multiples['pb'] == pytest.approx(10000 / (1200 * 1000))


def test_other_issuers_and_missing_archives(archives):
    archives['itr'] = {}
    archives['dfp'] = {}
    assert cvm_fundamentals.quarters(None, CNPJ, date(2026, 12, 16)) == ([], False)
    assert cvm_fundamentals.quarters(None, '', date(2026, 12, 16)) == ([], True)


def test_b3_multiples_read_cvm_like_the_results_table(monkeypatch):
    asset_market._fundamentals.clear()
    state = {'rows': None}
    monkeypatch.setattr(cvm_fundamentals, 'rows_for', lambda symbol, kind='quarterly': state['rows'])
    assert asset_market.quarters('PINE4') == []  # still reading: nothing cached
    assert 'PINE4' not in asset_market._fundamentals
    state['rows'] = [{'end': date(2026, 9, 30), 'shares': 5}]
    assert asset_market.quarters('PINE4') == state['rows']
    asset_market._fundamentals.clear()


def test_a_missing_year_is_not_an_incomplete_read(archives):
    import requests
    response = requests.Response()
    response.status_code = 404
    def missing(year):
        raise requests.HTTPError(response=response)
    import cvm_financials
    from agents import cvm_itr
    archives.clear()
    cvm_itr._archive, cvm_financials.archive = missing, missing
    assert cvm_fundamentals.quarters(None, CNPJ, date(2026, 12, 16)) == ([], True)


def test_market_value_prices_each_share_class(monkeypatch):
    quotes = {'SANB3': 14.0, 'SANB4': 15.0}
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', lambda code, period, quote_only=False: {'price': quotes.get(code)})
    row = {'sharesOn': 100, 'sharesPn': 50, 'shares': 150}
    # A unit is valued through its classes: 100 x 14 + 50 x 15 = 2150, over the unit's 29.0.
    assert asset_market.class_basis('SANB11', 29.0, row) == pytest.approx(2150 / 29.0)
    # The PN ticker uses its own price and the ON one's quote.
    assert asset_market.class_basis('SANB4', 15.0, row) == pytest.approx((100 * 14 + 50 * 15) / 15.0)
    quotes.clear()
    assert asset_market.class_basis('SANB11', 29.0, row) is None  # no class quote: no value for a unit
    assert asset_market.class_basis('SANB4', 15.0, row) == pytest.approx(150)  # the other class at this price


def test_pnc_tickers_use_their_own_price_and_a_missing_quote_gives_no_basis(monkeypatch):
    import asset_page
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', lambda code, period, quote_only=False: {'price': {'ABCD3': 10.0, 'ABCD4': 99.0}.get(code)})
    row = {'sharesOn': 100, 'sharesPn': 50, 'shares': 150}
    assert asset_market.class_basis('ABCD7', 20.0, row) == pytest.approx((100 * 10 + 50 * 20) / 20.0)
    monkeypatch.setattr(asset_market, 'quarters', lambda symbol: [row])
    assert asset_page.cvm_shares('ABCD4', None) is None  # no quote, no basis for this ticker


def test_full_years_from_annual_filings_read_every_other_archive(monkeypatch):
    import requests
    import cvm_financials
    response = requests.Response()
    response.status_code = 404
    prior = lambda ref, start, end, code, desc, value: line(ref, start, end, code, desc, value).replace(';ÚLTIMO;', ';PENÚLTIMO;')
    dre = net('2025-12-31', 400) + [line('2025-12-31', '2025-01-01', '2025-12-31', '3.06', 'Resultado Financeiro', -50),
                                    line('2025-12-31', '2025-01-01', '2025-12-31', '3.08', 'Imposto de Renda e Contribuição Social sobre o Lucro', -80),
                                    # the 2024 comparative inside the 2025 filing
                                    prior('2025-12-31', '2024-01-01', '2024-12-31', '3.11.01', 'Atribuído a Sócios da Empresa Controladora', 300),
                                    prior('2025-12-31', '2024-01-01', '2024-12-31', '3.99.01.01', 'ON', 0.3)]
    bpa, bpp = balance('2025-12-31', 9000, 1010)
    bpp.append(prior('2025-12-31', '', '2024-12-31', '2.08', 'Patrimônio Líquido Consolidado', 910))
    files = {2025: archive('dfp', 2025, dre, bpa, bpp, [('2025-12-31', 1000, 0)])}
    asked = []
    def dfp(year):
        asked.append(year)
        if year == 2026:
            raise requests.HTTPError(response=response)
        if year not in files:
            raise OSError('missing')
        return files[year]
    monkeypatch.setattr(cvm_financials, 'archive', dfp)
    rows, complete = cvm_fundamentals.years(None, CNPJ, date(2026, 12, 16))
    assert [r['end'] for r in rows] == [date(2024, 12, 31), date(2025, 12, 31)]
    assert rows[-1]['netIncome'] == 400000 and rows[-1]['financialResult'] == -50000 and rows[-1]['taxes'] == -80000
    assert rows[0]['netIncome'] == 300000 and rows[0]['equity'] == 910000 and rows[0]['eps'] == 0.3 and rows[0]['shares'] is None
    assert asked[:3] == [2026, 2025, 2023]  # each archive also gives the year before it
    assert complete is False  # the other years raise a plain OSError here


def test_results_table_with_the_last_twelve_months(monkeypatch):
    annual = [{'end': date(2025, 12, 31), 'revenue': 1000.0, 'ebitda': 300.0, 'netIncome': 100.0, 'dividends': 50.0, 'equity': 1000.0, 'shares': 10}]
    quarters = [{'end': date(2025, m, 30 if m in (6, 9) else 31), 'revenue': 250.0, 'netIncome': 25.0, 'ebitda': 75.0, 'dividends': 10.0, 'equity': 1000.0, 'shares': 10}
                for m in (3, 6, 9, 12)] + [{'end': date(2026, 3, 31), 'revenue': 300.0, 'netIncome': 40.0, 'ebitda': 90.0, 'dividends': 10.0, 'equity': 1100.0, 'shares': 10}]
    monkeypatch.setattr(cvm_fundamentals, 'rows_for', lambda symbol, kind='quarterly': annual if kind == 'annual' else quarters)
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', lambda *a, **k: {'source': 'brapi', 'points': [{'time': '2025-12-30', 'close': 20.0}, {'time': '2026-03-31', 'close': 25.0}]})
    table = asset_market.statement_table('ABCD3', 'annual', 10)
    first, last = table['rows']
    assert first['netMargin'] == 10 and first['roe'] == 10 and first['payout'] == 50 and first['dy'] == pytest.approx(50 / 200 * 100)
    assert last['ttm'] and last['revenue'] == 1050 and last['netIncome'] == 115 and last['equity'] == 1100
    assert table['financial'] is False
    for r in (*annual, *quarters):
        r['ebitda'] = None
    assert asset_market.statement_table('ABCD3', 'annual', 10)['financial'] is True  # a bank: no EBITDA, no current assets
    quarters[-1]['currentAssets'] = 500.0
    assert asset_market.statement_table('ABCD3', 'annual', 10)['financial'] is False  # a company that only lacks the EBITDA
    monkeypatch.setattr(cvm_fundamentals, 'rows_for', lambda symbol, kind='quarterly': None)
    assert asset_market.statement_table('ABCD3', 'annual', 10)['pending'] is True


def test_debt_without_and_with_leases():
    stocks = {'_debtLines': {'2.01.04': 100, '2.02.01': 400},
              '_leases': {'2.01.04.03': 20, '2.02.01.03': 80, '2.02.02.02.04': 30, '2.02.02.02.04.01': 30}}
    # Leases inside the loan accounts come out; a lease line of its own is added once, not with its sub-account.
    assert cvm_fundamentals._debts(stocks) == (400, 530)
    assert cvm_fundamentals._debts({'debt': None}) == (None, None)


def test_a_dividend_line_missing_in_the_quarter_before_counts_as_none_paid():
    ytd = {'2025-03-31': {'operatingCash': 100.0}, '2025-06-30': {'operatingCash': 210.0, 'dividends': -30.0}}
    quarters = cvm_fundamentals._quarterly(ytd)
    assert quarters['2025-06-30'] == {'operatingCash': 110.0, 'dividends': -30.0}


def test_a_line_renamed_in_one_quarter_is_not_booked_twice():
    ytd = {f'2025-{e}': {'operatingCash': 1.0, **d} for e, d in (('03-31', {}), ('06-30', {'dividends': -50.0}), ('09-30', {}), ('12-31', {'dividends': -100.0}))}
    quarters = cvm_fundamentals._quarterly(ytd)
    assert quarters['2025-06-30']['dividends'] == -50.0
    assert 'dividends' not in quarters['2025-09-30'] and 'dividends' not in quarters['2025-12-31']  # not the whole year in one quarter


def test_financial_expenses_keep_the_sign_of_the_filing():
    # Petrobras in 2025: a currency gain made the first quarter's expense an income; the year still adds up.
    ytd = {f'2025-{e}': {'netTotal': 1.0, 'interestExpense': v} for e, v in (('03-31', 88.0), ('06-30', 124.0), ('09-30', 115.0), ('12-31', -33.0))}
    rows = cvm_fundamentals._build(cvm_fundamentals._quarterly(ytd), {}, {})
    assert [r['interestExpense'] for r in rows] == [-88.0, -36.0, 9.0, 148.0]
    rows = [{**r, 'ebit': 90.0} for r in rows]
    assert asset_market.metrics_at(rows, 3, None, None, None)['interestCoverage'] == 360 / 33


def test_a_quarter_that_takes_back_part_of_the_year_keeps_its_sign():
    ytd = {'2025-03-31': {'revenue': 100.0, 'capex': -50.0}, '2025-06-30': {'revenue': 210.0, 'capex': -40.0}}
    assert cvm_fundamentals._quarterly(ytd)['2025-06-30']['capex'] == 10.0  # the two quarters still add up to 40 spent


def test_a_fiscal_year_that_closes_in_june():
    ytd = {'2025-06-30': {'revenue': 400.0, '_start': '2024-07-01'}, '2025-09-30': {'revenue': 90.0, '_start': '2025-07-01'},
           '2025-12-31': {'revenue': 200.0, '_start': '2025-07-01'}}
    quarters = cvm_fundamentals._quarterly(ytd)
    assert quarters['2025-09-30']['revenue'] == 90.0 and quarters['2025-12-31']['revenue'] == 110.0 and '2025-06-30' not in quarters


def test_new_cvm_lines_feed_the_indicators():
    f = cvm_fundamentals._field
    assert f('BPA', '1.01.04', 'ESTOQUES') == 'inventories'
    assert f('BPA', '1.02.03', 'IMOBILIZADO') == 'ppe'
    assert f('BPA', '1.02.04.02', 'AGIO NA AQUISICAO') == 'goodwill'
    assert f('BPP', '2.03.04', 'RESERVAS DE LUCROS') == 'retained'
    assert f('DRE', '3.06.02', 'DESPESAS FINANCEIRAS') == 'interestExpense'
    assert f('DFC_MI', '6.03.05', 'AQUISICAO DE ACOES EM TESOURARIA') == 'buyback'
    assert f('DFC_MI', '6.01.01.07', 'PLANO DE OPCOES DE ACOES') == 'sbc'
    for name in ('REMUNERACAO EM ACOES', 'PAGAMENTO BASEADO EM ACOES', 'PLANO DE ACOES RESTRITAS', 'PROGRAMA DE INCENTIVO DE LONGO PRAZO EM ACOES',
                 'OUTORGA DE OPCOES', 'PLANO MATCHING'):
        assert f('DFC_MI', '6.01.01.08', name) == 'sbc', name
    assert f('DFC_MI', '6.01.01.08', 'PROVISAO PARA INCENTIVO DE LONGO PRAZO') is None  # may be a cash bonus


def test_indicators_from_the_last_four_quarters():
    q = lambda end, **k: {'end': date.fromisoformat(end), 'revenue': 100.0, 'ebit': 30.0, 'ebitda': 40.0, 'da': 10.0, 'netIncome': 20.0,
                          'grossProfit': 50.0, 'operatingCash': 35.0, 'freeCash': 25.0, 'capex': 10.0, 'interestExpense': 5.0,
                          'buyback': 2.0, 'sbc': 1.0, 'rnd': None, 'eps': 0.2, 'equity': 400.0, 'assets': 1000.0, 'debt': 300.0, 'cash': 100.0,
                          'currentAssets': 200.0, 'currentLiabilities': 100.0, 'inventories': 50.0, 'ppe': 250.0, 'goodwill': 100.0, **k}
    rows = [q('2025-03-31'), q('2025-06-30'), q('2025-09-30'), q('2025-12-31')]
    m = asset_market.metrics_at(rows, 3, 10.0, 100.0, 0.5)
    assert m['pEbitda'] == 1000 / 160 and m['pFco'] == 1000 / 140 and m['evRevenue'] == 1200 / 400
    assert m['buybackYield'] == 0.8 and m['totalYield'] == 5.8 and m['dps'] == 0.5
    assert m['ebitMargin'] == 30 and m['daEbitda'] == 25 and m['capexDa'] == 100 and m['sbcFco'] == 4 / 140 * 100
    assert m['ppeAssets'] == 25 and m['goodwillAssets'] == 10 and m['debtEquity'] == 0.75
    assert m['quickRatio'] == 1.5 and m['interestCoverage'] == 6 and m['rndRevenue'] is None


def test_table_shows_da_as_a_cost_and_net_debt_over_ebitda():
    row = {'end': date(2025, 12, 31), 'debt': 300.0, 'cash': 100.0, 'equity': 400.0}
    flows = {k: None for k in asset_market.TABLE_FLOWS} | {'ebitda': 100.0, 'da': 20.0, 'revenue': 500.0, 'netIncome': 50.0}
    line = asset_market._table_row(row, flows, None)
    assert line['da'] == -20.0 and line['netDebtEbitda'] == 2.0
    # a quarter without four quarters behind it gets no yearly ratio
    assert asset_market._table_row(row, flows, None, None, None, None, quarterly=True)['netDebtEbitda'] is None
    assert asset_market._table_row(row, flows | {'sbc': 7.0}, None)['sbc'] == 7.0  # for the cash flows less SBC
    line = asset_market._table_row({**row, 'shares': 50.0}, flows | {'capex': 30.0, 'buyback': 4.0}, None)
    assert line['capex'] == -30.0 and line['buyback'] == 4.0  # capex shown as the outflow it is
    assert line['netDebt'] == 200.0 and line['eps'] == 1.0


def test_five_year_dividend_yield_from_the_fiscal_years():
    full = [{'end': date(y, 12, 31), 'dividends': 50.0, 'shares': 100} for y in range(2019, 2026)]
    series = [(date(y, 12, 1), 10.0) for y in range(2019, 2026)]
    assert asset_market.dividend_yield_5y(full, 100, series, False) == 5.0
    assert asset_market.dividend_yield_5y(full[-2:], 100, series, False) is None


def test_five_year_dividend_yield_counts_years_without_a_payout_as_zero():
    full = [{'end': date(y, 12, 31), 'dividends': 50.0 if y % 2 else None, 'operatingCash': 10.0, 'shares': 100}
            for y in range(2021, 2026)]
    series = [(date(y, 12, 1), 10.0) for y in range(2021, 2026)]
    assert asset_market.dividend_yield_5y(full, 100, series, False) == 3.0  # 5% in three of five years
    unpaid = [dict(r, dividends=None) for r in full]
    assert asset_market.dividend_yield_5y(unpaid, 100, series, False) is None


def test_market_value_keeps_each_year_on_its_own_basis_after_a_split():
    # Two filings at 100 shares, traded at 10; a 2-for-1 split since then makes today's count 200.
    rows = [{'end': date(y, 12, 31), 'shares': 100} for y in (2024, 2025)]
    series = [(date(2024, 12, 31), 10.0), (date(2025, 12, 31), 10.0)]
    assert asset_market._cap_at(rows, 200, series, True, ratio=1.0)(rows[0]) == 1000.0
    assert asset_market._cap_at(rows, 50, series, True)(rows[0]) == 500.0  # without a ratio, today's basis


def test_cvm_rows_keep_stock_compensation():
    row = cvm_fundamentals._build({'2025-12-31': {'sbc': 7.0, 'buyback': -3.0}}, {}, {})[0]
    assert row['sbc'] == 7.0 and row['buyback'] == 3.0


def test_buybacks_count_purchases_only():
    f = cvm_fundamentals._field
    assert f('DFC_MI', '6.03.04', 'AQUISICAO DE ACOES EM TESOURARIA') == 'buyback'
    assert f('DFC_MI', '6.03.04', 'RECOMPRA DE ACOES') == 'buyback'
    assert f('DFC_MI', '6.03.04', 'ALIENACAO DE ACOES EM TESOURARIA') == 'treasury'
    assert f('DFC_MI', '6.03.04', 'ACOES EM TESOURARIA') == 'buyback'
    assert f('DFC_MI', '6.03.04', '(COMPRA) VENDA DE ACOES EM TESOURARIA') == 'treasury'


def test_a_direct_consolidated_cash_flow_is_not_added_to_the_indirect_individual_one():
    ref = '2025-12-31'
    flow = lambda total: [line(ref, '2025-01-01', ref, '6.01', 'Caixa Líquido Atividades Operacionais', total),
                          line(ref, '2025-01-01', ref, '6.03.04', 'Juros sobre o Capital Próprio Pagos', -124)]
    ytd = {}
    zipped = archive('dfp', 2025, net(ref, 400), *balance(ref, 9000, 1010), [(ref, 1000, 0)], individual={'DFC_MI': flow(50)}, consolidated={'DFC_MD': flow(70)})
    cvm_fundamentals._read(zipped, 'dfp', 2025, '62144175000120', None, ytd, {}, {})
    assert ytd[ref]['dividends'] == -124_000 and ytd[ref]['operatingCash'] == 70_000


def test_buybacks_netted_against_sales_are_unknown():
    settled = lambda **v: cvm_fundamentals._settle({'2025-12-31': v})['2025-12-31'].get('buyback')
    assert settled(buyback=-2.7) == -2.7 and settled() is None
    assert settled(buyback=-19.0, treasury=-0.1) == -19.0  # a trace beside the purchases
    ytd = {f'2025-{e}': {'operatingCash': 1.0, **d} for e, d in (('03-31', {'buyback': -2.0}), ('06-30', {'buyback': -2.0, 'treasury': -475.0}))}
    rows = cvm_fundamentals._build(cvm_fundamentals._quarterly(ytd), {}, {})
    assert [r['buyback'] for r in rows] == [2.0, None]
    assert settled(buyback=59.0) != settled(buyback=59.0)  # a "purchase" that brought money in


def test_dividends_stated_gross_of_their_tax_count():
    f = lambda desc: cvm_fundamentals._field('DFC_MI', '6.03.04', desc)
    assert f('PAGAMENTO DE DIVIDENDOS E JCP BRUTO DE IMPOSTO DE RENDA') == 'dividends'
    assert f('PAGAMENTO DE JUROS SOBRE O CAPITAL PROPRIO E IMPOSTO DE RENDA') == 'dividends'
    assert f('DIVIDENDOS PAGOS (CONTROLADORES E NAO CONTROLADORES)') == 'dividends'
    assert f('DIVIDENDOS PAGOS A ACIONISTAS NAO CONTROLADORES') is None
    assert f('IMPOSTO DE RENDA NA FONTE DO JUROS SOBRE CAPITAL PROPRIO PAGOS') is None


def test_a_year_of_negative_capex_is_unknown_in_the_table():
    row, flows = {'end': date(2025, 12, 31)}, {'operatingCash': 10.0, 'capex': -4.0, 'freeCash': 14.0}
    year = asset_market._table_row(row, flows, None)
    assert year['capex'] is None and year['freeCash'] is None
    quarter = asset_market._table_row(row, flows, None, quarterly=True)  # one quarter may take back part of the year
    assert quarter['capex'] == 4.0 and quarter['freeCash'] == 14.0


def test_annual_growth_finds_the_year_five_years_back_by_date():
    rows = [{'end': date(y, 12, 31), 'revenue': 100.0 * 2 ** ((y - 2015) / 5)} for y in (2015, 2017, 2018, 2019, 2020)]
    m = asset_market.metrics_at(rows, len(rows) - 1, None, None, None, annual=True)
    assert round(m['cagrRevenue5y'], 6) == round((2 ** (1 / 5) - 1) * 100, 6)
    assert asset_market.metrics_at(rows[1:], 3, None, None, None, annual=True)['cagrRevenue5y'] is None


OTHER = '11.111.111/0001-11'


def two_company_archive(kind, year, refs, value):
    """One archive with two companies' filings, as CVM publishes them."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr(f'{kind}_cia_aberta_{year}.csv', 'CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM\n'
                   + '\n'.join(f'{c};{r};1;X;1' for c in (CNPJ, OTHER) for r in refs))
        dre = [line(r, r[:4] + '-01-01', r, '3.11', 'Lucro ou Prejuízo Líquido Consolidado do Período', (value + i) * k, cnpj=c)
               for i, r in enumerate(refs) for k, c in ((1, CNPJ), (2, OTHER))]
        bpa = [line(r, '', r, '1', 'Ativo Total', 9000 * k, cnpj=c) for r in refs for k, c in ((1, CNPJ), (2, OTHER))]
        z.writestr(f'{kind}_cia_aberta_DRE_con_{year}.csv', HEAD + '\n' + '\n'.join(dre))
        z.writestr(f'{kind}_cia_aberta_BPA_con_{year}.csv', HEAD + '\n' + '\n'.join(bpa))
    buffer.seek(0)
    return zipfile.ZipFile(buffer)


class Fresh:
    """An archive that opens anew on each read, as the files on disk do."""
    def __init__(self, build):
        self.build = build
    def __enter__(self):
        self.zipped = self.build()
        return self.zipped
    def __exit__(self, *exc):
        self.zipped.close()


def test_one_pass_reads_every_company_like_one_at_a_time(archives):
    def fill():
        archives['dfp'] = {y: Fresh(lambda y=y: two_company_archive('dfp', y, [f'{y}-12-31'], 100 * (y - 2015))) for y in range(2017, 2026)}
        archives['itr'] = {y: Fresh(lambda y=y: two_company_archive('itr', y, [f'{y}-03-31', f'{y}-06-30', f'{y}-09-30'], 10)) for y in (2025, 2026)}
    today = date(2026, 12, 16)
    fill()
    found, complete = cvm_fundamentals.read_all({'62144175000120', '11111111000111'}, today)
    assert complete == {'quarterly': False, 'annual': False}  # the 2026 DFP is missing for another reason than a 404
    fill()
    alone_quarters, _ = cvm_fundamentals.quarters(None, CNPJ, today)
    assert found['quarterly']['62144175000120'] == alone_quarters
    # Every year's own filing is read, so each year has its own numbers.
    annual = found['annual']['62144175000120']
    assert [(r['end'].year, r['netIncome']) for r in annual] == [(y, 100 * (y - 2015) * 1000) for y in range(2017, 2026)]
    # The other company's own numbers, twice as large, never mix with the first one's.
    assert [r['netIncome'] for r in found['annual']['11111111000111']] == [2 * r['netIncome'] for r in annual]
    assert [r['assets'] for r in found['quarterly']['11111111000111']] == [2 * r['assets'] for r in alone_quarters]


def test_rows_round_trip_through_the_database_format():
    rows = [{'end': date(2025, 12, 31), 'revenue': 1.5, 'eps': float('nan'), 'shares': None}]
    assert cvm_fundamentals._decode(__import__('json').loads(cvm_fundamentals._encode(rows))) == \
        [{'end': date(2025, 12, 31), 'revenue': 1.5, 'eps': None, 'shares': None}]


def test_a_first_visit_reads_the_nightly_rows_without_waiting(monkeypatch):
    import importlib
    module = importlib.reload(cvm_fundamentals)  # the conftest stubs rows_for; this test needs the real one
    rows = [{'end': date(2025, 12, 31), 'revenue': 1.0}]
    started = []
    monkeypatch.setattr(module, 'stored', lambda symbol, kind: (rows, False))
    monkeypatch.setattr(module.threading, 'Thread', lambda *a, **k: started.append(k) or None)
    assert module.rows_for('WEGE3', 'annual') == rows
    assert module.partial('WEGE3', 'annual') is True and not started
    module.forget('WEGE3')
    monkeypatch.setattr(module, 'stored', lambda symbol, kind: None)
    monkeypatch.setattr(module.threading, 'Thread', lambda *a, **k: type('T', (), {'start': lambda self: started.append(k)})())
    assert module.rows_for('WEGE3', 'annual') is None and started  # nothing kept yet: CVM is read in the background


def test_only_this_years_archive_may_be_missing(monkeypatch):
    import cvm_financials
    from agents import cvm_itr
    class Missing(OSError):
        response = type('R', (), {'status_code': 404})()
    def absent(year):
        raise Missing()
    monkeypatch.setattr(cvm_itr, '_archive', absent)
    monkeypatch.setattr(cvm_financials, 'archive', absent)
    found, complete = cvm_fundamentals.read_all({'62144175000120'}, date(2026, 12, 16))
    # Last year's archives answering 404 leave a gap, so neither kind reads as complete.
    assert found == {'quarterly': {}, 'annual': {}} and complete == {'quarterly': False, 'annual': False}


def test_capex_lines_however_they_are_worded():
    f = cvm_fundamentals._field
    for name in ('AQUISICAO DE IMOBILIZADO', 'IMOBILIZADO', 'ATIVO INTANGIVEL', 'APLICACOES NO IMOBILIZADO', 'ADICOES AO INTANGIVEL'):
        assert f('DFC_MI', '6.02.01', name) == 'capex', name
    for name in ('VENDA DE IMOBILIZADO', 'RECEBIMENTO PELA ALIENACAO DE ATIVO IMOBILIZADO', 'APLICACOES FINANCEIRAS'):
        assert f('DFC_MI', '6.02.03', name) is None, name


def test_capex_counts_outflows_only():
    # WEG files its investments as bare "Imobilizado" and "Intangível"; a positive line is money coming in.
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('dfp_cia_aberta_2025.csv', f'CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM\n{CNPJ};2025-12-31;1;WEG;5410')
        z.writestr('dfp_cia_aberta_DFC_MI_con_2025.csv', HEAD + '\n' + '\n'.join([
            line('2025-12-31', '2025-01-01', '2025-12-31', '6.01', 'Caixa Líquido Atividades Operacionais', 6451),
            line('2025-12-31', '2025-01-01', '2025-12-31', '6.02.01', 'Imobilizado', -1800),
            line('2025-12-31', '2025-01-01', '2025-12-31', '6.02.02', 'Intangível', -200),
            line('2025-12-31', '2025-01-01', '2025-12-31', '6.02.05', 'Imobilizado', 40)]))
    buffer.seek(0)
    ytd, stocks, shares = {}, {}, {}
    cvm_fundamentals._read(zipfile.ZipFile(buffer), 'dfp', 2025, '62144175000120', None, ytd, stocks, shares)
    row = cvm_fundamentals._build(ytd, stocks, shares)[0]
    assert row['capex'] == 2000 * 1000 and row['freeCash'] == (6451 - 2000) * 1000


def test_diluted_earnings_lower_eps_and_raise_pe():
    rows = [{'end': date(2025, 12, 31), 'netIncome': 100.0, 'dilution': 0.98, 'equity': 500.0}]
    m = asset_market.metrics_at(rows, 0, 10.0, 50.0, None, annual=True)
    assert m['eps'] == pytest.approx(100 * 0.98 / 50) and m['pe'] == pytest.approx(500 / 98)
    assert cvm_fundamentals._field('DRE', '3.99.02.01', 'ON') == 'epsDiluted'
    assert cvm_fundamentals._dilution(2.0, 1.96) == pytest.approx(0.98) and cvm_fundamentals._dilution(2.0, None) == 1.0


def test_a_loss_is_not_diluted():
    rows = [{'end': date(2025, 12, 31), 'netIncome': -100.0, 'dilution': 0.98, 'equity': 500.0}]
    assert asset_market.metrics_at(rows, 0, 10.0, 50.0, None, annual=True)['eps'] == pytest.approx(-2.0)
    assert asset_market.diluted_net(-5.0, 0.9) == -5.0 and asset_market.diluted_net(5.0, 0.9) == pytest.approx(4.5)


def test_kept_rows_carry_the_rules_they_were_read_under():
    kept = json.loads(cvm_fundamentals._encode([{'end': date(2025, 12, 31), 'revenue': 1.0}]))
    assert kept[0]['rules'] == cvm_fundamentals.RULES_CHANGED_AT
    assert cvm_fundamentals._decode(kept) == [{'end': date(2025, 12, 31), 'revenue': 1.0}]


def test_ev_over_free_cash_flow():
    rows = [{'end': date(2025, 12, 31), 'netIncome': 100.0, 'operatingCash': 300.0, 'capex': 100.0, 'freeCash': 200.0,
             'debt': 600.0, 'cash': 100.0, 'equity': 500.0}]
    m = asset_market.metrics_at(rows, 0, 10.0, 50.0, None, annual=True)
    assert m['evFcl'] == pytest.approx((500 + 500) / 200) and m['pFcl'] == pytest.approx(500 / 200)
    rows[0]['freeCash'] = -5.0
    assert asset_market.metrics_at(rows, 0, 10.0, 50.0, None, annual=True)['evFcl'] is None


def test_quarterly_lines_carry_the_fiscal_quarter():
    line = asset_market._table_row({'end': date(2026, 9, 30)}, {}, None, quarterly=True)
    assert (line['fiscalYear'], line['fiscalQuarter']) == (2026, 3)
    line = asset_market._table_row({'end': date(2026, 11, 27), 'fiscalYear': 2027, 'fiscalQuarter': 1}, {}, None, quarterly=True)
    assert (line['fiscalYear'], line['fiscalQuarter']) == (2027, 1)
    assert 'fiscalYear' not in asset_market._table_row({'end': date(2025, 12, 31)}, {}, None)


def test_cvm_files_in_iso_8859_1_keep_their_accents(archives):
    # CVM writes its files in ISO-8859-1. Read as UTF-8, "Patrimônio Líquido" and "Empréstimos e Financiamentos"
    # didn't match, so equity and debt were empty for every company, and "Sócios Não Controladores" lost its "NAO" and
    # overwrote the parent company's earnings (Vivara's 2022 net income read as zero).
    ref = '2025-12-31'
    dre = [line(ref, '2025-01-01', ref, '3.01', 'Receita de Venda de Bens e/ou Serviços', 3000),
           line(ref, '2025-01-01', ref, '3.11', 'Lucro/Prejuízo Consolidado do Período', 620),
           line(ref, '2025-01-01', ref, '3.11.01', 'Atribuído a Sócios da Empresa Controladora', 600),
           line(ref, '2025-01-01', ref, '3.11.02', 'Atribuído a Sócios Não Controladores', 20)]
    bpa = [line(ref, '', ref, '1', 'Ativo Total', 4700)]
    bpp = [line(ref, '', ref, '2.01', 'Passivo Circulante', 840),
           line(ref, '', ref, '2.01.04', 'Empréstimos e Financiamentos', 150),
           line(ref, '', ref, '2.02.01', 'Empréstimos e Financiamentos', 400),
           line(ref, '', ref, '2.03', 'Patrimônio Líquido Consolidado', 3050),
           line(ref, '', ref, '2.03.09', 'Participação dos Acionistas Não Controladores', 50)]
    archives['dfp'] = {2025: archive('dfp', 2025, dre, bpa, bpp, [(ref, 1000, 0)], encoding='latin-1')}
    rows, _ = cvm_fundamentals.years(None, CNPJ, date(2026, 3, 1))
    last = rows[-1]
    assert last['end'] == date(2025, 12, 31)
    assert last['netIncome'] == 600000
    assert last['equity'] == 3000000
    assert last['debt'] == 550000
    assert last['currentLiabilities'] == 840000


def test_cvm_csv_reads_both_encodings():
    import cvm_csv
    text = 'CD_CONTA;DS_CONTA\n2.03;Patrimônio Líquido\n'
    for data in (text.encode('latin-1'), b'\xef\xbb\xbf' + text.encode('utf-8')):
        assert list(cvm_csv.dict_rows(io.BytesIO(data))) == [{'CD_CONTA': '2.03', 'DS_CONTA': 'Patrimônio Líquido'}]


def test_parent_earnings_left_at_zero_use_the_total(archives):
    # Some filers leave the fixed "parent company's share" line at zero and state only the total, with an EPS of zero.
    ref = '2025-12-31'
    dre = [line(ref, '2025-01-01', ref, '3.01', 'Receita', 3000),
           line(ref, '2025-01-01', ref, '3.11', 'Lucro/Prejuízo Consolidado do Período', 620),
           line(ref, '2025-01-01', ref, '3.11.01', 'Atribuído a Sócios da Empresa Controladora', 0),
           line(ref, '2025-01-01', ref, '3.11.02', 'Atribuído a Sócios Não Controladores', 0),
           line(ref, '2025-01-01', ref, '3.99.01.01', 'ON', 0)]
    b = balance(ref, 4700, 3010)
    archives['dfp'] = {2025: archive('dfp', 2025, dre, *b, [(ref, 1000, 0)], encoding='latin-1')}
    last = cvm_fundamentals.years(None, CNPJ, date(2026, 3, 1))[0][-1]
    assert last['netIncome'] == 620000
    assert last['eps'] == pytest.approx(620)


def test_a_consolidated_statement_of_zeros_reads_the_individual_one(archives):
    ref = '2025-12-31'
    zeros = [line(ref, '2025-01-01', ref, '3.01', 'Receita', 0), line(ref, '2025-01-01', ref, '3.11', 'Lucro/Prejuízo Consolidado do Período', 0)]
    individual = [line(ref, '2025-01-01', ref, '3.01', 'Receita', 3000),
                  line(ref, '2025-01-01', ref, '3.11', 'Lucro/Prejuízo do Período', 500)]
    b = balance(ref, 4700, 3010)
    archives['dfp'] = {2025: archive('dfp', 2025, zeros, *b, [(ref, 1000, 0)], encoding='latin-1', individual={'DRE': individual})}
    last = cvm_fundamentals.years(None, CNPJ, date(2026, 3, 1))[0][-1]
    assert last['revenue'] == 3000000 and last['netIncome'] == 500000
    assert last['equity'] == 3000000  # the consolidated balance sheet has figures, so it is the one read


def test_a_zero_consolidated_year_beside_a_filled_comparative_reads_the_individual_one(archives):
    # TIM's 2024 annual filing: the consolidated statement is zero for 2024 but has figures for 2023.
    ref, prior = '2024-12-31', '2023-12-31'
    con = [line(ref, '2024-01-01', ref, '3.01', 'Receita', 0), line(ref, '2023-01-01', prior, '3.01', 'Receita', 2000),
           line(ref, '2024-01-01', ref, '3.11', 'Lucro/Prejuízo Consolidado do Período', 0),
           line(ref, '2023-01-01', prior, '3.11', 'Lucro/Prejuízo Consolidado do Período', 300)]
    individual = [line(ref, '2024-01-01', ref, '3.01', 'Receita', 2500), line(ref, '2023-01-01', prior, '3.01', 'Receita', 1),
                  line(ref, '2024-01-01', ref, '3.11', 'Lucro/Prejuízo do Período', 400)]
    b = balance(ref, 4700, 3010)
    archives['dfp'] = {2024: archive('dfp', 2024, con, *b, [(ref, 1000, 0)], encoding='latin-1', individual={'DRE': individual})}
    rows = {r['end']: r for r in cvm_fundamentals.years(None, CNPJ, date(2025, 3, 1))[0]}
    assert rows[date(2024, 12, 31)]['revenue'] == 2500000 and rows[date(2024, 12, 31)]['netIncome'] == 400000
    assert rows[date(2023, 12, 31)]['revenue'] == 2000000  # the filled consolidated comparative stays


def test_a_count_in_thousands_is_found_by_the_eps_in_the_individual_statement_or_the_nearest_period(archives):
    # Vale states its share count in thousands and its EPS only in the individual statement in some filings;
    # the third quarter has no EPS anywhere and follows the second.
    eps = lambda ref, value: line(ref, ref[:4] + '-01-01', ref, '3.99.01.01', 'ON', value)
    con = net('2026-03-31', 100) + net('2026-06-30', 300) + net('2026-09-30', 450) + [eps('2026-03-31', 0)]
    individual = [eps('2026-03-31', 0.1), line('2026-03-31', '2026-01-01', '2026-03-31', '3.99.01.02', 'PN', 0.2), eps('2026-06-30', 0.3)]
    archives['dfp'] = {}
    archives['itr'] = {2026: archive('itr', 2026, con, *balance('2026-09-30', 9000, 1010),
                                     [('2026-03-31', 1000, 0), ('2026-06-30', 1000, 0), ('2026-09-30', 1000, 0)],
                                     individual={'DRE': individual})}
    rows = cvm_fundamentals.quarters(None, CNPJ, date(2026, 12, 16))[0]
    assert [r['shares'] for r in rows] == [1_000_000] * 3
    assert rows[0]['eps'] == pytest.approx(0.1) and rows[-1]['eps'] == pytest.approx(0.15)


def test_counts_in_thousands_follow_the_other_series_and_carry_back_year_by_year():
    # Vale: every annual filing states the count in thousands, the quarters were set right by their EPS.
    row = lambda end, shares, net=1000.0: {'end': date.fromisoformat(end), 'shares': shares, 'sharesOn': shares, 'sharesPn': None, 'netIncome': net, 'eps': net / shares}
    annual = [row('2023-12-31', 4300.0), row('2024-12-31', 4270.0), row('2025-12-31', 4269.0)]
    quarterly = [row('2025-03-31', 4_269_000.0), row('2025-06-30', 4_268_000.0)]
    cvm_fundamentals._reconcile(quarterly, annual)
    assert [r['shares'] for r in annual] == [4_300_000, 4_270_000, 4_269_000]
    assert annual[0]['sharesOn'] == 4_300_000 and annual[-1]['eps'] == pytest.approx(1000 / 4_269_000)
    assert [r['shares'] for r in quarterly] == [4_269_000, 4_268_000]
    # A real change, like a 1 for 5 split, is left alone.
    split = [row('2026-03-31', 700.0), row('2026-06-30', 3500.0)]
    assert [r['shares'] for r in cvm_fundamentals._reconcile(split)[0]] == [700, 3500]


def test_a_series_left_in_thousands_follows_todays_count_from_the_quote_provider(monkeypatch):
    # Minasmáquinas states 37 thousand shares in every filing and no EPS: today's count of 37 million tells the scale.
    annual = [{'end': date(2025, 12, 31), 'revenue': 400.0, 'netIncome': 41_000_000.0, 'equity': 900.0, 'shares': 37_000.0, 'sharesOn': 20_000.0, 'sharesPn': 17_000.0}]
    monkeypatch.setattr(cvm_fundamentals, 'rows_for', lambda symbol, kind='quarterly': annual)
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', lambda *a, **k: {'source': 'brapi', 'points': [{'time': '2025-12-30', 'close': 5.0}]})
    assert asset_market.statement_table('MMAQ4', 'annual', 36_000_000)['rows'][0]['eps'] == pytest.approx(41 / 37)
    assert annual[0]['shares'] == 37_000  # the cached rows stay as read
    assert asset_market.in_shares(annual, 37_000)[0]['shares'] == 37_000  # a count that matches is left alone


def before(rows):
    """The same period a year earlier, as a filing states it for comparison."""
    out = []
    for row in rows:
        cells = row.split(';')
        for i in (9, 10):
            cells[i] = cells[i] and str(int(cells[i][:4]) - 1) + cells[i][4:]
        out.append(';'.join(cells).replace('ÚLTIMO', 'PENÚLTIMO'))
    return out


def test_twelve_quarters_and_the_ones_a_year_before(archives):
    def itr(y):
        refs = [(f'{y}-{d}', (y - 2020) * n) for n, d in enumerate(('03-31', '06-30', '09-30'), 1)]
        rows = [x for ref, value in refs for x in net(ref, value)]
        return archive('itr', y, rows + before(rows), *balance(f'{y}-09-30', 8000, 900), [])
    archives['itr'] = {y: itr(y) for y in range(2022, 2027)}
    year = lambda y: net(f'{y}-12-31', (y - 2020) * 4)
    archives['dfp'] = {y: archive('dfp', y, year(y) + before(year(y)), *balance(f'{y}-12-31', 9000, 1010), []) for y in range(2022, 2026)}
    rows, _ = cvm_fundamentals.quarters(None, CNPJ, date(2026, 12, 16))
    ends = [r['end'] for r in rows]
    assert len(rows) == 20 and ends[0] == date(2021, 12, 31) and ends[-1] == date(2026, 9, 30)
    assert all(shown.replace(year=shown.year - 1) in ends for shown in ends[-12:])
    # The oldest one is only in the next year's filings, as the year before; every other comes from its own.
    assert [r['netIncome'] for r in rows] == [2000] + [(r['end'].year - 2020) * 1000 for r in rows[1:]]


def test_a_quarter_never_filed_comes_whole_from_the_next_years_comparison(archives):
    # Listed in the second half of 2025: its first own filing is September's, on another basis than 2026 states 2025.
    itr26 = [x for ref, value in (('2026-03-31', 110), ('2026-06-30', 230), ('2026-09-30', 360)) for x in net(ref, value)]
    stated = [x for ref, value in (('2026-03-31', 80), ('2026-06-30', 170), ('2026-09-30', 270)) for x in before(net(ref, value))]
    archives['itr'] = {2025: archive('itr', 2025, net('2025-09-30', 300), *balance('2025-09-30', 8000, 900), []),
                       2026: archive('itr', 2026, itr26 + stated, *balance('2026-09-30', 9000, 1000), [])}
    archives['dfp'] = {2025: archive('dfp', 2025, net('2025-12-31', 400), *balance('2025-12-31', 9000, 1010), [])}
    rows, _ = cvm_fundamentals.quarters(None, CNPJ, date(2026, 12, 16))
    # September is 270 less 170, both as stated in 2026, never 300 less 170; December is 400 less 300, both as first filed.
    assert [(r['end'].isoformat(), r['netIncome']) for r in rows[:4]] == [
        ('2025-03-31', 80000), ('2025-06-30', 90000), ('2025-09-30', 100000), ('2025-12-31', 100000)]


def test_a_year_that_closes_in_february_has_its_quarters():
    # Camil: March to February, and May of 2026 is its first quarter of 2026.
    ytd = {'2026-02-28': {'_start': '2025-03-01', 'revenue': 100.0}, '2025-11-30': {'_start': '2025-03-01', 'revenue': 70.0},
           '2026-05-31': {'_start': '2026-03-01', 'revenue': 30.0}, '2026-08-31': {'_start': '2026-03-01', 'revenue': 65.0}}
    rows = cvm_fundamentals._build(cvm_fundamentals._quarterly(ytd), {}, {})
    assert [(r['revenue'], r['fiscalYear'], r['fiscalQuarter']) for r in rows] == [(30, 2025, 4), (30, 2026, 1), (35, 2026, 2)]


def test_a_year_filed_as_its_last_month_is_not_a_quarter():
    assert cvm_fundamentals._quarterly({'2024-12-31': {'_start': '2024-12-01', 'revenue': 8909.0}}) == {}


def test_a_line_is_zero_only_near_a_filing_that_states_it():
    ytd = {f'{y}-03-31': {'operatingCash': 5.0} for y in (2022, 2024, 2026)}
    ytd['2022-03-31']['capex'] = -1.0
    out = cvm_fundamentals._quarterly(ytd)
    assert out['2024-03-31']['capex'] == 0 and 'capex' not in out['2026-03-31']


def test_the_oldest_of_ten_years_has_one_to_compare_with():
    assert cvm_fundamentals._oldest_year(date(2026, 12, 16)) == 2015  # 2016 to 2025 shown
    assert cvm_fundamentals._oldest_year(date(2027, 2, 1)) == 2015  # 2026's filings aren't out yet
    assert cvm_fundamentals._oldest_year(date(2027, 4, 1)) == 2016


def filing(ref, value, start=None, quarter=None, code='3.01', desc='Receita de Venda de Bens e/ou Serviços'):
    """A line of the year to date and, when given, of the quarter alone, as the second and third quarters state both."""
    out = [line(ref, start or ref[:4] + '-01-01', ref, code, desc, value)]
    if quarter is not None:
        out.append(line(ref, f'{ref[:4]}-{int(ref[5:7]) - 2:02d}-01', ref, code, desc, quarter))
    return out


def result(ref, value, **more):
    return filing(ref, value, code='3.11', desc='Lucro/Prejuízo Consolidado do Período', **more)


def test_the_change_over_a_year_is_measured_against_the_year_the_company_restated(archives):
    # Motiva sold its airports: 1Q26 states 1Q25 at 3,904, and 1Q25 was filed with 4,595.9.
    archives['dfp'] = {}
    archives['itr'] = {2025: archive('itr', 2025, filing('2025-03-31', 4595.9) + result('2025-03-31', 539), *balance('2025-03-31', 1, 1), []),
                       2026: archive('itr', 2026, filing('2026-03-31', 4376) + result('2026-03-31', 643)
                                     + before(filing('2026-03-31', 3904) + result('2026-03-31', 549)), *balance('2026-03-31', 1, 1), [])}
    first, last = cvm_fundamentals.quarters(None, CNPJ, date(2026, 5, 16))[0]
    assert first['revenue'] == pytest.approx(4595900) and 'yearAgo' not in first  # the quarter keeps the number it was filed with
    assert last['yearAgo'] == {'revenue': 3904000, 'netIncome': 549000}
    assert cvm_fundamentals._decode(json.loads(cvm_fundamentals._encode([last])))[0]['yearAgo'] == last['yearAgo']
    shown = asset_market._table_row(last, {k: last.get(k) for k in asset_market.TABLE_FLOWS}, None, quarterly=True)
    assert shown['yearAgo'] == {'revenue': 3904000, 'netIncome': 549000, 'netMargin': pytest.approx(100 * 549 / 3904)}


def test_the_same_numbers_a_year_later_say_nothing(archives):
    archives['dfp'] = {}
    archives['itr'] = {2025: archive('itr', 2025, filing('2025-03-31', 500), *balance('2025-03-31', 1, 1), []),
                       2026: archive('itr', 2026, filing('2026-03-31', 600) + before(filing('2026-03-31', 500)), *balance('2026-03-31', 1, 1), [])}
    assert not any('yearAgo' in r for r in cvm_fundamentals.quarters(None, CNPJ, date(2026, 5, 16))[0])


@pytest.mark.parametrize('stated, individual', [
    (656.3, False),  # Vivara's 2Q26 left 2024's numbers in the column of 2025
    (0, False),      # the banks left 2024 at zero in 2025
    (300, True)])    # the parent company alone, beside a consolidated quarter
def test_a_wrong_column_of_the_year_before_is_left_out(archives, stated, individual):
    first = lambda y, v: filing(f'{y}-03-31', v) + balance(f'{y}-03-31', 1, 1)[0][:0]
    last = before(filing('2026-03-31', stated))
    archives['dfp'] = {}
    archives['itr'] = {2024: archive('itr', 2024, first(2024, 656.3), *balance('2024-03-31', 1, 1), []),
                       2025: archive('itr', 2025, first(2025, 761), *balance('2025-03-31', 1, 1), []),
                       2026: archive('itr', 2026, first(2026, 833.1) + ([] if individual else last), *balance('2026-03-31', 1, 1), [],
                                     individual={'DRE': last} if individual else None)}
    rows = cvm_fundamentals.quarters(None, CNPJ, date(2026, 5, 16))[0]
    assert [r['revenue'] for r in rows] == pytest.approx([656300, 761000, 833100]) and not any('yearAgo' in r for r in rows)


def test_a_quarter_is_the_one_the_filing_states_when_the_basis_moves_within_the_year(archives):
    # Hapvida in 3Q26: 8,317 for the quarter, and the nine months less the first six give 21,917.7.
    archives['dfp'] = {2025: archive('dfp', 2025, filing('2025-12-31', 30000), *balance('2025-12-31', 1, 1), [])}
    archives['itr'] = {2025: archive('itr', 2025, filing('2025-09-30', 22000), *balance('2025-09-30', 1, 1), []),
                       2026: archive('itr', 2026, filing('2026-03-31', 1391.8) + filing('2026-06-30', 2610.6, quarter=1218.8)
                                     + filing('2026-09-30', 24528.3, quarter=8317), *balance('2026-09-30', 1, 1), [])}
    rows = cvm_fundamentals.quarters(None, CNPJ, date(2026, 12, 16))[0]
    assert [r['revenue'] for r in rows] == pytest.approx([8000000, 1391800, 1218800, 8317000])
    assert asset_market._ttm(rows, 3, 'revenue') == pytest.approx(8000000 + 24528300)  # the year to date still adds up


def test_a_slip_in_the_quarters_own_column_is_not_taken():
    # Alpark's 3Q26 turned the sign of its taxes; Biomm's 2Q26 has a column that adds up.
    whole = {'ebit': 30.0, 'financialResult': -10.0, 'taxes': -5.0, 'netTotal': 15.0}
    quarter = dict(whole)
    cvm_fundamentals._as_stated(quarter, {**whole, '_quarter': {**whole, 'taxes': 5.0, 'netTotal': 25.0}})
    assert quarter == whole
    cvm_fundamentals._as_stated(quarter, {**whole, '_quarter': {**whole, 'ebit': 40.0}})  # doesn't add up
    assert quarter == whole
    cvm_fundamentals._as_stated(quarter, {**whole, '_quarter': {**whole, 'ebit': 40.0, 'netTotal': 25.0}})
    assert (quarter['ebit'], quarter['netTotal'], quarter['_moved']) == (40, 25, {'ebit': -10, 'netTotal': -10})


@pytest.mark.parametrize('start', ['2017-12-01', '2017-01-31'])
def test_a_year_typed_with_a_wrong_start_is_whole(archives, start):
    # Gafisa's 2017 "starts" on December 1st and Schulz's 2018 on January 31st; both closed the year before.
    ref = '2017-12-31'
    typed = filing(ref, 608.8, start=start)
    held, owed = balance(ref, 5, 5)
    archives['dfp'] = {2017: archive('dfp', 2017, typed + before(filing(ref, 915.7)), held + before(held), owed, [])}
    rows = cvm_fundamentals.years(None, CNPJ, date(2018, 3, 1))[0]
    assert [(r['end'].year, r['revenue']) for r in rows] == [(2016, pytest.approx(915700)), (2017, pytest.approx(608800))]
    # A company with no year before it did open in December: its few weeks are not a year.
    archives['dfp'] = {2017: archive('dfp', 2017, typed, held, owed, [])}
    assert [r['revenue'] for r in cvm_fundamentals.years(None, CNPJ, date(2018, 3, 1))[0]] == [None]


def test_february_closes_on_the_28th_or_the_29th():
    # Camil: 2020 ended on February 29th, and its next filing states it for comparison.
    year = lambda end, start, v: {end: {'_start': start, 'revenue': v}}
    own = {**year('2019-02-28', '2018-03-01', 4.0), **year('2020-02-29', '2019-03-01', 5.0), **year('2021-02-28', '2020-03-01', 7.0)}
    rows = cvm_fundamentals._full_years(own, {}, {}, year('2020-02-29', '2019-03-01', 5.0), {}, 2011)
    assert [r['end'].isoformat() for r in rows] == ['2019-02-28', '2020-02-29', '2021-02-28']
    assert [r['end'].isoformat() for r in cvm_fundamentals._full_years(year('2024-02-28', '2023-03-01', 9.0), {}, {}, year('2024-02-29', '2023-03-01', 9.0), {}, 2011)] == ['2024-02-28']


def test_a_cash_flow_filed_in_totals_is_opened_by_the_next_filing():
    # Grupo Mateus's 2020, its first annual filing, states the cash flow in totals; 2021's opens the same year.
    scope = {'DRE': 'con', 'DFC_MI': 'con'}
    own = lambda **more: {'2020-12-31': {'revenue': 12397.0, 'ebit': 869.7, 'operatingCash': -234.2, '_scope': scope, **more}}
    later = {'2020-12-31': {'revenue': 12397.0, 'ebit': 869.7, 'operatingCash': -234.2, 'da': 192.0, 'capex': -641.4, '_scope': scope}}
    rows = own()
    cvm_fundamentals._complete(rows, later)
    assert (rows['2020-12-31']['da'], rows['2020-12-31']['capex']) == (192, -641.4)
    for other in ({'revenue': 900.0}, {'_scope': {'DRE': 'ind', 'DFC_MI': 'ind'}}):  # another company's size, or the parent alone
        rows = own(**other)
        cvm_fundamentals._complete(rows, later)
        assert 'da' not in rows['2020-12-31'] and 'capex' not in rows['2020-12-31']


def test_banks_state_income_tax_in_two_lines(archives):
    ref = '2018-12-31'
    tax = [line(ref, '2018-01-01', ref, '3.08', 'Provisão para IR e Contribuição Social', -145021),
           line(ref, '2018-01-01', ref, '3.08.01', 'Provisão para Imposto de Renda', -90000), line(ref, '2018-01-01', ref, '3.09', 'IR Diferido', -10628)]
    archives['dfp'] = {2018: archive('dfp', 2018, net(ref, 100) + tax, *balance(ref, 5, 5), [])}
    assert cvm_fundamentals.years(None, CNPJ, date(2019, 3, 1))[0][-1]['taxes'] == -155649000


def test_capex_named_by_the_group_of_assets():
    for desc in ('Aquisição de ativos fixos', 'Adições ao permanente', 'Aquisição de Imobilzado de Uso'):
        assert cvm_fundamentals._field('DFC_MI', '6.02.07', cvm_fundamentals._plain(desc)) == 'capex'
    # Iguatemi's line holds stakes in malls too, which no other company's capex counts.
    for desc in ('Aquisições de Ativo Não Circulante', 'Aquisição de propriedades para investimento', 'Venda de ativo permanente', 'Aquisição de investimentos', 'Baixa de imobilzado e intangível', 'Resultado na baixa de ativo não circulante'):
        assert cvm_fundamentals._field('DFC_MI', '6.02.07', cvm_fundamentals._plain(desc)) is None


def test_a_line_repeated_in_cvms_file_counts_once(archives):
    # Automob's 2023 (and Auau's, three times over) comes with every line twice.
    ref = '2023-12-31'
    cash = [line(ref, '2023-01-01', ref, '6.01', 'Caixa Líquido Atividades Operacionais', 500), line(ref, '2023-01-01', ref, '6.01.01.02', 'Depreciação e amortização', 37),
            line(ref, '2023-01-01', ref, '6.02.02', 'Adições ao imobilizado', -100), line(ref, '2023-01-01', ref, '6.02.03', 'Adições ao intangível', -100)]
    archives['dfp'] = {2023: archive('dfp', 2023, net(ref, 100), *balance(ref, 5, 5), [], consolidated={'DFC_MI': cash * 2})}
    last = cvm_fundamentals.years(None, CNPJ, date(2024, 3, 1))[0][-1]
    assert (last['da'], last['capex'], last['freeCash']) == (37000, 200000, 300000)


def test_costs_netted_inside_the_revenue_account_come_back_out(archives):
    # Hapvida's 1Q26: 7,914.5 of insurance and 161.6 of services, less 6,684.4 of insurance expenses, filed as 1,391.8.
    ref = '2026-03-31'
    parts = [line(ref, '2026-01-01', ref, code, desc, value) for code, desc, value in (
        ('3.01.01', 'Receita de seguros', 7914.5), ('3.01.02', 'Despesa de seguros', -6684.4), ('3.01.03', 'Receita operacional líquida', 161.6))]
    archives['dfp'], archives['itr'] = {}, {2026: archive('itr', 2026, filing(ref, 1391.7) + parts, *balance(ref, 1, 1), [])}
    assert cvm_fundamentals.quarters(None, CNPJ, date(2026, 5, 16))[0][-1]['revenue'] == pytest.approx(8076100)
    # What a company's own line nets of taxes and returns stays netted.
    assert cvm_fundamentals._field('DRE', '3.01.02', 'DEDUCOES DA RECEITA') is None


@pytest.mark.parametrize('parent, minority, total, own, shown, whole', [
    (329.0, 0.0, -329.0, -329.0, -329.0, None),      # Americanas in 1Q26: the sign turned around
    (274.2, 125.1, 447.9, 322.9, 322.9, None),       # Eneva in 3Q26: 323 in its release
    (-0.6, -284.3, -284.8, -284.3, -284.3, None),    # OSX in 1Q26: the two shares swapped
    (0.0, 10.4, 322.4, 312.1, 312.1, None),          # Grupo Mateus in 3Q26: no parent's share
    (0.0, 0.0, 477.9, 348.6, 477.9, True),           # Klabin in 3Q25: nothing splits it, and its individual result follows other rules
    (2237.3, 0.0, 3006.7, 3027.9, 2237.3, None),     # Banco do Brasil in 3Q25: near isn't the same
    (1649.0, -272.1, 1921.1, 1649.0, 1649.0, None)])  # Cyrela states the minority's share with the other sign
def test_the_parents_share_is_told_by_its_own_result(parent, minority, total, own, shown, whole):
    values = {'netParent': parent, 'netMinority': minority, 'netTotal': total, 'netOwn': own}
    cvm_fundamentals._settle({'': values})
    assert values['netParent'] == pytest.approx(shown) and values.get('_whole') is whole and 'netOwn' not in values


def test_the_individual_statement_is_read_for_that_alone(archives):
    ref = '2026-03-31'
    share = lambda v: [line(ref, '2026-01-01', ref, '3.11.01', 'Atribuído a Sócios da Empresa Controladora', v)]
    archives['dfp'] = {}
    archives['itr'] = {2026: archive('itr', 2026, [], *balance(ref, 1, 1), [], consolidated={'DRE': filing(ref, 3088.0) + result(ref, -329.0) + share(329.0)},
                                     individual={'DRE': filing(ref, 12.0) + result(ref, -329.0)})}
    row = cvm_fundamentals.quarters(None, CNPJ, date(2026, 5, 16))[0][-1]
    assert (row['revenue'], row['netIncome']) == (3088000, -329000)


def test_a_total_is_never_less_another_filings_parent_share():
    # Klabin split its result in the half year and not in the nine months: the quarter is of the whole company.
    quarter = cvm_fundamentals._quarterly({'2026-06-30': {'netTotal': 100.0, 'netParent': 80.0}, '2026-03-31': {'netTotal': 40.0, 'netParent': 30.0},
                                           '2026-09-30': {'netTotal': 190.0, 'netParent': 0.0}})
    assert (quarter['2026-06-30']['netParent'], quarter['2026-09-30']['netParent']) == (50, 90)


def test_a_filing_left_at_zero_fills_no_period(archives):
    # The banks left 2024 at zero in 2025's filings.
    archives['dfp'] = {}
    zero = filing('2025-03-31', 0) + result('2025-03-31', 0)
    archives['itr'] = {2025: archive('itr', 2025, filing('2025-03-31', 500) + before(zero), *balance('2025-03-31', 1, 1), [])}
    assert [(r['end'], r['revenue']) for r in cvm_fundamentals.quarters(None, CNPJ, date(2025, 5, 16))[0]] == [(date(2025, 3, 31), 500000)]


def test_a_quarter_whose_filing_before_is_missing_is_its_own_column():
    ytd = {'2025-09-30': {'revenue': 300.0, 'netTotal': 30.0, 'da': 9.0, '_quarter': {'revenue': 110.0, 'netTotal': 12.0}}}
    quarter = cvm_fundamentals._quarterly(ytd)['2025-09-30']
    assert (quarter['revenue'], quarter['netTotal'], 'da' in quarter) == (110, 12, False)
    assert '2025-09-30' not in cvm_fundamentals._quarterly({'2025-09-30': {'revenue': 300.0}})


def motiva(nine_2024=15571.0, restated_2025=13605.0):
    """Motiva's years to date: 2025's annual filing leaves the airports out, of 2024 as well, and its nine months didn't."""
    scope = {'DRE': 'con', 'DFC_MI': 'con'}
    of = lambda **ends: {f'20{k[1:3]}-{k[3:5]}-{"31" if k[3:5] in ("03", "12") else "30"}': {'revenue': v, 'netTotal': v / 10, '_scope': scope} for k, v in ends.items() if v}
    own = of(d2403=4600.0, d2406=9900.0, d2409=15571.0, d2412=21783.8, d2503=4595.9, d2506=9258.2, d2509=15605.3, d2512=18850.6,
             d2603=4376.0, d2606=9203.0, d2609=14762.0)
    stated = of(d2409=nine_2024, d2412=18115.9, d2503=3904.0, d2506=7931.0, d2509=restated_2025)
    return own, stated


def test_the_last_quarter_is_never_a_year_less_nine_months_of_another_basis():
    own, stated = motiva()
    rows = {r['end'].isoformat()[:7]: r for r in cvm_fundamentals._quarter_rows(own, {}, {}, stated, {})}
    assert rows['2025-12']['revenue'] == pytest.approx(18850.6 - 13605.0)  # and not 3,245.3, beside quarters of 5,000
    # 18,115.9 less 15,571 is no quarter either, and the 6,212.8 filed for 4Q24 still has the airports: -15.6% would be false.
    assert rows['2025-12']['yearAgo'] == {'revenue': None, 'ebitda': None}
    assert cvm_fundamentals._decode(json.loads(cvm_fundamentals._encode([rows['2025-12']])))[0]['yearAgo'] == {'revenue': None, 'ebitda': None}
    assert rows['2024-12']['revenue'] == pytest.approx(21783.8 - 15571.0)
    # Twelve months: the year as filed, then the year to date with the part of 2025 the same filing compares it with.
    twelve = lambda month: asset_market._ttm(list(rows.values()), list(rows).index(month), 'revenue')
    assert twelve('2025-12') == pytest.approx(18850.6)
    assert twelve('2026-03') == pytest.approx(4376.0 + 18850.6 - 3904.0)
    assert twelve('2026-09') == pytest.approx(14762.0 + 18850.6 - 13605.0)


def test_the_last_quarter_is_blank_while_no_filing_gives_the_nine_months_on_its_basis():
    own, stated = motiva(restated_2025=None)
    own = {end: v for end, v in own.items() if end < '2026-07'}
    row = next(r for r in cvm_fundamentals._quarter_rows(own, {}, {}, stated, {}) if r['end'] == date(2025, 12, 31))
    assert row['revenue'] is None and row['netIncome'] == pytest.approx(1885.06 - 1560.53)  # the result doesn't move
    # The nine months were already on it (Americanas, whose third quarter moved): the subtraction stands.
    own, stated = motiva(nine_2024=15571.0 * 18115.9 / 21783.8, restated_2025=None)
    row = next(r for r in cvm_fundamentals._quarter_rows(own, {}, {}, stated, {}) if r['end'] == date(2025, 12, 31))
    assert row['revenue'] == pytest.approx(18850.6 - 15605.3)


def test_what_a_quarter_moved_leaves_with_the_quarters_it_belongs_to():
    # Americanas's 3Q25: 2,690 in its column, 1,714 by subtraction. A year on, the first half it corrects is out.
    held = {'2025-03-31': 3058.0, '2025-06-30': 6901.0, '2025-09-30': 8615.0, '2025-12-31': 12305.0, '2026-03-31': 3088.0, '2026-06-30': 6390.0}
    own = {end: {'revenue': v, 'netTotal': 1.0} for end, v in held.items()}
    own['2025-09-30']['_quarter'] = {'revenue': 2690.0, 'netTotal': 1.0}
    rows = cvm_fundamentals._quarter_rows(own, {}, {}, {}, {})
    assert [asset_market._ttm(rows, i, 'revenue') for i in (3, 4, 5)] == [pytest.approx(12305), None, pytest.approx(2690 + 3690 + 3088 + 3302)]


@pytest.mark.parametrize('earned, shown', [(2333.3, None), (-90.7, 0)])
def test_a_holding_that_never_states_revenue_has_none(earned, shown):
    # BB Seguridade earns through its share of other companies; one still without sales does have zero.
    rows = cvm_fundamentals._build({f'2026-0{m}-30': {'revenue': 0.0, 'netTotal': earned} for m in (4, 6)}, {}, {})
    assert [r['revenue'] for r in rows] == [shown, shown]


def test_a_last_quarter_below_nothing_is_blank():
    # Rio Alto in 2025: 139.9 for the year after 157.7 in nine months. PDTC3's year came a thousand times smaller.
    of = lambda year: cvm_fundamentals._quarterly({'2025-09-30': {'revenue': 157.7, 'ebit': 5.0, 'netTotal': -194.2}, '2025-12-31': {'revenue': year, 'ebit': 4.0, 'netTotal': -537.4}})
    assert of(139.9)['2025-12-31'] == {'netTotal': pytest.approx(-343.2)}
    assert '2025-12-31' not in of(0.2)
    assert of(200.0)['2025-12-31']['revenue'] == pytest.approx(42.3)
