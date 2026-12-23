"""Price history with comparisons, and quarterly multiples computed from the statements, for the asset page."""
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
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
RANGES = {'1d': ('1d', None), '5d': ('5d', None), '30d': ('1mo', 30), '90d': ('6mo', 90), '180d': ('1y', 183), 'ytd': ('1y', 'ytd'),
          '1y': ('1y', None), '5y': ('5y', None), '10y': ('max', 3653), 'max': ('max', None)}
MAX_COMPARE = 4
# Indexes are drawn from the ETF that tracks them, because the quote providers serve tickers, not index levels.
TRACKERS = {'IBOV': 'BOVA11', 'IBOVESPA': 'BOVA11', 'IFIX': 'XFIX11', 'S&P 500': 'SPY', 'SP500': 'SPY', 'S&P500': 'SPY'}
COMPARE_NAME = re.compile(r'[A-Z0-9][A-Z0-9.&-]{0,14}|S&P 500')
_lock = threading.Lock()
_cdi = {}
_fundamentals = {}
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
    raw = snapshot.get('points', [])
    points = _window([{'time': p['time'], 'close': p['close']} for p in raw], page_range, today or date.today())
    # brapi's adjusted close already carries the payouts (its points keep the traded price beside it); the other
    # providers' closes don't, so each payout is reinvested at the close before it.
    if not (snapshot.get('source') == 'brapi' and any('nominal' in p for p in raw)):
        _with_payouts(symbol, points)
    return points


def _with_payouts(symbol, points):
    """Add 'total' to each point: the close with every cash payout since the first point reinvested."""
    if len(points) < 2:
        return
    try:
        payouts = [(e['date'], e['amount']) for e in corporate_events(symbol) or () if e['kind'] == 'dividend']
    except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError):
        return  # the returns then show the price change alone
    days = [_stamp(p['time']).date().isoformat() for p in points]
    payouts = [(d, a) for d, a in payouts if days[0] < d <= days[-1]]
    if not payouts:
        return
    factor, k = 1.0, 0
    for i, point in enumerate(points):
        while k < len(payouts) and payouts[k][0] <= days[i]:
            before = points[i - 1]['close'] if i else point['close']
            factor *= 1 + payouts[k][1] / before if before else 1
            k += 1
        point['total'] = round(point['close'] * factor, 4)


def cdi_index(start, end):
    """Daily CDI from the Central Bank (SGS series 12) compounded into an index that starts at 100."""
    key = (start, end)
    with _lock:
        cached = _cdi.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
    # The Central Bank answers a daily series ten years at a time, so a longer period is read in ten-year pieces.
    rows, piece = [], start
    while piece <= end:
        last = min(end, piece + timedelta(days=3650))
        try:
            response = requests.get('https://api.bcb.gov.br/dados/serie/bcdata.sgs.12/dados',
                                    params={'formato': 'json', 'dataInicial': piece.strftime('%d/%m/%Y'), 'dataFinal': last.strftime('%d/%m/%Y')},
                                    timeout=8)
            response.raise_for_status()
            got = response.json()
        except (requests.RequestException, ValueError):
            rows = []
            break
        rows += got if isinstance(got, list) else []
        piece = last + timedelta(days=1)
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
    """The last known value at each time of the grid, so every line has one point per point of the asset.
    series holds (time, close) or (time, close, total with payouts reinvested)."""
    if not series:
        return []
    times = [row[0] for row in series]
    out = []
    for stamp in grid:
        i = bisect_right(times, _stamp(stamp))
        row = series[i - 1] if i else series[0]
        out.append({'time': stamp, 'close': round(row[1], 4), **({'total': round(row[2], 4)} if len(row) > 2 and row[2] is not None else {})})
    return out


def compare_names(raw):
    names = []
    for name in (raw or '').upper().split(','):
        name = name.strip()
        if name and COMPARE_NAME.fullmatch(name) and name not in names:
            names.append(name)
    return names[:MAX_COMPARE]


_events = {}


