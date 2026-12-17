"""Price history with comparisons, and quarterly multiples computed from the statements, for the asset page."""
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
import os
import re
import threading
import time

import requests

import cvm_fundamentals
import market_data
import portfolio
from portfolio import B3

# The page's periods, read through the snapshot periods market_data already caches, then trimmed to their window.
RANGES = {'1d': ('1d', None), '5d': ('5d', None), '30d': ('1mo', 30), '90d': ('6mo', 90), 'ytd': ('1y', 'ytd'),
          '1y': ('1y', None), '5y': ('5y', None)}
MAX_COMPARE = 4
# Indexes are drawn from the ETF that tracks them, because the quote providers serve tickers, not index levels.
TRACKERS = {'IBOV': 'BOVA11', 'IBOVESPA': 'BOVA11', 'IFIX': 'XFIX11', 'S&P 500': 'SPY', 'SP500': 'SPY', 'S&P500': 'SPY'}
COMPARE_NAME = re.compile(r'[A-Z0-9][A-Z0-9.&-]{0,14}|S&P 500')
_lock = threading.Lock()
_cdi = {}
_fundamentals = {}
_brapi_empty = {}
FUNDAMENTALS_SECONDS, CDI_SECONDS = 12 * 3600, 6 * 3600
# shortcut: ROIC uses Brazil's 34% combined income tax rate on EBIT for every company; good enough for a trend line.
TAX_RATE = 0.34


def _stamp(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc)
    text = str(value)
    parsed = datetime.fromisoformat(text.replace('Z', '+00:00')) if 'T' in text or ' ' in text else datetime.fromisoformat(text + 'T00:00:00')
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _window(points, page_range, today):
    days = RANGES[page_range][1]
    if not days or not points:
        return points
    start = date(today.year, 1, 1) if days == 'ytd' else today - timedelta(days=days)
    kept = [p for p in points if _stamp(p['time']).date() >= start]
    return kept if len(kept) > 1 else points[-2:]


def price_points(symbol, page_range, today=None):
    snapshot = market_data.market_snapshot(symbol, RANGES[page_range][0])
    points = [{'time': p['time'], 'close': p['close']} for p in snapshot.get('points', [])]
    return _window(points, page_range, today or date.today())


def cdi_index(start, end):
    """Daily CDI from the Central Bank (SGS series 12) compounded into an index that starts at 100."""
    key = (start, end)
    with _lock:
        cached = _cdi.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
    try:
        response = requests.get('https://api.bcb.gov.br/dados/serie/bcdata.sgs.12/dados',
                                params={'formato': 'json', 'dataInicial': start.strftime('%d/%m/%Y'), 'dataFinal': end.strftime('%d/%m/%Y')},
                                timeout=8)
        response.raise_for_status()
        rows = response.json()
    except (requests.RequestException, ValueError):
        rows = []
    level, index = 100.0, []
    for row in rows if isinstance(rows, list) else []:
        try:
            day = datetime.strptime(row['data'], '%d/%m/%Y').replace(tzinfo=timezone.utc)
            rate = float(str(row['valor']).replace(',', '.'))
        except (KeyError, TypeError, ValueError):
            continue
        level *= 1 + rate / 100
        index.append((day, level))
    with _lock:
        if len(_cdi) > 200:
            _cdi.clear()
        _cdi[key] = (time.monotonic() + (CDI_SECONDS if index else 120), index)
    return index


def _on_grid(grid, series):
    """The last known value at each time of the grid, so every line has one point per point of the asset."""
    if not series:
        return []
    times = [t for t, _ in series]
    out = []
    for stamp in grid:
        i = bisect_right(times, _stamp(stamp))
        value = series[i - 1][1] if i else series[0][1]
        out.append({'time': stamp, 'close': round(value, 4)})
    return out


def compare_names(raw):
    names = []
    for name in (raw or '').upper().split(','):
        name = name.strip()
        if name and COMPARE_NAME.fullmatch(name) and name not in names:
            names.append(name)
    return names[:MAX_COMPARE]


