"""Private portfolio: the user's trades and planned trades, valued with the app's own market data."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import hashlib
import logging
import os
import re
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from psycopg2 import Error as DatabaseError

from account_limits import require_active_user
import market_data


def private_response(response: Response):
    response.headers['Cache-Control'] = 'no-store'


router = APIRouter(prefix='/api/portfolio', tags=['Portfolio'], dependencies=[Depends(private_response)])
logger = logging.getLogger('uvicorn.error')
SYMBOL = re.compile(r'[A-Z0-9][A-Z0-9.-]{0,14}')
B3 = re.compile(r'(?:[A-Z]{4}|B3SA)\d{1,2}')  # same rule market_data uses to pick brapi
EPSILON = 1e-9
# Each held ticker costs quote and dividend calls on shared provider keys, so bound what one account can store.
MAX_SYMBOLS, MAX_TRADES = 50, 2000
_dividends = {}


def connection():
    from main import get_db_connection
    return get_db_connection()


def create_tables(cur):
    cur.execute('''CREATE TABLE IF NOT EXISTS portfolio_transactions (
        id SERIAL PRIMARY KEY, user_id TEXT NOT NULL, symbol TEXT NOT NULL,
        side TEXT NOT NULL CHECK(side IN ('buy','sell')), status TEXT NOT NULL CHECK(status IN ('executed','planned')),
        quantity NUMERIC NOT NULL CHECK(quantity>0), price NUMERIC NOT NULL CHECK(price>=0),
        trade_date DATE NOT NULL, note TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())''')
    cur.execute('CREATE INDEX IF NOT EXISTS portfolio_transactions_user ON portfolio_transactions(user_id,trade_date)')
    cur.execute('''CREATE TABLE IF NOT EXISTS portfolio_targets (
        user_id TEXT NOT NULL, symbol TEXT NOT NULL, price NUMERIC NOT NULL CHECK(price>0),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), PRIMARY KEY(user_id,symbol))''')


class Trade(BaseModel):
    symbol: str = Field(min_length=1, max_length=15)
    side: Literal['buy', 'sell']
    status: Literal['executed', 'planned'] = 'executed'
    quantity: float = Field(gt=0, le=1e9)
    price: float = Field(ge=0, le=1e9)
    trade_date: date
    note: str = Field('', max_length=200)


def as_date(value):
    return value if isinstance(value, date) and not isinstance(value, datetime) else date.fromisoformat(str(value)[:10])


def row_trade(row):
    id, symbol, side, status, quantity, price, trade_date, note = row
    return {'id': id, 'symbol': symbol, 'side': side, 'status': status, 'quantity': float(quantity),
            'price': float(price), 'trade_date': as_date(trade_date), 'note': note or ''}


def executed(trades):
    return sorted((t for t in trades if t['status'] == 'executed'), key=lambda t: (t['trade_date'], t['id'] or 0))


def positions(trades):
    """Average-cost positions from executed trades; a sale never exceeds what was held on its date."""
    book = {}
    for t in executed(trades):
        p = book.setdefault(t['symbol'], {'symbol': t['symbol'], 'quantity': 0.0, 'cost': 0.0, 'realized': 0.0})
        if t['side'] == 'buy':
            p['quantity'] += t['quantity']
            p['cost'] += t['quantity'] * t['price']
            continue
        if t['quantity'] > p['quantity'] + EPSILON:
            raise ValueError(t['symbol'])
        average = p['cost'] / p['quantity']
        p['realized'] += t['quantity'] * (t['price'] - average)
        p['cost'] -= average * t['quantity']
        p['quantity'] -= t['quantity']
        if p['quantity'] <= EPSILON:
            p['quantity'] = p['cost'] = 0.0
    return {s: p for s, p in book.items() if p['quantity'] > EPSILON}


def held_before(trades, symbol, day):
    """Shares held at the end of the day before `day` (the dividend record rule: hold before the ex-date)."""
    return sum(t['quantity'] * (1 if t['side'] == 'buy' else -1) for t in executed(trades)
               if t['symbol'] == symbol and t['trade_date'] < day)


def asset_class(symbol):
    """Class from the ticker alone: B3 suffix 3-8 shares, 11 funds or units, 31-39 BDRs; anything else trades abroad."""
    if not B3.fullmatch(symbol):
        return 'stocks'
    suffix = int(re.search(r'\d+$', symbol).group())
    return 'bdrs' if suffix >= 31 else 'funds' if suffix == 11 else 'shares'


def close_on(series, day):
    """Last close on or before `day`; before the history starts, its first close."""
    before = [close for d, close in series if d <= day]
    return before[-1] if before else (series[0][1] if series else None)


def market_value(trades, closes, day):
    held = {}
    for t in trades:
        if t['status'] == 'executed' and t['trade_date'] <= day:
            held[t['symbol']] = held.get(t['symbol'], 0.0) + t['quantity'] * (1 if t['side'] == 'buy' else -1)
    return sum(q * (close_on(closes.get(s) or [], day) or 0.0) for s, q in held.items() if q > EPSILON)


def monthly_history(trades, closes, today, months=12):
    """Market value and invested cost at each month end (or today), already in the portfolio currency."""
    rows = []
    for back in range(months - 1, -1, -1):
        year, month = divmod(today.year * 12 + today.month - 1 - back, 12)
        month += 1
        end = min(date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1), today)
        held = positions([t for t in trades if t['trade_date'] <= end])
        rows.append({'month': end.strftime('%Y-%m'), 'value': market_value(trades, closes, end),
                     'invested': sum(p['cost'] for p in held.values())})
    return rows


def time_weighted_return(trades, closes, start):
    """Daily time-weighted return since `start`; buys and sales are flows, not gains.
    closes: {symbol: [(date, close)]} sorted, already in the portfolio currency."""
    trades = executed(trades)

    def value(day):
        return market_value(trades, closes, day)

    days = sorted({d for series in closes.values() for d, _ in series if d > start})
    growth, previous, last, since = 1.0, value(start), start, start if value(start) > 0 else None
    for day in days:
        flow = sum(t['quantity'] * t['price'] * (1 if t['side'] == 'buy' else -1)
                   for t in trades if last < t['trade_date'] <= day)
        current = value(day)
        if previous > 0:
            growth *= (current - flow) / previous
        elif current > 0 and since is None:
            since = day
        previous, last = current, day
    return (growth - 1) if since else None, since


def usd_brl():
    key = ('fx', 'USDBRL')
    cached = market_data._cache.get(key)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    token = os.getenv('TWELVE_DATA_API_KEY', '').strip()
    rate = None
    if token:
        quote = market_data._json('https://api.twelvedata.com/quote', {'symbol': 'USD/BRL'}, {'Authorization': f'apikey {token}'})
        rate = market_data.number(quote.get('close'))
    if not rate:
        chart = market_data._json('https://query1.finance.yahoo.com/v8/finance/chart/BRL=X', {'range': '1d', 'interval': '1d'},
                                  {'User-Agent': 'Mozilla/5.0'})
        rate = market_data.number((((chart.get('chart') or {}).get('result') or [{}])[0].get('meta') or {}).get('regularMarketPrice'))
    rate = rate if rate and rate > 0 else None
    market_data._cache[key] = (time.monotonic() + (600 if rate else 30), rate)
    return rate


def corporate_events(symbol):
    """Last 12 months of cash dividends per share and splits (Yahoo chart events), cached for six hours."""
    cached = _dividends.get(symbol)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    chart = market_data._json('https://query1.finance.yahoo.com/v8/finance/chart/' + (symbol + '.SA' if B3.fullmatch(symbol) else symbol),
                              {'range': '1y', 'interval': '1mo', 'events': 'div,split'}, {'User-Agent': 'Mozilla/5.0'})
    found = (((chart.get('chart') or {}).get('result') or [{}])[0].get('events') or {})
    result = {'dividends': [], 'splits': []}
    for event in (found.get('dividends') or {}).values():
        amount = market_data.number(event.get('amount')) if isinstance(event, dict) else None
        if amount and amount > 0 and isinstance(event.get('date'), (int, float)):
            result['dividends'].append((datetime.fromtimestamp(event['date'], timezone.utc).date(), amount))
    for event in (found.get('splits') or {}).values():
        top, bottom = (market_data.number(event.get(k)) if isinstance(event, dict) else None for k in ('numerator', 'denominator'))
        if top and bottom and top > 0 and bottom > 0 and top != bottom and isinstance(event.get('date'), (int, float)):
            result['splits'].append((datetime.fromtimestamp(event['date'], timezone.utc).date(), top, bottom))
    result['dividends'].sort()
    result['splits'].sort()
    if len(_dividends) > 1000:
        _dividends.clear()
    _dividends[symbol] = (time.monotonic() + (6 * 3600 if chart else 60), result)
    return result


def dividends(symbol):
    return corporate_events(symbol)['dividends']


def splits(symbol):
    return corporate_events(symbol)['splits']


def change_since(series, today, days):
    """Price change in % over `days` calendar days, or None when the history does not reach that far."""
    start = today - timedelta(days=days)
    # A little slack for long windows (the 1y history starts on the first trading day), none for short ones,
    # so a recent listing never shows its move since listing as a 5-day change.
    if not series or series[0][0] > start + timedelta(days=min(7, days // 10)):
        return None
    before, now = close_on(series, start), close_on(series, today)
    return (now / before - 1) * 100 if before and now else None


def split_adjusted(points, breaks):
    """Traded prices put on today's share basis, so a split never reads as a price move.

    Only points that carry the traded price (`nominal`) are scaled: a plain `close` already comes split-adjusted.
    """
    series = []
    for pt in points:
        day = as_date(pt['time'])
        if 'nominal' not in pt:
            series.append((day, pt['close']))
            continue
        price = pt['nominal']
        for split_day, top, bottom in breaks:
            if day < split_day and top and bottom:
                price *= bottom / top
        series.append((day, price))
    return series


def load_targets(user):
    conn = connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT symbol,price FROM portfolio_targets WHERE user_id=%s', (user,))
            return {symbol: float(price) for symbol, price in cur.fetchall()}
    finally:
        conn.close()


def released_results(symbols):
    """Latest official release the app has verified for each held issuer."""
    if not symbols:
        return []
    conn = None
    try:
        conn = connection()
        with conn.cursor() as cur:
            cur.execute(f'''SELECT symbol,fiscal_year,fiscal_quarter,document FROM official_release_cache
                WHERE status='found' AND symbol IN ({','.join(['%s'] * len(symbols))})''', tuple(symbols))
            rows = cur.fetchall()
    except (DatabaseError, ValueError):
        logger.warning('portfolio_events outcome=release_cache_unavailable')
        return []
    finally:
        if conn:
            conn.close()
    latest = {}
    for symbol, year, quarter, document in rows:
        if symbol not in latest or (year, quarter) > latest[symbol][:2]:
            latest[symbol] = (year, quarter, document if isinstance(document, dict) else {})
    return [{'type': 'results', 'symbol': s, 'date': _release_day_cached(s, y, q, doc), 'year': y, 'quarter': q, 'url': (doc or {}).get('url')}
            for s, (y, q, doc) in sorted(latest.items())]


_release_days = {}


def _release_day_cached(symbol, year, quarter, document):
    key = (symbol, year, quarter, (document or {}).get('url'))
    if key not in _release_days:
        if len(_release_days) > 4096:
            _release_days.clear()
        _release_days[key] = release_day(symbol, document)
    return _release_days[key]


def release_day(symbol, document):
    """The day the cached release says it was published, read from its own text; None when it doesn't say."""
    text = document.get('text') if isinstance(document, dict) else None
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return market_data.publication_date(symbol, text) or None
    except (ValueError, TypeError):
        return None