def corporate_events(symbol):
    """Every cash payout per share (dividends and, at B3, interest on equity) and every split or reverse split the
    quote providers list for the ticker, oldest first, cached for six hours; None when they don't answer, which is not
    the same as having none. The returns reinvest the payouts."""
    cached = _events.get(symbol)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    chart = market_data._json('https://query1.finance.yahoo.com/v8/finance/chart/' + (symbol + '.SA' if B3.fullmatch(symbol) else symbol),
                              {'range': 'max', 'interval': '3mo', 'events': 'div,split'}, {'User-Agent': 'Mozilla/5.0'})
    answer = ((chart.get('chart') or {}).get('result') or [None])[0] if isinstance(chart, dict) else None
    found, out = (answer or {}).get('events') or {}, []
    day = lambda event: datetime.fromtimestamp(event['date'], timezone.utc).date().isoformat()
    for event in (found.get('dividends') or {}).values():
        amount = market_data.number(event.get('amount')) if isinstance(event, dict) else None
        if amount and amount > 0 and isinstance(event.get('date'), (int, float)):
            out.append({'date': day(event), 'kind': 'dividend', 'amount': round(amount, 6)})
    for event in (found.get('splits') or {}).values():
        top, bottom = (market_data.number(event.get(k)) if isinstance(event, dict) else None for k in ('numerator', 'denominator'))
        if top and bottom and top > 0 and bottom > 0 and top != bottom and isinstance(event.get('date'), (int, float)):
            out.append({'date': day(event), 'kind': 'split' if top > bottom else 'reverseSplit', 'ratio': [top, bottom]})
    out = sorted(out, key=lambda e: e['date']) if answer else None
    if len(_events) > 1000:
        _events.clear()
    _events[symbol] = (time.monotonic() + (6 * 3600 if answer else 60), out)
    return out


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
            values = [(_stamp(p['time']), p['close'], p.get('total')) for p in points]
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


def quarters(symbol):
    """Quarter rows oldest first, from the same filings as the results table: CVM for B3, the SEC for US companies.

    brapi stays the source of quotes; its statements endpoints are not in the current plan, and one source for the
    table and the multiples keeps both on the same figures."""
    with _lock:
        cached = _fundamentals.get(symbol)
        if cached and cached[0] > time.monotonic():
            return cached[1]
    if B3.fullmatch(symbol):
        found = cvm_fundamentals.rows_for(symbol)
        if found is None:
            return []  # still being read in the background
        seconds = 300  # kept no longer than the CVM read itself, which says how long its rows hold
    else:
        import sec_statements
        found = sec_statements.cached_rows(symbol, 'quarterly')
        seconds = FUNDAMENTALS_SECONDS if found else 600
    with _lock:
        if len(_fundamentals) > 500:
            _fundamentals.clear()
        _fundamentals[symbol] = (time.monotonic() + seconds, found)
    return found


def years(symbol):
    """Full-year rows oldest first, the results table's own; None while CVM's annual filings are being read."""
    if B3.fullmatch(symbol):
        return cvm_fundamentals.rows_for(symbol, 'annual')
    import sec_statements
    return sec_statements.cached_rows(symbol, 'annual')


def _ttm(rows, i, field):
    """The twelve months ending at i: as filed, or the sum of the four quarters when they are consecutive."""
    if i >= 0 and field in (rows[i].get('ttm') or {}):
        return rows[i]['ttm'][field]  # the reader's own twelve months, or its word that there are none to give (SEC)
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


def diluted_net(net, dilution):
    """Earnings with dilutive securities counted as shares. A loss stays as it is: those securities would not be
    converted then, so diluted equals basic."""
    if net is None:
        return None
    return net * (dilution or 1) if net > 0 else net


def _common(net, common):
    """What is left for the common shares after preferred dividends and other classes' part, where the company states it."""
    return common if common is not None and net is not None and common < net else net


def known(year):
    """Twelve months of flows without the lines that can't be below zero over a year and are, because a filing moved them
    elsewhere, nor what is worked out from them."""
    below = {k for k in ('da', 'capex', 'interestExpense', 'buyback') if (year.get(k) or 0) < 0}
    below |= {result for line, result in (('da', 'ebitda'), ('capex', 'freeCash')) if line in below}
    return {k: None if k in below else v for k, v in year.items()}


