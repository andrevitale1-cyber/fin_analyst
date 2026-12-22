import pytest
from datetime import date, datetime, timezone

import asset_market


def snapshot(points):
    return {'points': [{'time': t, 'close': c} for t, c in points]}


def test_history_puts_comparisons_and_cdi_on_the_asset_dates(monkeypatch):
    calls = []

    def fake_snapshot(symbol, period, quote_only=False):
        calls.append((symbol, period))
        if symbol == 'PETR4':
            return snapshot([('2026-09-01', 30), ('2026-11-20', 32), ('2026-12-01', 33), ('2026-12-15', 36)])
        if symbol == 'BOVA11':
            return snapshot([('2026-11-19', 120), ('2026-12-10', 126)])
        return snapshot([])
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', fake_snapshot)
    monkeypatch.setattr(asset_market, 'corporate_events', lambda symbol: [
        {'date': '2026-10-01', 'kind': 'dividend', 'amount': 9.0}, {'date': '2026-12-01', 'kind': 'dividend', 'amount': 0.5},
        {'date': '2026-12-01', 'kind': 'split', 'ratio': [2, 1]}])
    monkeypatch.setattr(asset_market, 'cdi_index', lambda start, end: [(datetime(2026, 11, 20, tzinfo=timezone.utc), 100.0),
                                                                     (datetime(2026, 12, 2, tzinfo=timezone.utc), 100.5)])
    body = asset_market.history('PETR4', '30d', 'ibov,CDI,petr4,<x>', today=date(2026, 12, 16))
    assert ('PETR4', '1mo') in calls and ('BOVA11', '1mo') in calls
    main, ibov, cdi = body['series']
    assert [p['time'] for p in main['points']] == ['2026-11-20', '2026-12-01', '2026-12-15']  # trimmed to 30 days
    assert ibov['label'] == 'IBOV' and ibov['tracker'] == 'BOVA11'
    assert [p['close'] for p in ibov['points']] == [120, 120, 126]
    assert [p['close'] for p in cdi['points']] == [100.0, 100.0, 100.5]
    # The payout of 0.5 on 2026-12-01, after a close of 32, is reinvested from that day on; a split is no payout.
    assert [p.get('total') for p in main['points']] == pytest.approx([32, 33 * (1 + 0.5 / 32), 36 * (1 + 0.5 / 32)], abs=1e-3)


def test_corporate_events_from_the_quote_provider(monkeypatch):
    asset_market._events.clear()
    chart = {'chart': {'result': [{'events': {
        'dividends': {'1': {'amount': 0.25, 'date': 1735776000}, '2': {'amount': 0, 'date': 1735776000}},
        'splits': {'3': {'numerator': 2, 'denominator': 1, 'date': 1700000000}, '4': {'numerator': 1, 'denominator': 10, 'date': 1600000000}}}}]}}
    asked = []
    monkeypatch.setattr(asset_market.market_data, '_json', lambda url, params, headers: asked.append((url, params)) or chart)
    assert asset_market.corporate_events('WEGE3') == [
        {'date': '2020-09-13', 'kind': 'reverseSplit', 'ratio': [1, 10]},
        {'date': '2023-11-14', 'kind': 'split', 'ratio': [2, 1]},
        {'date': '2025-01-02', 'kind': 'dividend', 'amount': 0.25}]
    assert asked[0][0].endswith('/WEGE3.SA') and asked[0][1]['range'] == 'max'


def test_compare_names_are_capped_and_cleaned():
    assert asset_market.compare_names('a, b,c,d,e,a') == ['A', 'B', 'C', 'D']
    assert asset_market.compare_names('S&P 500,ivvb11,../x') == ['S&P 500', 'IVVB11']


def quarter(end, revenue, net, equity=1000, debt=300, cash=100, eps=None, shares=None):
    return {'end': date.fromisoformat(end), 'revenue': revenue, 'grossProfit': revenue * 0.4, 'ebit': revenue * 0.2,
            'ebitda': revenue * 0.3, 'netIncome': net, 'eps': eps, 'assets': 4000, 'equity': equity,
            'currentAssets': 600, 'currentLiabilities': 400, 'cash': cash, 'debt': debt, 'shares': shares}


def feed_rows(monkeypatch, quarterly, annual):
    import cvm_fundamentals
    monkeypatch.setattr(asset_market, '_fundamentals', {})
    monkeypatch.setattr(asset_market, 'corporate_events', lambda symbol: [])
    monkeypatch.setattr(cvm_fundamentals, 'rows_for', lambda symbol, kind='quarterly': annual if kind == 'annual' else quarterly)