def history(symbol, page_range, compare, today=None):
    today = today or date.today()
    main = price_points(symbol, page_range, today)
    grid = [p['time'] for p in main]
    series = [{'label': symbol, 'points': main}]
    for name in compare_names(compare):
        if name == symbol:
            continue
        if not grid:
            series.append({'label': name, 'points': []})
            continue
        if name == 'CDI':
            first = _stamp(grid[0]).date()
            values = cdi_index(first - timedelta(days=7), today)
        else:
            try:
                points = price_points(TRACKERS.get(name, name), page_range, today)
            except ValueError:  # a name the quote providers can't read draws no line and leaves the others as they are
                points = []
            values = [(_stamp(p['time']), p['close']) for p in points]
        values.sort(key=lambda row: row[0])
        series.append({'label': name, **({'tracker': TRACKERS[name]} if name in TRACKERS else {}), 'points': _on_grid(grid, values)})
    return {'range': page_range, 'series': series}


# Quarterly statements -------------------------------------------------------------------------------------------------

def _n(row, *names):
    for name in names:
        value = market_data.number(row.get(name))
        if value is not None:
            return value
    return None


def _sum(row, *names):
    values = [market_data.number(row.get(name)) for name in names]
    found = [v for v in values if v is not None]
    return sum(found) if found else None


def _statement(kind, symbol):
    token = os.getenv('BRAPI_API_KEY', '').strip()
    if not token:
        return []
    body = market_data._json(f'https://brapi.dev/api/v2/stocks/{kind}', {'symbols': symbol, 'period': 'quarterly'},
                             {'Authorization': f'Bearer {token}'})
    rows = next((r.get('data') for r in body.get('results', []) if isinstance(r, dict) and r.get('symbol') == symbol), None)
    return [r for r in rows if isinstance(r, dict) and r.get('endDate')] if isinstance(rows, list) else []


def quarters(symbol):
    """Quarter rows of income statement and balance sheet joined by period end, oldest first: brapi or CVM for B3, the SEC for US."""
    with _lock:
        cached = _fundamentals.get(symbol)
        if cached and cached[0] > time.monotonic():
            return cached[1]
    rows = {}
    if B3.fullmatch(symbol):
        with _lock:
            denied = _brapi_empty.get(symbol, 0) > time.monotonic()
        for kind in ('income-statement', 'balance-sheet') if not denied else ():
            for row in _statement(kind, symbol):
                if str(row.get('type', 'quarterly')).lower() in ('quarterly', 'quarter'):
                    rows.setdefault(str(row['endDate'])[:10], {}).update(row)
        if not rows:
            # brapi's plan may not serve statements; CVM's open data has them, read in the background.
            with _lock:
                _brapi_empty[symbol] = time.monotonic() + 1800
            found = cvm_fundamentals.rows_for(symbol)
            if found is None:
                return []
            with _lock:
                # Kept no longer than the CVM read itself, which says how long its rows hold.
                _fundamentals[symbol] = (time.monotonic() + 300, found)
            return found
    else:
        # US companies: the SEC's quarterly filings, computed at the page's price instead of a paid statistics feed.
        import sec_statements
        found = sec_statements.cached_rows(symbol, 'quarterly')
        with _lock:
            _fundamentals[symbol] = (time.monotonic() + (FUNDAMENTALS_SECONDS if found else 600), found)
        return found
    joined = []
    for end, row in sorted(rows.items()):
        try:
            day = date.fromisoformat(end)
        except ValueError:
            continue
        joined.append({
            'end': day, 'revenue': _n(row, 'totalRevenue'), 'grossProfit': _n(row, 'grossProfit'),
            'ebit': _n(row, 'ebit', 'cleanEbit'), 'ebitda': _n(row, 'cleanEbitda'), 'netIncome': _n(row, 'netIncome'),
            'eps': _n(row, 'basicEarningsPerShare', 'earningsPerShare', 'basicEarningsPerCommonShare'),
            'assets': _n(row, 'totalAssets'), 'equity': _n(row, 'shareholdersEquity', 'totalStockholderEquity'),
            'currentAssets': _n(row, 'totalCurrentAssets'), 'currentLiabilities': _n(row, 'currentLiabilities', 'totalCurrentLiabilities'),
            'cash': _sum(row, 'cash', 'shortTermInvestments'),
            'debt': _sum(row, 'loansAndFinancing', 'longTermLoansAndFinancing', 'debentures', 'longTermDebentures')
                    if _sum(row, 'loansAndFinancing', 'longTermLoansAndFinancing') is not None else _sum(row, 'shortLongTermDebt', 'longTermDebt'),
        })
    with _lock:
        if len(_fundamentals) > 500:
            _fundamentals.clear()
        _fundamentals[symbol] = (time.monotonic() + (FUNDAMENTALS_SECONDS if joined else 300), joined)
    return joined