def metrics_at(rows, i, price, shares, paid_per_share, annual=False):
    """Every multiple at row i: flows over the last four quarters, or the row's own full year when annual."""
    r = rows[i]
    ttm = (lambda field: r.get(field)) if annual else (lambda field: _ttm(rows, i, field))
    revenue, ebit, ebitda, net, gross, da, fco, fcl, capex, rnd, sbc, interest, buyback = known({f: ttm(f) for f in (
        'revenue', 'ebit', 'ebitda', 'netIncome', 'grossProfit', 'da', 'operatingCash', 'freeCash', 'capex', 'rnd', 'sbc', 'interestExpense', 'buyback')}).values()
    cap = price * shares if price and shares else None
    # Earnings per share and P/E are diluted: options, convertibles and other dilutive securities count as shares.
    diluted = diluted_net(_common(net, ttm('netCommon')), r.get('dilution'))
    # Without a cash line the net debt is unknown: taking it for zero would overstate the debt.
    net_debt = r['debt'] - r['cash'] if r.get('debt') is not None and r.get('cash') is not None else None
    ev = cap + net_debt if cap is not None and net_debt is not None else None
    invested = r['equity'] + net_debt if r.get('equity') is not None and net_debt is not None else None
    # Five years before, for the growth rates, found by its date so a missing period never shortens the span.
    old = next((j for j in range(i) if 1795 <= (r['end'] - rows[j]['end']).days <= 1860), None)
    then = lambda field: None if old is None else rows[old].get(field) if annual else _ttm(rows, old, field)
    cagr = lambda now, before: ((now / before) ** (1 / 5) - 1) * 100 if now and before and now > 0 and before > 0 else None
    positive = lambda v: v if v is not None and v > 0 else None
    dy = _ratio(paid_per_share, price, 100) if paid_per_share else None
    buyback_yield = _ratio(buyback, cap, 100) if cap else None
    current, inventories = r.get('currentAssets'), r.get('inventories')
    return {
        # Valuation
        'marketCap': cap, 'pe': _ratio(cap, positive(diluted)), 'pb': _ratio(cap, positive(r.get('equity'))),
        'psr': _ratio(cap, positive(revenue)), 'pEbitda': _ratio(cap, positive(ebitda)), 'pEbit': _ratio(cap, positive(ebit)),
        'pFco': _ratio(cap, positive(fco)), 'pFcl': _ratio(cap, positive(fcl)), 'pAssets': _ratio(cap, r.get('assets')),
        'evRevenue': _ratio(ev, positive(revenue)), 'evEbitda': _ratio(ev, positive(ebitda)), 'evEbit': _ratio(ev, positive(ebit)),
        # Free cash flow is the firm's (operating cash less capex), before lenders are paid, so it goes with enterprise value.
        'evFcl': _ratio(ev, positive(fcl)),
        'eps': _ratio(diluted, shares), 'bvps': _ratio(r.get('equity'), shares),
        # Dividends and buybacks
        'dps': paid_per_share or None, 'dividendYield': dy, 'buybackYield': buyback_yield,
        'totalYield': (dy or 0) + (buyback_yield or 0) if dy is not None or buyback_yield is not None else None,
        'payout': _ratio(paid_per_share * shares, positive(net), 100) if paid_per_share and shares else None,
        'retainedEarnings': r.get('retained'),
        # Profitability
        'grossMargin': _ratio(gross, positive(revenue), 100), 'ebitdaMargin': _ratio(ebitda, positive(revenue), 100),
        'ebitMargin': _ratio(ebit, positive(revenue), 100), 'netMargin': _ratio(net, positive(revenue), 100),
        'daEbitda': _ratio(abs(da) if da is not None else None, positive(ebitda), 100),
        'rndRevenue': _ratio(rnd, positive(revenue), 100), 'capexRevenue': _ratio(capex, positive(revenue), 100),
        'capexDa': _ratio(capex, positive(abs(da)) if da is not None else None, 100),
        'capexFco': _ratio(capex, positive(fco), 100), 'sbcFco': _ratio(sbc, positive(fco), 100),
        'ppeAssets': _ratio(r.get('ppe'), positive(r.get('assets')), 100), 'goodwillAssets': _ratio(r.get('goodwill'), positive(r.get('assets')), 100),
        'roe': _ratio(net, positive(r.get('equity')), 100), 'roa': _ratio(net, r.get('assets'), 100),
        'roic': _ratio(ebit * (1 - TAX_RATE), positive(invested), 100) if ebit is not None else None,
        # Growth over five years
        'cagrRevenue5y': cagr(revenue, then('revenue')) if old is not None and r.get('scope') == rows[old].get('scope') else None,
        'cagrEbit5y': cagr(ebit, then('ebit')),
        'cagrProfit5y': cagr(net, then('netIncome')), 'cagrEps5y': cagr(ttm('epsNow'), then('epsNow')),
        'cagrFco5y': cagr(fco, then('operatingCash')),
        # Leverage and liquidity
        'netDebtEbitda': _ratio(net_debt, positive(ebitda)), 'netDebtEquity': _ratio(net_debt, positive(r.get('equity'))),
        'debtEquity': _ratio(r.get('debt'), positive(r.get('equity'))),
        'currentRatio': _ratio(current, r.get('currentLiabilities')),
        'quickRatio': _ratio(current - (inventories or 0), r.get('currentLiabilities')) if current is not None else None,
        'interestCoverage': _ratio(ebit, positive(interest)),
    }


