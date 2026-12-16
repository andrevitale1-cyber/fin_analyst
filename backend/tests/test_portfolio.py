from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import portfolio


@pytest.fixture(autouse=True)
def no_company_search(monkeypatch):
    import company_search
    monkeypatch.setattr(company_search, 'search_companies', lambda q: [])  # the ticker check never calls out in tests
    monkeypatch.setattr(company_search, 'us_catalogue_loaded', lambda: True)
from account_limits import require_active_user
from test_account_limits import database


def trade(id, symbol, side, quantity, price, day, status='executed'):
    return {'id': id, 'symbol': symbol, 'side': side, 'status': status, 'quantity': quantity, 'price': price,
            'trade_date': date.fromisoformat(day), 'note': ''}


def test_average_cost_and_realized_gain_ignore_planned_trades():
    book = portfolio.positions([
        trade(1, 'PETR4', 'buy', 100, 30, '2026-01-05'), trade(2, 'PETR4', 'buy', 100, 40, '2026-02-05'),
        trade(3, 'PETR4', 'sell', 50, 50, '2026-03-05'), trade(4, 'PETR4', 'buy', 999, 1, '2026-12-20', 'planned')])
    assert book['PETR4']['quantity'] == 150
    assert book['PETR4']['cost'] == pytest.approx(150 * 35)
    assert book['PETR4']['realized'] == pytest.approx(50 * 15)


def test_sale_beyond_holdings_on_its_date_is_rejected_and_closed_positions_vanish():
    with pytest.raises(ValueError):
        portfolio.positions([trade(1, 'VALE3', 'sell', 1, 10, '2026-01-01'), trade(2, 'VALE3', 'buy', 5, 10, '2026-01-02')])
    assert portfolio.positions([trade(1, 'VALE3', 'buy', 5, 10, '2026-01-01'), trade(2, 'VALE3', 'sell', 5, 12, '2026-01-02')]) == {}


def test_time_weighted_return_treats_purchases_as_flows():
    trades = [trade(1, 'WEGE3', 'buy', 10, 10, '2026-01-01'), trade(2, 'WEGE3', 'buy', 10, 11, '2026-01-03')]
    closes = {'WEGE3': [(date(2026, 1, 1), 10.0), (date(2026, 1, 2), 11.0), (date(2026, 1, 3), 11.0), (date(2026, 1, 4), 12.0)]}
    result, since = portfolio.time_weighted_return(trades, closes, date(2026, 1, 1))
    assert result == pytest.approx(0.2)  # 10 -> 12, the second buy adds money but no return
    assert since == date(2026, 1, 1)


def test_return_starts_on_first_holding_day_inside_the_window():
    trades = [trade(1, 'AAPL', 'buy', 1, 100, '2026-06-02')]
    closes = {'AAPL': [(date(2026, 6, 1), 90.0), (date(2026, 6, 2), 100.0), (date(2026, 6, 3), 110.0)]}
    result, since = portfolio.time_weighted_return(trades, closes, date(2026, 1, 1))
    assert result == pytest.approx(0.1) and since == date(2026, 6, 2)


def test_dividend_counts_shares_held_before_the_ex_date():
    trades = [trade(1, 'ITUB4', 'buy', 100, 30, '2026-03-01'), trade(2, 'ITUB4', 'buy', 50, 30, '2026-04-01')]
    assert portfolio.held_before(trades, 'ITUB4', date(2026, 4, 1)) == 100