def _ttm(rows, i, field):
    """Sum of the four quarters ending at i, only when they are four consecutive quarters."""
    if i < 3:
        return None
    window = rows[i - 3:i + 1]
    if (window[-1]['end'] - window[0]['end']).days > 300:
        return None
    values = [r.get(field) for r in window]
    return sum(values) if all(v is not None for v in values) else None


def _ratio(a, b, scale=1):
    return a / b * scale if a is not None and b not in (None, 0) else None


def _on_day(series, day):
    times = [d for d, _ in series]
    i = bisect_right(times, day)
    return series[i - 1][1] if i else None


def _shares_then(row):
    """Shares outstanding in that quarter, from its net income over its earnings per share."""
    if row.get('netIncome') and row.get('eps'):
        shares = row['netIncome'] / row['eps']
        return shares if shares > 0 else None
    return None


def metrics_at(rows, i, price, shares, paid_per_share):
    r = rows[i]
    revenue, ebit, ebitda, net, gross = (_ttm(rows, i, f) for f in ('revenue', 'ebit', 'ebitda', 'netIncome', 'grossProfit'))
    cap = price * shares if price and shares else None
    net_debt = r['debt'] - (r['cash'] or 0) if r['debt'] is not None else None
    ev = cap + net_debt if cap is not None and net_debt is not None else None
    invested = r['equity'] + net_debt if r['equity'] is not None and net_debt is not None else None
    old = i - 20  # five years of quarters back, for the growth rates
    revenue_then = _ttm(rows, old, 'revenue') if old >= 3 else None
    net_then = _ttm(rows, old, 'netIncome') if old >= 3 else None
    cagr = lambda now, then: ((now / then) ** (1 / 5) - 1) * 100 if now and then and now > 0 and then > 0 else None
    positive = lambda v: v if v is not None and v > 0 else None
    return {
        'marketCap': cap, 'pe': _ratio(cap, positive(net)), 'pb': _ratio(cap, positive(r['equity'])),
        'evEbitda': _ratio(ev, positive(ebitda)), 'evEbit': _ratio(ev, positive(ebit)), 'pEbit': _ratio(cap, positive(ebit)),
        'pAssets': _ratio(cap, r['assets']), 'psr': _ratio(cap, positive(revenue)),
        'eps': _ratio(net, shares), 'bvps': _ratio(r['equity'], shares),
        'dividendYield': _ratio(paid_per_share, price, 100) if paid_per_share else None,
        'payout': _ratio(paid_per_share * shares, positive(net), 100) if paid_per_share and shares else None,
        'roe': _ratio(net, positive(r['equity']), 100), 'roa': _ratio(net, r['assets'], 100),
        'roic': _ratio(ebit * (1 - TAX_RATE), positive(invested), 100) if ebit is not None else None,
        'grossMargin': _ratio(gross, positive(revenue), 100), 'ebitdaMargin': _ratio(ebitda, positive(revenue), 100),
        'netMargin': _ratio(net, positive(revenue), 100),
        'netDebtEbitda': _ratio(net_debt, positive(ebitda)), 'netDebtEquity': _ratio(net_debt, positive(r['equity'])),
        'currentRatio': _ratio(r['currentAssets'], r['currentLiabilities']),
        'cagrRevenue5y': cagr(revenue, revenue_then), 'cagrProfit5y': cagr(net, net_then),
    }