def _long_series(symbol):
    """Monthly closes as far back as the provider goes (for year ends ten years back), else five years of daily ones."""
    snapshot = market_data.market_snapshot(symbol, 'max')
    if not snapshot.get('points'):
        snapshot = market_data.market_snapshot(symbol, '5y')
    series = sorted((_stamp(p['time']).date(), p.get('nominal') or p['close']) for p in snapshot.get('points', []))
    return series, snapshot.get('source') == 'brapi'


def _scale(rows, shares, ratio):
    """Ticker units per company share, to put CVM's counts on this ticker's basis.

    The ratio from the latest filing's own classes holds across a split, since the counts and the traded prices
    of each year are on that year's basis; today's count over the last filed one would carry a later split back."""
    if ratio:
        return ratio
    latest = next((r['shares'] for r in reversed(rows) if r.get('shares')), None)
    return shares / latest if shares and latest else 1


def share_ratio(symbol, price):
    """Ticker units per company share in the latest quarterly filing, from its per-class counts; None outside B3."""
    if not B3.fullmatch(symbol):
        return None
    rows = quarters(symbol)
    if not rows or not rows[-1].get('shares') or 'sharesOn' not in rows[-1]:
        return None
    basis = class_basis(symbol, price, rows[-1])
    return basis / rows[-1]['shares'] if basis else None


def _cap_at(rows, shares, series, traded_basis, ratio=None):
    """Market value at each row's end: that day's close times the share count on the same basis as the price."""
    scale = _scale(rows, shares, ratio)

    def cap(row):
        price = _on_day(series, row['end'])
        count = (row['shares'] * scale if row.get('shares') else _shares_then(row)) if traded_basis else shares
        return price * count if price and count else None
    return cap


def dividend_yield_5y(full, shares, series, traded_basis, ratio=None):
    """The average dividend yield of the last five fiscal years: dividends paid in each over the market value at its end.

    A year whose cash flow came in without a dividend line paid nothing and counts as zero; a year without a cash
    flow statement is unknown and stays out. With no payout in any year the yield is unknown, not zero."""
    cap = _cap_at(full, shares, series, traded_basis, ratio)
    last = full[-5:]
    if not any(row.get('dividends') for row in last):
        return None
    yields = [(row.get('dividends') or 0) / value * 100 for row in last
              if (row.get('dividends') is not None or row.get('operatingCash') is not None) and (value := cap(row))]
    return sum(yields) / len(yields) if len(yields) >= 3 else None


