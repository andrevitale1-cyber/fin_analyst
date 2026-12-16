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
    monkeypatch.setattr(asset_market, 'cdi_index', lambda start, end: [(datetime(2026, 11, 20, tzinfo=timezone.utc), 100.0),
                                                                     (datetime(2026, 12, 2, tzinfo=timezone.utc), 100.5)])
    body = asset_market.history('PETR4', '30d', 'ibov,CDI,petr4,<x>', today=date(2026, 12, 16))
    assert ('PETR4', '1mo') in calls and ('BOVA11', '1mo') in calls
    main, ibov, cdi = body['series']
    assert [p['time'] for p in main['points']] == ['2026-11-20', '2026-12-01', '2026-12-15']  # trimmed to 30 days
    assert ibov['label'] == 'IBOV' and ibov['tracker'] == 'BOVA11'
    assert [p['close'] for p in ibov['points']] == [120, 120, 126]
    assert [p['close'] for p in cdi['points']] == [100.0, 100.0, 100.5]


def test_compare_names_are_capped_and_cleaned():
    assert asset_market.compare_names('a, b,c,d,e,a') == ['A', 'B', 'C', 'D']
    assert asset_market.compare_names('S&P 500,ivvb11,../x') == ['S&P 500', 'IVVB11']


def quarter(end, revenue, net, equity=1000, debt=300, cash=100):
    return {'type': 'quarterly', 'endDate': end, 'totalRevenue': revenue, 'grossProfit': revenue * 0.4, 'ebit': revenue * 0.2,
            'cleanEbitda': revenue * 0.3, 'netIncome': net, 'totalAssets': 4000, 'shareholdersEquity': equity,
            'totalCurrentAssets': 600, 'currentLiabilities': 400, 'cash': cash, 'loansAndFinancing': debt}


def test_quarterly_multiples_use_trailing_twelve_months(monkeypatch):
    rows = [quarter(f'{y}-{m:02d}-{d}', 100, 10) for y in (2025, 2026) for m, d in ((3, 31), (6, 30), (9, 30), (12, 31))][:7]
    monkeypatch.setenv('BRAPI_API_KEY', 'x')
    monkeypatch.setattr(asset_market, '_fundamentals', {})
    monkeypatch.setattr(asset_market, '_statement', lambda kind, symbol: rows if kind == 'income-statement' else [])
    monkeypatch.setattr(asset_market.portfolio, 'dividends', lambda symbol: [(date(2026, 8, 1), 0.5)])
    monkeypatch.setattr(asset_market.portfolio, 'splits', lambda symbol: [])
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', lambda s, p, quote_only=False: snapshot([('2025-12-30', 8.0), ('2026-09-29', 10.0)]))
    now = asset_market.latest_multiples('PETR4', 10.0, 100)
    assert now['marketCap'] == 1000 and now['pe'] == 1000 / 40 and now['psr'] == 1000 / 400
    assert now['evEbitda'] == (1000 + 200) / 120 and now['roe'] == 4.0 and round(now['grossMargin'], 6) == 40.0
    assert now['netDebtEquity'] == 0.2 and now['currentRatio'] == 1.5 and now['eps'] == 0.4 and now['bvps'] == 10
    assert now['dividendYield'] == 5.0 and now['payout'] == 125.0 and now['cagrRevenue5y'] is None
    points = asset_market.multiples_history('PETR4', 'pe', 100)
    assert points == [{'time': '2025-12-31', 'value': 20.0}, {'time': '2026-03-31', 'value': 20.0},
                      {'time': '2026-06-30', 'value': 20.0}, {'time': '2026-09-30', 'value': 25.0}]


def test_gaps_in_quarters_leave_the_trailing_sum_empty():
    rows = [{'end': date(2025, 3, 31), 'revenue': 1}, {'end': date(2025, 6, 30), 'revenue': 1},
            {'end': date(2026, 3, 31), 'revenue': 1}, {'end': date(2026, 6, 30), 'revenue': 1}]
    assert asset_market._ttm(rows, 3, 'revenue') is None