def load_trades(user):
    conn = connection()
    try:
        with conn.cursor() as cur:
            cur.execute('''SELECT id,symbol,side,status,quantity,price,trade_date,note FROM portfolio_transactions
                WHERE user_id=%s ORDER BY trade_date,id''', (user,))
            return [row_trade(row) for row in cur.fetchall()]
    finally:
        conn.close()


def currency_of(symbol, snapshot):
    return (snapshot.get('currency') or ('BRL' if B3.fullmatch(symbol) else 'USD')).upper()


def build(user, today=None):
    today = today or date.today()
    trades = load_trades(user)
    book, start = positions(trades), today - timedelta(days=365)
    # Positions sold inside the window still need prices, or their sale would count as a loss.
    traded = list(dict.fromkeys([*book, *(t['symbol'] for t in executed(trades) if t['trade_date'] > start)]))
    with ThreadPoolExecutor(max_workers=8) as pool:
        snapshots = dict(zip(traded, pool.map(lambda s: market_data.market_snapshot(s, '1y'), traded)))
        payouts = dict(zip(book, pool.map(dividends, book)))
        breaks = dict(zip(book, pool.map(splits, book)))
    targets = load_targets(user)
    fx = usd_brl() if any(currency_of(s, snapshots[s]) != 'BRL' for s in traded) else None
    rates = {s: 1.0 if currency_of(s, snap) == 'BRL' else fx if currency_of(s, snap) == 'USD' else None for s, snap in snapshots.items()}
    # shortcut: history and flows converted at today's USD/BRL, so 12m return of US holdings ignores FX moves; store FX history to fix.
    closes = {s: [(as_date(pt['time']), pt.get('nominal', pt['close']) * rates[s]) for pt in snapshots[s].get('points', [])] for s in traded if rates[s]}
    rows = []
    for symbol, p in book.items():
        snap = snapshots[symbol]
        currency, rate = currency_of(symbol, snap), rates[symbol]
        native = split_adjusted(snap.get('points', []), breaks.get(symbol, []))
        price, change = market_data.number(snap.get('price')), market_data.number(snap.get('changePercent'))
        value = p['quantity'] * price * rate if price is not None and rate else None
        day_change = value * change / (100 + change) if value is not None and change is not None and change > -100 else None
        cost = p['cost'] * rate if rate else None
        rows.append({'symbol': symbol, 'quantity': p['quantity'], 'averagePrice': p['cost'] / p['quantity'],
                     'currency': currency, 'price': price, 'changePercent': change, 'value': value, 'dayChange': day_change,
                     'cost': cost, 'gain': value - cost if value is not None and cost is not None else None,
                     'gainPercent': (value / cost - 1) * 100 if value is not None and cost else None,
                     'realized': p['realized'], 'asOf': snap.get('asOf'), 'source': snap.get('source'),
                     'assetClass': asset_class(symbol), 'target': targets.get(symbol),
                     'targetUpside': (targets[symbol] / price - 1) * 100 if symbol in targets and price else None,
                     'changes': {f'{n}d': change_since(native, today, n) for n in (5, 30, 60, 90, 365)}})
    total = sum(r['value'] for r in rows if r['value'] is not None)
    for r in rows:
        r['weight'] = r['value'] / total * 100 if total and r['value'] is not None else None
    rows.sort(key=lambda r: -(r['value'] or 0))
    day = sum(r['dayChange'] for r in rows if r['dayChange'] is not None)
    base = total - day
    priced = [{**t, 'price': t['price'] * rates[t['symbol']]} for t in trades if closes.get(t['symbol'])]
    twr, since = time_weighted_return(priced, closes, start) if priced else (None, None)
    events = [{'type': 'planned', 'id': t['id'], 'symbol': t['symbol'], 'side': t['side'], 'date': t['trade_date'].isoformat(),
               'quantity': t['quantity'], 'price': t['price']}
              for t in trades if t['status'] == 'planned']
    for symbol, rows_ in payouts.items():
        for ex_date, amount in rows_:
            shares = held_before(trades, symbol, ex_date)
            if shares > EPSILON:
                events.append({'type': 'dividend', 'symbol': symbol, 'date': ex_date.isoformat(), 'perShare': amount,
                               'amount': amount * shares, 'currency': currency_of(symbol, snapshots[symbol])})
    for symbol, rows_ in breaks.items():
        for split_day, top, bottom in rows_:
            events.append({'type': 'split', 'symbol': symbol, 'date': split_day.isoformat(), 'numerator': top, 'denominator': bottom})
    results = released_results(list(book))
    # Results whose release states no date stay on top, as the newest news of a holding; the rest go by date.
    events = [e for e in results if not e['date']] + sorted(events + [e for e in results if e['date']], key=lambda e: e['date'], reverse=True)
    return {
        'summary': {'value': total, 'cost': sum(r['cost'] for r in rows if r['value'] is not None),
                    'dayChange': day, 'dayChangePercent': day / base * 100 if base > 0 else None,
                    'return12m': twr * 100 if twr is not None else None,
                    'return12mSince': since.isoformat() if since else None, 'currency': 'BRL',
                    'fxUsdBrl': fx, 'unpriced': [r['symbol'] for r in rows if r['value'] is None],
                    'noHistory': [s for s in book if rates[s] and not closes.get(s)]},
        'positions': rows, 'events': events,
        'history': monthly_history(priced, closes, today) if priced else [],
        'transactions': [{**t, 'trade_date': t['trade_date'].isoformat()} for t in reversed(trades)],
    }