def test_quarterly_multiples_use_trailing_twelve_months(monkeypatch):
    rows = [quarter(f'{y}-{m:02d}-{d}', 100, 10) for y in (2025, 2026) for m, d in ((3, 31), (6, 30), (9, 30), (12, 31))][:7]
    feed_rows(monkeypatch, rows, [])
    monkeypatch.setattr(asset_market.portfolio, 'dividends', lambda symbol: [(date(2026, 8, 1), 0.5)])
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', lambda s, p, quote_only=False: snapshot([('2025-12-30', 8.0), ('2026-09-29', 10.0)]))
    now = asset_market.latest_multiples('PETR4', 10.0, 100)
    assert now['marketCap'] == 1000 and now['pe'] == 1000 / 40 and now['psr'] == 1000 / 400
    assert now['evEbitda'] == (1000 + 200) / 120 and now['roe'] == 4.0 and round(now['grossMargin'], 6) == 40.0
    assert now['netDebtEquity'] == 0.2 and now['currentRatio'] == 1.5 and now['eps'] == 0.4 and now['bvps'] == 10
    assert now['dividendYield'] == 5.0 and now['payout'] == 125.0 and now['cagrRevenue5y'] is None


def test_full_years_fill_growth_and_what_the_quarters_leave_out(monkeypatch):
    quarterly = [quarter(f'2026-{m:02d}-{d}', 100, 10, equity=None, debt=None) for m, d in ((3, 31), (6, 30), (9, 30))] + [quarter('2025-12-31', 100, 10, equity=None, debt=None)]
    quarterly.sort(key=lambda r: r['end'])
    annual = [quarter(f'{y}-12-31', 400 * 1.1 ** (y - 2020), 40) for y in range(2020, 2026)]
    feed_rows(monkeypatch, quarterly, annual)
    monkeypatch.setattr(asset_market.portfolio, 'dividends', lambda symbol: [])
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', lambda s, p, quote_only=False: snapshot([]))
    now = asset_market.latest_multiples('PETR4', None, None)
    # Three quarters on, last year's equity and debt would pass for today's; five-year growth may still come from the years.
    assert now['roe'] is None and now['netDebtEbitda'] is None and round(now['cagrRevenue5y'], 6) == 10.0
    feed_rows(monkeypatch, quarterly[:1], annual)  # no later quarter is out: the full year stands in
    now = asset_market.latest_multiples('PETR4', None, None)
    assert now['roe'] == 4.0 and now['netDebtEbitda'] == 200 / annual[-1]['ebitda']


def test_a_split_counts_once_and_a_spin_off_is_not_one():
    since, until = date(2025, 12, 31), date(2026, 12, 1)
    assert asset_market._split_factor([(date(2026, 6, 1), 4, 1), (date(2025, 6, 1), 2, 1)], since, until) == 4
    assert asset_market._split_factor([(date(2026, 6, 1), 1, 10)], since, until) == 0.1
    assert asset_market._split_factor([(date(2026, 6, 1), 1118, 1000)], since, until) == 1


def test_eps_growth_needs_the_providers_word_on_splits(monkeypatch):
    # Amazon: 42.36 a share in 2020, before the 20 for 1 split of 2022, against 7.24 in 2025.
    rows = [{'end': date(2020, 12, 31), 'eps': 42.36}, {'end': date(2025, 12, 31), 'eps': 7.24}]
    growth = lambda: asset_market.metrics_at(asset_market._eps_on_one_basis('AMZN', rows), 1, None, None, None, annual=True)['cagrEps5y']
    monkeypatch.setattr(asset_market, '_events', {})
    monkeypatch.setattr(asset_market.market_data, '_json', lambda *a, **k: {})  # no answer
    assert growth() is None
    monkeypatch.setattr(asset_market, '_events', {})
    split = {'date': 1654473600, 'numerator': 20, 'denominator': 1}
    monkeypatch.setattr(asset_market.market_data, '_json', lambda *a, **k: {'chart': {'result': [{'events': {'splits': {'1': split}}}]}})
    assert round(growth(), 1) == 27.9
    monkeypatch.setattr(asset_market, '_events', {})
    monkeypatch.setattr(asset_market.market_data, '_json', lambda *a, **k: {'chart': {'result': [{'meta': {}}]}})  # none
    assert round(growth(), 1) == -29.8


def test_the_table_takes_preferred_dividends_off_the_earnings_per_share():
    row, flows = {'end': date(2025, 12, 31), 'shares': 10.0}, {'netIncome': 100.0, 'netCommon': 90.0}
    assert asset_market._table_row(row, flows, None)['eps'] == 9.0