def test_statement_ratios_need_no_price_or_shares_and_history_uses_traded_prices(monkeypatch):
    rows = [quarter(f'2026-{m:02d}-{d}', 100, 10) for m, d in ((3, 31), (6, 30), (9, 30))] + [quarter('2025-12-31', 100, 10)]
    monkeypatch.setenv('BRAPI_API_KEY', 'x')
    monkeypatch.setattr(asset_market, '_fundamentals', {})
    monkeypatch.setattr(asset_market, '_statement', lambda kind, symbol: rows if kind == 'income-statement' else [])
    monkeypatch.setattr(asset_market.portfolio, 'dividends', lambda symbol: [])
    monkeypatch.setattr(asset_market.portfolio, 'splits', lambda symbol: [])
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot',
                        lambda s, p, quote_only=False: {'points': [{'time': '2026-09-29', 'close': 9.0, 'nominal': 10.0}]})
    now = asset_market.latest_multiples('PETR4', None, None)
    assert now['roe'] == 4.0 and now['pe'] is None and now['marketCap'] is None
    assert asset_market.multiples_history('PETR4', 'netMargin', None) == [{'time': '2026-09-30', 'value': 10.0}]
    assert asset_market.multiples_history('PETR4', 'pe', 100) == [{'time': '2026-09-30', 'value': 25.0}]  # not brapi: today's count


def test_a_comparison_the_providers_reject_leaves_the_chart(monkeypatch):
    def fake_snapshot(symbol, period, quote_only=False):
        if '&' in symbol:
            raise ValueError('Invalid symbol or range')
        return snapshot([('2026-12-01', 10), ('2026-12-15', 11)])
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', fake_snapshot)
    body = asset_market.history('PETR4', '1y', 'S&P', today=date(2026, 12, 16))
    assert len(body['series'][0]['points']) == 2 and body['series'][1] == {'label': 'S&P', 'points': []}


def test_history_keeps_price_and_share_count_on_the_same_basis_across_a_split(monkeypatch):
    # A 2-for-1 split on 2026-07-01: 50 shares before, 100 after; the traded price halves, Yahoo's close doesn't.
    rows = [{**quarter(end, 100, 10), 'basicEarningsPerShare': eps}
            for end, eps in (('2025-12-31', 0.2), ('2026-03-31', 0.2), ('2026-06-30', 0.2), ('2026-09-30', 0.1))]
    monkeypatch.setenv('BRAPI_API_KEY', 'x')
    monkeypatch.setattr(asset_market, '_fundamentals', {})
    monkeypatch.setattr(asset_market, '_statement', lambda kind, symbol: rows if kind == 'income-statement' else [])
    feed = {}
    monkeypatch.setattr(asset_market.market_data, 'market_snapshot', lambda s, p, quote_only=False: feed)
    both = [{'time': '2026-06-30', 'value': 1000.0}, {'time': '2026-09-30', 'value': 1000.0}]
    feed.update(source='brapi', points=[{'time': '2026-06-29', 'close': 9.0, 'nominal': 20.0}, {'time': '2026-09-29', 'close': 10.0}])
    assert asset_market.multiples_history('PETR4', 'marketCap', 100) == both
    feed.update(source='Yahoo Finance', points=[{'time': '2026-06-29', 'close': 10.0}, {'time': '2026-09-29', 'close': 10.0}])
    assert asset_market.multiples_history('PETR4', 'marketCap', 100) == both
    for row in rows:
        row['basicEarningsPerShare'] = None  # brapi without a share count: no market-based value, statement ratios stay
    asset_market._fundamentals.clear()
    feed.update(source='brapi', points=[{'time': '2026-06-29', 'close': 9.0, 'nominal': 20.0}, {'time': '2026-09-29', 'close': 10.0}])
    assert asset_market.multiples_history('PETR4', 'marketCap', 100) == []
    assert [p['value'] for p in asset_market.multiples_history('PETR4', 'netMargin', 100)] == [10.0]
    assert asset_market.multiples_history('PETR4', 'dividendYield', 100) == []