def checked(trade: Trade, today=None):
    symbol = trade.symbol.strip().upper()
    if not SYMBOL.fullmatch(symbol):
        raise HTTPException(400, 'Ticker inválido. / Invalid ticker.')
    if trade.status == 'executed' and trade.trade_date > (today or date.today()):
        raise HTTPException(400, 'Operação executada não pode ter data futura. / An executed trade cannot be in the future.')
    return {**trade.model_dump(), 'symbol': symbol, 'note': trade.note.strip()}


def check_ticker(user, values, trade_id=None):
    """A new ticker must be complete; a trade saved before this check keeps its ticker when only its other fields change.
    The check may call the company catalogues, so it holds no database connection or lock while it runs."""
    if trade_id is not None:
        conn = connection()
        try:
            with conn.cursor() as cur:
                cur.execute('SELECT symbol FROM portfolio_transactions WHERE id=%s AND user_id=%s', (trade_id, user))
                stored = cur.fetchone()
        finally:
            conn.close()
        if not stored:
            raise HTTPException(404, 'Operação não encontrada. / Trade not found.')
        if stored[0] == values['symbol']:
            return True  # kept as saved; save() confirms under its lock that nobody changed it meanwhile
    complete_ticker(values['symbol'])
    return False


def save(user, values, trade_id=None):
    kept = bool(values) and check_ticker(user, values, trade_id)
    conn = connection()
    try:
        with conn.cursor() as cur:
            # Serialise one account's writes so the limits and the no-oversell check see every committed trade.
            cur.execute('SELECT pg_advisory_xact_lock(%s)', (int.from_bytes(hashlib.sha256(f'portfolio:{user}'.encode()).digest()[:8], 'big', signed=True),))
            cur.execute('''SELECT id,symbol,side,status,quantity,price,trade_date,note FROM portfolio_transactions
                WHERE user_id=%s''', (user,))
            trades = [row_trade(row) for row in cur.fetchall()]
            if trade_id is not None and not any(t['id'] == trade_id for t in trades):
                raise HTTPException(404, 'Operação não encontrada. / Trade not found.')
            others = [t for t in trades if t['id'] != trade_id]
            if kept and not any(t['id'] == trade_id and t['symbol'] == values['symbol'] for t in trades):
                raise HTTPException(409, 'A operação mudou enquanto você editava. Abra de novo e salve. / The trade changed while you were editing. Open it again and save.')
            if values and trade_id is None and len(trades) >= MAX_TRADES:
                raise HTTPException(400, f'Limite de {MAX_TRADES} operações atingido. / Limit of {MAX_TRADES} trades reached.')
            if values and len({t['symbol'] for t in others} | {values['symbol']}) > MAX_SYMBOLS:
                raise HTTPException(400, f'Limite de {MAX_SYMBOLS} ativos atingido. / Limit of {MAX_SYMBOLS} tickers reached.')
            try:
                positions(others + ([{**values, 'id': trade_id}] if values else []))
            except ValueError:
                raise HTTPException(400, 'A venda supera a quantidade em carteira nessa data. / The sale exceeds the shares held on that date.') from None
            params = (values or {}).get
            if values is None:
                cur.execute('DELETE FROM portfolio_transactions WHERE id=%s AND user_id=%s', (trade_id, user))
            elif trade_id is None:
                cur.execute('''INSERT INTO portfolio_transactions(user_id,symbol,side,status,quantity,price,trade_date,note)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s)''', (user, params('symbol'), params('side'), params('status'),
                                                        params('quantity'), params('price'), params('trade_date'), params('note')))
            else:
                cur.execute('''UPDATE portfolio_transactions SET symbol=%s,side=%s,status=%s,quantity=%s,price=%s,trade_date=%s,note=%s
                    WHERE id=%s AND user_id=%s''', (params('symbol'), params('side'), params('status'), params('quantity'),
                                                    params('price'), params('trade_date'), params('note'), trade_id, user))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@router.get('')