def _paid_before(payouts, day):
    return sum(amount for paid, amount in payouts if day - timedelta(days=365) < paid <= day) or None


def in_shares(rows, shares):
    """CVM counts some filers state in thousands in every period, with no EPS or other period to tell (Minasmáquinas,
    CSU): a count about a thousand times below today's count from the quote provider is in thousands."""
    def fix(row):
        count = row.get('shares')
        if not shares or not count or not 250 < shares / count < 4000:
            return row
        row = {**row, **{k: row[k] * 1000 for k in ('shares', 'sharesOn', 'sharesPn') if row.get(k)}}
        if row.get('netIncome') is not None:
            row['eps'] = row['netIncome'] / row['shares']
        return row
    return [fix(row) for row in rows] if rows else rows


def _split_factor(splits, since, until):
    """How many shares of the day until one share of the day since became. splits: (day, top, bottom)."""
    factor = 1.0
    for day, top, bottom in splits:
        # The provider also lists spin-offs as odd ratios (1,118 for 1,000), which adjust the price and give no shares.
        ratio = Fraction(top / bottom).limit_denominator(100)
        if since < day <= until and abs(ratio - top / bottom) < 1e-6 and min(ratio.numerator, ratio.denominator) <= 20:
            factor *= top / bottom
    return factor


def splits_since_counted(symbol, rows):
    """What a split after the last filed count multiplies it by, to go with today's price. A count that already moved by
    that ratio since the period before is on the new basis (the filing was written after the split)."""
    last, before = rows[-1], rows[-2].get('shares') if len(rows) > 1 else None
    factor = _split_factor(portfolio.splits(symbol), last.get('counted') or last['end'], date.today())
    moved = last['shares'] / before if before and last.get('shares') else 1
    return 1.0 if factor != 1 and abs(moved / factor - 1) < 0.1 else factor


def _eps_on_one_basis(symbol, rows):
    """The rows with 'epsNow': each period's earnings per share on the last row's share basis, for the growth over years.
    Without the provider's word on splits there is no telling the basis, so the growth stays empty."""
    events = corporate_events(symbol) if rows else None
    if events is None:
        return rows
    splits = [(date.fromisoformat(e['date']), *e['ratio']) for e in events if e['kind'] != 'dividend']
    day = lambda r: r.get('counted') or r['end']
    return [{**r, 'epsNow': r['eps'] / _split_factor(splits, day(r), day(rows[-1]))} if r.get('eps') is not None else r for r in rows]


def latest_multiples(symbol, price, shares, ratio=None):
    """Every multiple at today's price, from the last four quarters.

    The last full year stands in for all of it only while no later quarter is out (or none is ever filed). Past that, a
    multiple the last twelve months don't give, for a loss or a missing line, stays empty: last year's would pass for
    today's. Five-year growth needs twenty quarters, more than CVM's reading holds, so it may come from the full years."""
    rows, full = in_shares(quarters(symbol), shares), in_shares(years(symbol), shares) or []
    rows, full = _eps_on_one_basis(symbol, rows), _eps_on_one_basis(symbol, full)
    payouts = portfolio.dividends(symbol)
    paid = _paid_before(payouts, date.today())
    recent = metrics_at(rows, len(rows) - 1, price, shares, paid) if rows else {}
    yearly = metrics_at(full, len(full) - 1, price, shares, paid, annual=True) if full else {}
    if not recent and not yearly:
        return {}
    same = not rows or full and full[-1]['end'] >= rows[-1]['end']
    out = {k: recent.get(k) if recent.get(k) is not None else yearly.get(k) if same or k.startswith('cagr') else None
           for k in set(recent) | set(yearly)}
    out['dividendYield5y'] = dividend_yield_5y(full, shares, *_long_series(symbol), ratio) if full else None
    return out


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
    return bool(B3.fullmatch(symbol)) and (cvm_fundamentals.pending(symbol) or cvm_fundamentals.pending(symbol, 'annual'))