def test_history_is_yearly_for_ten_years_at_each_year_end_price(monkeypatch):
    annual = [quarter(f'{y}-12-31', 400, 40, eps=0.4) for y in range(2014, 2026)]
    feed_rows(monkeypatch, [], annual)
    feed = {'source': 'Yahoo Finance', 'points': [{'time': f'{y}-12-01', 'close': 10.0 + (y - 2014)} for y in range(2014, 2026)]}
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', lambda s, p, quote_only=False: feed)
    points = asset_market.multiples_history('PETR4', 'pe', 100)
    assert [p['time'][:4] for p in points] == [str(y) for y in range(2016, 2026)]
    assert points[-1]['value'] == 21.0 * 100 / 40
    assert [p['value'] for p in asset_market.multiples_history('PETR4', 'netMargin', 100)][:1] == [10.0]
    # brapi's traded prices go with each year's own count, from net income over EPS when the filing has no count
    feed['source'] = 'brapi'
    assert asset_market.multiples_history('PETR4', 'marketCap', 100)[-1]['value'] == 21.0 * 100
    assert asset_market.multiples_history('PETR4', 'dividendYield', 100) == []
    import cvm_fundamentals
    monkeypatch.setattr(cvm_fundamentals, 'rows_for', lambda symbol, kind='quarterly': None)
    assert asset_market.multiples_history('PETR4', 'pe', 100) is None  # still reading


def test_gaps_in_quarters_leave_the_trailing_sum_empty():
    rows = [{'end': date(2025, 3, 31), 'revenue': 1}, {'end': date(2025, 6, 30), 'revenue': 1},
            {'end': date(2026, 3, 31), 'revenue': 1}, {'end': date(2026, 6, 30), 'revenue': 1}]
    assert asset_market._ttm(rows, 3, 'revenue') is None


def test_a_comparison_the_providers_reject_leaves_the_chart(monkeypatch):
    def fake_snapshot(symbol, period, quote_only=False):
        if '&' in symbol:
            raise ValueError('Invalid symbol or range')
        return snapshot([('2026-12-01', 10), ('2026-12-15', 11)])
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', fake_snapshot)
    monkeypatch.setattr(asset_market, 'corporate_events', lambda symbol: (_ for _ in ()).throw(ValueError('down')))
    body = asset_market.history('PETR4', '1y', 'S&P', today=date(2026, 12, 16))
    assert len(body['series'][0]['points']) == 2 and body['series'][1] == {'label': 'S&P', 'points': []}
    assert 'total' not in body['series'][0]['points'][-1]  # without the payouts the returns show the price change alone




def test_eps_and_price_share_the_multiples_basis(monkeypatch):
    annual = [quarter(f'{y}-12-31', 400, 40, eps=0.4) for y in range(2014, 2026)]
    feed_rows(monkeypatch, [], annual)
    feed = {'source': 'Yahoo Finance', 'points': [{'time': f'{y}-12-01', 'close': 10.0 + (y - 2014)} for y in range(2014, 2026)]}
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', lambda s, p, quote_only=False: feed)
    points = asset_market.eps_and_price('PETR4', 100)
    assert len(points) == 10 and points[-1] == {'time': '2025-12-31', 'eps': 0.4, 'price': 21.0}
    pe = asset_market.multiples_history('PETR4', 'pe', 100)[-1]['value']
    assert points[-1]['price'] / points[-1]['eps'] == pe
    import cvm_fundamentals
    monkeypatch.setattr(cvm_fundamentals, 'rows_for', lambda symbol, kind='quarterly': None)
    assert asset_market.eps_and_price('PETR4', 100) is None


def test_cdi_is_read_ten_years_at_a_time(monkeypatch):
    asked = []

    class Reply:
        def __init__(self, rows):
            self.rows = rows

        def raise_for_status(self):
            pass

        def json(self):
            return self.rows

    def get(url, params, timeout):
        asked.append((params['dataInicial'], params['dataFinal']))
        return Reply([{'data': params['dataInicial'], 'valor': '0,05'}])
    monkeypatch.setattr(asset_market, '_cdi', {})
    monkeypatch.setattr(asset_market.requests, 'get', get)
    index = asset_market.cdi_index(date(2004, 1, 1), date(2026, 1, 1))
    assert len(asked) == 3 and asked[0][0] == '01/01/2004' and asked[-1][1] == '01/01/2026'
    assert len(index) == 3 and index[-1][1] > index[0][1]


def test_long_periods_window_the_full_history():
    points = [{'time': f'{y}-06-01', 'close': 1.0} for y in range(2000, 2027)]
    assert len(asset_market._window(points, 'max', date(2026, 12, 17))) == 27
    assert [p['time'][:4] for p in asset_market._window(points, '10y', date(2026, 12, 17))][0] == '2017'


def test_brapis_adjusted_close_already_carries_the_payouts(monkeypatch):
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', lambda symbol, period, quote_only=False: {
        'source': 'brapi', 'points': [{'time': '2026-12-01', 'close': 10, 'nominal': 11}, {'time': '2026-12-15', 'close': 12}]})
    monkeypatch.setattr(asset_market, 'corporate_events', lambda symbol: (_ for _ in ()).throw(AssertionError('not needed')))
    assert asset_market.price_points('PETR4', '30d', date(2026, 12, 16)) == [{'time': '2026-12-01', 'close': 10}, {'time': '2026-12-15', 'close': 12}]