@pytest.fixture
def client(database, monkeypatch):
    db, factory = database
    db.execute('''CREATE TABLE portfolio_transactions(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id TEXT,symbol TEXT,side TEXT,
        status TEXT,quantity REAL,price REAL,trade_date TEXT,note TEXT DEFAULT '',created_at TEXT DEFAULT CURRENT_TIMESTAMP)''')
    db.execute('CREATE TABLE portfolio_targets(user_id TEXT,symbol TEXT,price REAL,updated_at TEXT,PRIMARY KEY(user_id,symbol))')
    monkeypatch.setattr(portfolio, 'connection', factory)
    quotes = {'PETR4': {'price': 40.0, 'changePercent': 2.0, 'currency': 'BRL', 'points': []},
              'AAPL': {'price': 200.0, 'changePercent': 0.0, 'currency': 'USD', 'points': []}}
    monkeypatch.setattr(portfolio.market_data, 'market_snapshot', lambda symbol, period: quotes[symbol])
    monkeypatch.setattr(portfolio, 'dividends', lambda symbol: [(date(2026, 8, 1), 0.5)] if symbol == 'PETR4' else [])
    monkeypatch.setattr(portfolio, 'splits', lambda symbol: [(date(2026, 9, 1), 2.0, 1.0)] if symbol == 'PETR4' else [])
    monkeypatch.setattr(portfolio, 'usd_brl', lambda: 5.0)
    monkeypatch.setattr(portfolio, 'released_results', lambda symbols: [])
    app = FastAPI()
    app.include_router(portfolio.router)
    user = {'id': 'user_a'}
    app.dependency_overrides[require_active_user] = lambda: user['id']
    return TestClient(app), user


def post(api, **body):
    return api.post('/api/portfolio/transactions', json={'side': 'buy', 'status': 'executed', **body})


def test_portfolio_values_weights_daily_change_and_events(client):
    api, user = client
    assert post(api, symbol='petr4', quantity=100, price=30, trade_date='2026-03-01').status_code == 201
    assert post(api, symbol='AAPL', quantity=2, price=150, trade_date='2026-03-01').status_code == 201
    assert post(api, symbol='VALE3', quantity=10, price=60, trade_date='2099-01-01', status='planned').status_code == 201
    body = api.get('/api/portfolio').json()
    rows = {row['symbol']: row for row in body['positions']}
    assert rows['PETR4']['value'] == 4000 and rows['AAPL']['value'] == 2000  # AAPL converted at 5 BRL/USD
    assert rows['PETR4']['weight'] == pytest.approx(200 / 3)
    assert rows['AAPL']['gain'] == pytest.approx(2000 - 1500)
    assert body['summary']['value'] == 6000
    assert body['summary']['dayChange'] == pytest.approx(4000 * 2 / 102)
    kinds = [(e['type'], e['symbol']) for e in body['events']]
    assert ('planned', 'VALE3') in kinds and ('dividend', 'PETR4') in kinds
    assert next(e for e in body['events'] if e['type'] == 'dividend')['amount'] == 50
    assert 'VALE3' not in rows
    user['id'] = 'user_b'
    assert api.get('/api/portfolio').json()['positions'] == []


def test_invalid_trades_and_other_users_rows_are_refused(client):
    api, user = client
    assert post(api, symbol='PETR4', side='sell', quantity=1, price=30, trade_date='2026-03-01').status_code == 400
    assert post(api, symbol='PETR4', quantity=1, price=30, trade_date='2099-03-01').status_code == 400
    assert post(api, symbol='BAD TICKER', quantity=1, price=30, trade_date='2026-03-01').status_code == 400
    assert post(api, symbol='PETR4', quantity=10, price=30, trade_date='2026-03-01').status_code == 201
    trade_id = api.get('/api/portfolio').json()['transactions'][0]['id']
    user['id'] = 'user_b'
    assert api.delete(f'/api/portfolio/transactions/{trade_id}').status_code == 404
    user['id'] = 'user_a'
    edited = {'symbol': 'PETR4', 'side': 'buy', 'quantity': 20, 'price': 25, 'trade_date': '2026-03-01'}
    assert api.put(f'/api/portfolio/transactions/{trade_id}', json=edited).status_code == 200
    assert api.get('/api/portfolio').json()['positions'][0]['quantity'] == 20
    assert api.delete(f'/api/portfolio/transactions/{trade_id}').status_code == 200
    assert api.get('/api/portfolio').json()['positions'] == []


def test_each_account_has_a_ticker_limit(client, monkeypatch):
    api, _ = client
    monkeypatch.setattr(portfolio, 'MAX_SYMBOLS', 2)
    assert post(api, symbol='PETR4', quantity=1, price=30, trade_date='2026-03-01').status_code == 201
    assert post(api, symbol='VALE3', quantity=1, price=30, trade_date='2026-03-01').status_code == 201
    assert post(api, symbol='WEGE3', quantity=1, price=30, trade_date='2026-03-01').status_code == 400
    assert post(api, symbol='PETR4', quantity=1, price=31, trade_date='2026-03-02').status_code == 201