# Payouts per share and share counts don't come on one basis across splits, so these keep only today's value.
NO_HISTORY = frozenset(('dividendYield', 'payout', 'dps', 'totalYield', 'dividendYield5y'))


HISTORY_YEARS = 10


def multiples_history(symbol, metric, shares, ratio=None):
    """The metric at each fiscal year end of the last ten years, at that day's closing price, from the results table's rows.

    brapi's history carries the traded price, which goes with that year's own share count (net income over EPS when the
    filing gives no count); Yahoo and Twelve Data closes are already on today's share basis, so they go with today's
    count. Neither is dividend-adjusted. None while CVM's annual filings are still being read."""
    if metric in NO_HISTORY:
        return []
    rows = in_shares(years(symbol), shares)
    if rows is None:
        return None
    if not rows:
        return []
    rows = _eps_on_one_basis(symbol, rows) if metric == 'cagrEps5y' else rows
    first = max(0, len(rows) - HISTORY_YEARS)  # earlier years stay in, for the five-year growth of the first ones shown
    series, traded_basis = _long_series(symbol)
    scale = _scale(rows, shares, ratio)
    points = []
    for i, row in enumerate(rows):
        if i < first:
            continue
        price = _on_day(series, row['end'])
        count = (row['shares'] * scale if row.get('shares') else _shares_then(row)) if traded_basis else shares
        # Ratios on the statements alone (margins, ROE, leverage) need no price or share count.
        value = metrics_at(rows, i, price, count, None, annual=True).get(metric)
        if value is not None:
            points.append({'time': row['end'].isoformat(), 'value': round(value, 4)})
    return points


def eps_and_price(symbol, shares, ratio=None):
    """Earnings per share and the closing price at each fiscal year end of the last ten years, on one share basis.

    The share count is the one the multiples' history uses, so price over EPS here is that year's P/E. None while
    CVM's annual filings are still being read."""
    rows = in_shares(years(symbol), shares)
    if rows is None:
        return None
    rows = rows[-HISTORY_YEARS:]
    if not rows:
        return []
    series, traded_basis = _long_series(symbol)
    scale = _scale(rows, shares, ratio)
    points = []
    for row in rows:
        count = (row['shares'] * scale if row.get('shares') else _shares_then(row)) if traded_basis else shares
        eps = diluted_net(row.get('netIncome'), row.get('dilution')) / count if row.get('netIncome') is not None and count else None
        price = _on_day(series, row['end'])
        if eps is not None or price is not None:
            points.append({'time': row['end'].isoformat(), 'eps': round(eps, 4) if eps is not None else None,
                           'price': round(price, 4) if price is not None else None})
    return points


# Results table ---------------------------------------------------------------------------------------------------------

TABLE_FLOWS = ('revenue', 'ebitda', 'da', 'ebit', 'financialResult', 'taxes', 'discontinued', 'netIncome', 'operatingCash', 'capex', 'freeCash', 'sbc', 'buyback', 'dividends')
TABLE_STOCKS = ('equity', 'cash', 'debt', 'debtWithLeases')
QUARTER_ROWS = 28  # every quarter read; Premium picks how many to see, the page starts at twelve