async def get_portfolio(user: str = Depends(require_active_user)):
    return await asyncio.to_thread(build, user)


def complete_ticker(symbol):
    """Turn away a B3 ticker typed without its class number ("PETR" for PETR3 or PETR4), which would be read as a US stock
    with no quote. A US ticker spelled the same way ("VALE") is still taken."""
    if not re.fullmatch(r'[A-Z]{4}|B3SA', symbol):
        return
    import company_search
    found = [item['ticker'].upper() for item in company_search.search_companies(symbol)]
    classes = sorted({t for t in found if B3.fullmatch(t) and t.startswith(symbol)})
    # Without the US catalogue there is no telling a US ticker apart, so the trade is taken rather than turned away.
    if classes and symbol not in found and company_search.us_catalogue_loaded():
        names = ' ou '.join(classes[:3])
        raise HTTPException(400, f'Use o ticker completo, como {names}. / Use the full ticker, such as {names.replace(" ou ", " or ")}.')


@router.post('/transactions', status_code=201)
async def add_trade(trade: Trade, user: str = Depends(require_active_user)):
    await asyncio.to_thread(save, user, checked(trade))
    return {'ok': True}


@router.put('/transactions/{trade_id}')
async def edit_trade(trade_id: int, trade: Trade, user: str = Depends(require_active_user)):
    await asyncio.to_thread(save, user, checked(trade), trade_id)
    return {'ok': True}