def test_twelve_month_return_converts_us_purchases_and_prices_closed_positions(client, monkeypatch):
    api, _ = client
    today = date.today()
    days = [today - timedelta(days=n) for n in (30, 20, 10, 0)]
    series = {'AAPL': [100.0, 100.0, 110.0, 110.0], 'VALE3': [50.0, 50.0, 50.0, 50.0]}
    monkeypatch.setattr(portfolio.market_data, 'market_snapshot', lambda symbol, period: {
        'price': series[symbol][-1], 'changePercent': 0.0, 'currency': 'USD' if symbol == 'AAPL' else 'BRL',
        'points': [{'time': d.isoformat(), 'close': c} for d, c in zip(days, series[symbol])]})
    assert post(api, symbol='AAPL', quantity=10, price=100, trade_date=days[0].isoformat()).status_code == 201
    assert post(api, symbol='AAPL', quantity=10, price=110, trade_date=days[2].isoformat()).status_code == 201
    assert post(api, symbol='VALE3', quantity=10, price=50, trade_date=days[0].isoformat()).status_code == 201
    assert post(api, symbol='VALE3', side='sell', quantity=10, price=50, trade_date=days[1].isoformat()).status_code == 201
    summary = api.get('/api/portfolio').json()['summary']
    # AAPL rose 10%; its second buy is a flow in reais, and the flat VALE3 round trip adds nothing.
    assert summary['return12m'] == pytest.approx(10)


def test_asset_classes_follow_the_ticker_suffix():
    assert [portfolio.asset_class(s) for s in ('PETR4', 'TAEE11', 'AAPL34', 'MSFT', 'BRK.B')] == ['shares', 'funds', 'bdrs', 'stocks', 'stocks']


def test_monthly_history_values_holdings_and_cost_at_each_month_end():
    trades = [trade(1, 'WEGE3', 'buy', 10, 10, '2026-01-10'), trade(2, 'WEGE3', 'buy', 10, 12, '2026-02-10')]
    closes = {'WEGE3': [(date(2026, 1, 30), 11.0), (date(2026, 2, 27), 13.0), (date(2026, 3, 3), 14.0)]}
    rows = portfolio.monthly_history(trades, closes, date(2026, 3, 3), months=3)
    assert rows == [{'month': '2026-01', 'value': 110.0, 'invested': 100.0},
                    {'month': '2026-02', 'value': 260.0, 'invested': 220.0},
                    {'month': '2026-03', 'value': 280.0, 'invested': 220.0}]


def test_history_uses_traded_prices_and_flags_holdings_without_history(client, monkeypatch):
    api, _ = client
    today = date.today()
    points = {'PETR4': [{'time': (today - timedelta(days=40)).isoformat(), 'close': 9.0, 'nominal': 10.0},
                        {'time': today.isoformat(), 'close': 12.0}], 'AAPL': []}
    monkeypatch.setattr(portfolio.market_data, 'market_snapshot', lambda symbol, period: {
        'price': 12.0 if symbol == 'PETR4' else 100.0, 'changePercent': 0.0, 'currency': 'USD' if symbol == 'AAPL' else 'BRL', 'points': points[symbol]})
    day = (today - timedelta(days=60)).isoformat()
    assert post(api, symbol='PETR4', quantity=10, price=10, trade_date=day).status_code == 201
    assert post(api, symbol='AAPL', quantity=1, price=90, trade_date=day).status_code == 201
    body = api.get('/api/portfolio').json()
    assert body['summary']['noHistory'] == ['AAPL']
    month = (today - timedelta(days=40)).strftime('%Y-%m')
    if month != today.strftime('%Y-%m'):
        assert next(h for h in body['history'] if h['month'] == month)['value'] == 100  # traded close, not the adjusted 9.0


def test_price_changes_need_history_that_reaches_back():
    today = date(2026, 12, 14)
    series = [(today - timedelta(days=100), 50.0), (today - timedelta(days=30), 80.0), (today, 100.0)]
    assert portfolio.change_since(series, today, 30) == pytest.approx(25)
    assert portfolio.change_since(series, today, 90) == pytest.approx(100)
    assert portfolio.change_since(series, today, 365) is None
    listed = [(today - timedelta(days=3), 10.0), (today, 12.0)]
    assert portfolio.change_since(listed, today, 5) is None