def _table_row(row, flows, cap, ttm_net=None, ttm_dividends=None, ttm_ebitda=None, quarterly=False):
    """One line of the results table: the period's own figures and the ratios built from them."""
    flows = flows if quarterly else known(flows)  # one quarter may take back part of the year
    out = {'end': row['end'].isoformat(), **{k: flows.get(k) for k in TABLE_FLOWS}, **{k: row.get(k) for k in TABLE_STOCKS}}
    if quarterly:
        # The company's own fiscal quarter; B3 companies report on the calendar, so theirs follows the end date.
        end = row['end']
        out['fiscalYear'] = row.get('fiscalYear') or end.year
        out['fiscalQuarter'] = row.get('fiscalQuarter') or (end.month - 1) // 3 + 1
    if out['da'] is not None:
        out['da'] = -abs(out['da'])  # a cost, shown as it reduces EBITDA down to EBIT
    if out['capex'] is not None:
        out['capex'] = -out['capex']  # an outflow, shown as it takes the operating cash flow down to the free one
    # A quarter's ratios on a year's basis need four quarters; one quarter alone would overstate debt against EBITDA.
    year_ebitda = ttm_ebitda if quarterly else flows.get('ebitda')
    debt, cash = row.get('debt'), row.get('cash')
    out['netDebt'] = debt - cash if debt is not None and cash is not None else None
    out['netDebtEbitda'] = _ratio(out['netDebt'], year_ebitda if year_ebitda and year_ebitda > 0 else None)
    revenue, net = flows.get('revenue'), flows.get('netIncome')
    year_net = ttm_net if quarterly else net
    year_dividends = ttm_dividends if quarterly else flows.get('dividends')
    out['ebitdaMargin'] = _ratio(flows.get('ebitda'), revenue if revenue and revenue > 0 else None, 100)
    out['netMargin'] = _ratio(net, revenue if revenue and revenue > 0 else None, 100)
    if row.get('yearAgo'):
        out['yearAgo'] = _year_ago(row['yearAgo'])
    out['roe'] = _ratio(year_net, row.get('equity') if row.get('equity') and row['equity'] > 0 else None, 100)
    out['payout'] = _ratio(flows.get('dividends'), net if net and net > 0 else None, 100)
    # The period's own, diluted.
    out['eps'] = _ratio(diluted_net(_common(net, flows.get('netCommon')), row.get('dilution')), row.get('shares') if row.get('shares') and row['shares'] > 0 else None)
    out['dy'] = _ratio(year_dividends, cap, 100) if cap else None
    return out


def _year_ago(figures):
    """The year before as this period's filing restates it, with its margins, which the change over a year is measured against.
    A None says that no filing gives that year on this basis, so there is no change to show, in the margin either."""
    revenue = figures['revenue'] if (figures.get('revenue') or 0) > 0 else None
    out = dict(figures)
    for name, part in (('ebitdaMargin', 'ebitda'), ('netMargin', 'netIncome')):
        value = _ratio(figures.get(part), revenue, 100)
        if value is not None or any(k in figures and figures[k] is None for k in ('revenue', part)):
            out[name] = value
    return out


def statement_table(symbol, period, shares, ratio=None):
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
    found, recent = in_shares(found, shares), in_shares(recent, shares)
    series, traded_basis = _long_series(symbol)
    cap_at = _cap_at(recent or found or [], shares, series, traded_basis, ratio)

    def ttm(rows, i, field):
        return _ttm(rows, i, field)

    out = []
    shown = len(found) - (QUARTER_ROWS if not annual else len(found))
    for i, row in enumerate(found):
        if i < shown:
            continue
        flows = {k: row.get(k) for k in (*TABLE_FLOWS, 'netCommon')}
        if annual:
            out.append(_table_row(row, flows, cap_at(row)))
        else:
            out.append(_table_row(row, flows, cap_at(row), ttm(found, i, 'netIncome'), ttm(found, i, 'dividends'), ttm(found, i, 'ebitda'), quarterly=True))
    # The last twelve months, when the quarters run past the last full year.
    if annual and recent and len(recent) >= 4 and (not found or recent[-1]['end'] > found[-1]['end']):
        i = len(recent) - 1
        flows = {k: ttm(recent, i, k) for k in (*TABLE_FLOWS, 'netCommon')}
        if flows['revenue'] is not None or flows['netIncome'] is not None:
            line = _table_row(recent[-1], flows, cap_at(recent[-1]))
            line['ttm'] = True
            line.pop('yearAgo', None)  # that of its last quarter alone
            out.append(line)
    # Banks and insurers split their balance sheet by no term and have no EBITDA; a company that only lacks the EBITDA isn't one.
    financial = not any(r.get('currentAssets') is not None or r.get('ebitda') is not None for r in (*found, *(recent or [])))
    return {'rows': out, 'pending': False, 'currency': currency, 'partial': bool(partial), 'financial': financial}