def _paid_before(payouts, day):
    return sum(amount for paid, amount in payouts if day - timedelta(days=365) < paid <= day) or None


def latest_multiples(symbol, price, shares):
    """Every multiple at today's price from the latest quarter; None where the statements don't give it."""
    rows = quarters(symbol)
    if not rows:
        return {}
    return metrics_at(rows, len(rows) - 1, price, shares, _paid_before(portfolio.dividends(symbol), date.today()))


def class_basis(symbol, price, row):
    """Shares counted in units of this ticker: each class (ON, PN) at its own price, over this ticker's price.

    CVM gives one count per class, while the page quotes one ticker; a unit (SANB11) or the other class trades
    at another price, so multiplying this ticker's price by every share would misstate the company's value."""
    on, pn = row.get('sharesOn'), row.get('sharesPn')
    if not price or (on is None and pn is None) or not B3.fullmatch(symbol):
        return None
    root, suffix = symbol[:4], int(re.search(r'\d+$', symbol).group())
    def quote(candidates):
        for code in candidates:
            if code == symbol:
                return price
            value = market_data.number(market_data.market_snapshot(code, '1d', quote_only=True).get('price'))
            if value:
                return value
        # A class with no quote of its own is valued at this ticker's price, except for a unit, which holds several shares.
        return price if suffix != 11 else None
    value = 0.0
    if on:
        p = quote([symbol] if suffix == 3 else [root + '3'])
        if p is None:
            return None
        value += on * p
    if pn:
        p = quote([symbol] if 4 <= suffix <= 8 else [root + '4', root + '5', root + '6'])  # PN, PNA to PND
        if p is None:
            return None
        value += pn * p
    return value / price if value else None


def from_cvm(symbol):
    """True when this issuer's statements came from CVM's open data rather than brapi."""
    with _lock:
        cached = _fundamentals.get(symbol)
    return bool(cached and cached[1] and 'shares' in cached[1][-1])


def pending(symbol):
    """True while the statements behind the multiples are still being read."""
    return bool(B3.fullmatch(symbol)) and cvm_fundamentals.pending(symbol)


# Payouts per share and share counts don't come on one basis across splits, so these keep only today's value.
NO_HISTORY = frozenset(('dividendYield', 'payout'))


def multiples_history(symbol, metric, shares):
    """The metric at each quarter end of the last five years, at that day's closing price.

    brapi's history carries the traded price, which goes with that quarter's own share count (net income over EPS);
    a quarter without EPS keeps only the ratios from the statements. Yahoo and Twelve Data closes are already on
    today's share basis, so they go with today's count. Neither is dividend-adjusted."""
    rows = quarters(symbol)
    if not rows or metric in NO_HISTORY:
        return []
    snapshot = market_data.market_snapshot(symbol, '5y')
    traded_basis = snapshot.get('source') == 'brapi'
    # CVM counts go on this ticker's basis by the ratio of today's basis to today's count.
    scale = shares / rows[-1]['shares'] if shares and rows[-1].get('shares') else 1
    series = [(_stamp(p['time']).date(), p.get('nominal') or p['close']) for p in snapshot.get('points', [])]
    start = date.today() - timedelta(days=5 * 366)
    points = []
    for i, row in enumerate(rows):
        if row['end'] < start:
            continue
        price, count = _on_day(series, row['end']), (row['shares'] * scale if row.get('shares') else _shares_then(row)) if traded_basis else shares
        # Ratios on the statements alone (margins, ROE, leverage) need no price or share count.
        value = metrics_at(rows, i, price, count, None).get(metric)
        if value is not None:
            points.append({'time': row['end'].isoformat(), 'value': round(value, 4)})
    return points


# Results table ---------------------------------------------------------------------------------------------------------