class Target(BaseModel):
    price: float | None = Field(None, gt=0, le=1e9)


def save_target(user, symbol, price):
    symbol = symbol.strip().upper()
    if not SYMBOL.fullmatch(symbol):
        raise HTTPException(400, 'Ticker inválido. / Invalid ticker.')
    conn = connection()
    try:
        with conn.cursor() as cur:
            # A target only for a ticker the account trades, so the table stays as bounded as the trades.
            cur.execute('SELECT 1 FROM portfolio_transactions WHERE user_id=%s AND symbol=%s LIMIT 1', (user, symbol))
            if not cur.fetchone():
                raise HTTPException(404, 'Ativo fora da carteira. / Ticker not in your portfolio.')
            cur.execute('DELETE FROM portfolio_targets WHERE user_id=%s AND symbol=%s', (user, symbol))
            if price is not None:
                cur.execute('INSERT INTO portfolio_targets(user_id,symbol,price) VALUES(%s,%s,%s)', (user, symbol, price))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@router.put('/targets/{symbol}')
async def set_target(symbol: str, target: Target, user: str = Depends(require_active_user)):
    await asyncio.to_thread(save_target, user, symbol, target.price)
    return {'ok': True}


@router.delete('/transactions/{trade_id}')
async def delete_trade(trade_id: int, user: str = Depends(require_active_user)):
    await asyncio.to_thread(save, user, None, trade_id)
    return {'ok': True}