def test_price_changes_put_traded_prices_on_the_post_split_basis():
    points = [{'time': '2026-11-01', 'close': 5.0, 'nominal': 20.0},
              {'time': '2026-12-10', 'close': 6.0}]
    series = portfolio.split_adjusted(points, [(date(2026, 12, 1), 4.0, 1.0)])
    assert series == [(date(2026, 11, 1), 5.0), (date(2026, 12, 10), 6.0)]
    assert portfolio.change_since(series, date(2026, 12, 10), 30) == pytest.approx(20)


def test_target_price_upside_splits_and_ownership(client):
    api, user = client
    assert post(api, symbol='PETR4', quantity=10, price=30, trade_date='2026-03-01').status_code == 201
    assert api.put('/api/portfolio/targets/petr4', json={'price': 50}).status_code == 200
    body = api.get('/api/portfolio').json()
    row = body['positions'][0]
    assert row['target'] == 50 and row['targetUpside'] == pytest.approx(25)  # price 40 in the fixture
    assert {'type': 'split', 'symbol': 'PETR4', 'date': '2026-09-01', 'numerator': 2.0, 'denominator': 1.0} in body['events']
    assert api.put('/api/portfolio/targets/PETR4', json={'price': None}).status_code == 200
    assert api.get('/api/portfolio').json()['positions'][0]['target'] is None
    assert api.put('/api/portfolio/targets/VALE3', json={'price': 10}).status_code == 404
    user['id'] = 'user_b'
    assert api.put('/api/portfolio/targets/PETR4', json={'price': 10}).status_code == 404


def test_a_b3_ticker_without_its_class_number_is_turned_away(monkeypatch):
    import company_search
    from fastapi import HTTPException
    rows = {'PETR': [{'name': 'PETROBRAS', 'ticker': 'PETR3', 'market': 'B3'}, {'name': 'PETROBRAS', 'ticker': 'PETR4', 'market': 'B3'}],
            'VALE': [{'name': 'Vale S.A.', 'ticker': 'VALE', 'market': 'NYSE'}, {'name': 'VALE', 'ticker': 'VALE3', 'market': 'B3'}]}
    monkeypatch.setattr(company_search, 'search_companies', lambda q: rows.get(q, []))
    try:
        portfolio.complete_ticker('PETR')
        raise AssertionError('PETR was taken')
    except HTTPException as exc:
        assert exc.status_code == 400 and 'PETR3 ou PETR4' in exc.detail
    for taken in ('VALE', 'PETR4', 'AAPL', 'MSFT'):
        portfolio.complete_ticker(taken)
    monkeypatch.setattr(company_search, 'us_catalogue_loaded', lambda: False)  # no US list to tell PETR apart from a US ticker
    portfolio.complete_ticker('PETR')


def test_an_incomplete_b3_ticker_is_refused_but_an_old_trade_can_still_be_edited(client, monkeypatch):
    import company_search
    api, user = client
    monkeypatch.setattr(company_search, 'search_companies', lambda q: [{'name': 'PETROBRAS', 'ticker': 'PETR4', 'market': 'B3'}] if q == 'PETR' else [])
    assert post(api, symbol='PETR', quantity=10, price=30, trade_date='2026-03-01').status_code == 400
    check = portfolio.complete_ticker
    monkeypatch.setattr(portfolio, 'complete_ticker', lambda symbol: None)  # a trade saved before the check existed
    assert post(api, symbol='PETR', quantity=10, price=30, trade_date='2026-03-01').status_code == 201
    monkeypatch.setattr(portfolio, 'complete_ticker', check)
    trade_id = 1  # the only trade in a fresh table
    same = {'symbol': 'PETR', 'side': 'buy', 'quantity': 20, 'price': 25, 'trade_date': '2026-03-01'}
    assert api.put(f'/api/portfolio/transactions/{trade_id}', json=same).status_code == 200
    assert api.put(f'/api/portfolio/transactions/{trade_id}', json={**same, 'symbol': 'PETR4'}).status_code == 200
    assert api.get('/api/portfolio').json()['positions'][0]['quantity'] == 20