TABLE_FLOWS = ('revenue', 'ebitda', 'ebit', 'financialResult', 'taxes', 'discontinued', 'netIncome', 'freeCash', 'dividends')
TABLE_STOCKS = ('equity', 'cash', 'debt', 'debtWithLeases')
QUARTER_ROWS = 12


def _table_row(row, flows, cap, ttm_net=None, ttm_dividends=None):
    """One line of the results table: the period's own figures and the ratios built from them."""
    out = {'end': row['end'].isoformat(), **{k: flows.get(k) for k in TABLE_FLOWS}, **{k: row.get(k) for k in TABLE_STOCKS}}
    revenue, net = flows.get('revenue'), flows.get('netIncome')
    year_net = ttm_net if ttm_net is not None else net
    year_dividends = ttm_dividends if ttm_dividends is not None else flows.get('dividends')
    out['ebitdaMargin'] = _ratio(flows.get('ebitda'), revenue if revenue and revenue > 0 else None, 100)
    out['netMargin'] = _ratio(net, revenue if revenue and revenue > 0 else None, 100)
    out['roe'] = _ratio(year_net, row.get('equity') if row.get('equity') and row['equity'] > 0 else None, 100)
    out['payout'] = _ratio(flows.get('dividends'), net if net and net > 0 else None, 100)
    out['dy'] = _ratio(year_dividends, cap, 100) if cap else None
    return out


def statement_table(symbol, period, shares):
    """{'rows', 'pending', 'currency'}: full years (with the last twelve months) or quarters, newest last."""
    import sec_statements
    annual = period == 'annual'
    if B3.fullmatch(symbol):
        found = cvm_fundamentals.rows_for(symbol, 'annual' if annual else 'quarterly')
        recent = cvm_fundamentals.rows_for(symbol) if annual else found
        if found is None or recent is None:
            return {'rows': [], 'pending': True, 'currency': 'BRL'}
        currency = 'BRL'
        # A read that missed an archive shows what it got and says so; the next visit after a while reads again.
        partial = cvm_fundamentals.partial(symbol, 'annual' if annual else 'quarterly') or (annual and cvm_fundamentals.partial(symbol))
    else:
        found = sec_statements.cached_rows(symbol, period)
        recent = sec_statements.cached_rows(symbol, 'quarterly') if annual else found
        currency, partial = 'USD', False
    snapshot = market_data.market_snapshot(symbol, '5y')
    traded_basis = snapshot.get('source') == 'brapi'
    series = [(_stamp(p['time']).date(), p.get('nominal') or p['close']) for p in snapshot.get('points', [])]
    latest_count = (recent or found or [{}])[-1].get('shares')
    scale = shares / latest_count if shares and latest_count else 1

    def cap_at(row):
        price = _on_day(series, row['end'])
        count = (row['shares'] * scale if row.get('shares') else None) if traded_basis else shares
        return price * count if price and count else None

    def ttm(rows, i, field):
        return _ttm(rows, i, field)

    out = []
    shown = len(found) - (QUARTER_ROWS if not annual else len(found))
    for i, row in enumerate(found):
        if i < shown:
            continue
        flows = {k: row.get(k) for k in TABLE_FLOWS}
        if annual:
            out.append(_table_row(row, flows, cap_at(row)))
        else:
            out.append(_table_row(row, flows, cap_at(row), ttm(found, i, 'netIncome'), ttm(found, i, 'dividends')))
    # The last twelve months, when the quarters run past the last full year.
    if annual and recent and len(recent) >= 4 and (not found or recent[-1]['end'] > found[-1]['end']):
        i = len(recent) - 1
        flows = {k: ttm(recent, i, k) for k in TABLE_FLOWS}
        if flows['revenue'] is not None or flows['netIncome'] is not None:
            line = _table_row(recent[-1], flows, cap_at(recent[-1]))
            line['ttm'] = True
            out.append(line)
    return {'rows': out, 'pending': False, 'currency': currency, 'partial': bool(partial)}
