"""Annual and quarterly statement lines of a US company from the SEC's companyfacts, for the asset page's results table.

10-Qs report cash flows year to date, so a quarter is its year-to-date total less the one before it, and the
fourth quarter is the full year less the first nine months."""
from datetime import date, timedelta
import logging
import threading
import time

import requests

import company_financials

logger = logging.getLogger('uvicorn.error')
_lock = threading.Lock()
_cache = {}
DAY = 86400
QUARTERS = 28

FLOW_TAGS = {
    'grossProfit': ('GrossProfit',),
    'revenue': ('RevenueFromContractWithCustomerExcludingAssessedTax', 'Revenues', 'SalesRevenueNet', 'RevenueFromContractWithCustomerIncludingAssessedTax'),
    'netIncome': ('NetIncomeLoss', 'ProfitLoss'),
    'ebit': ('OperatingIncomeLoss',),
    # Microsoft and others report D&A only as "depreciation, amortization and other" in the cash flow statement.
    'da': ('DepreciationDepletionAndAmortization', 'DepreciationAndAmortization', 'DepreciationAmortizationAndOther',
           'DepreciationAmortizationAndAccretionNet', 'DepreciationDepletionAndAmortizationPropertyPlantAndEquipment'),
    'financialResult': ('NonoperatingIncomeExpense',),
    'taxes': ('IncomeTaxExpenseBenefit',),
    'discontinued': ('IncomeLossFromDiscontinuedOperationsNetOfTax',),
    'operatingCash': ('NetCashProvidedByUsedInOperatingActivities',),
    # Nvidia and Amazon tag their purchases of equipment and intangibles together as productive assets.
    'capex': ('PaymentsToAcquirePropertyPlantAndEquipment', 'PaymentsToAcquireProductiveAssets'),
    'dividends': ('PaymentsOfDividends', 'PaymentsOfDividendsCommonStock'),
    'buyback': ('PaymentsForRepurchaseOfCommonStock', 'PaymentsForRepurchaseOfEquity'),
    'sbc': ('ShareBasedCompensation', 'AllocatedShareBasedCompensationExpense'),
    'rnd': ('ResearchAndDevelopmentExpense', 'ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost'),
    'interestExpense': ('InterestExpense', 'InterestExpenseNonoperating', 'InterestExpenseDebt'),
    # Parts of D&A for companies whose cash flow line is their own tag (Microsoft's "depreciation, amortization and
    # other" isn't in the standard taxonomy): depreciation and the amortization of intangibles, each from its note.
    'depreciation': ('Depreciation', 'DepreciationNonproduction'),
    'amortization': ('AmortizationOfIntangibleAssets',),
}
PARTS = ('depreciation', 'amortization')
# Earnings per share as filed, basic and diluted, in dollars per share. Only their ratio is used: it says how much the
# options, convertibles and other dilutive securities lower the earnings of each share, whatever the split basis.
EPS_TAGS = {'epsBasic': ('EarningsPerShareBasic', 'EarningsPerShareBasicAndDiluted'),
            'epsDiluted': ('EarningsPerShareDiluted', 'EarningsPerShareBasicAndDiluted')}
STOCK_TAGS = {
    'equity': ('StockholdersEquity',),
    'assets': ('Assets',),
    'currentAssets': ('AssetsCurrent',),
    'currentLiabilities': ('LiabilitiesCurrent',),
    'cash': ('CashAndCashEquivalentsAtCarryingValue',),
    'investments': ('ShortTermInvestments', 'MarketableSecuritiesCurrent', 'AvailableForSaleSecuritiesDebtSecuritiesCurrent'),
    'debtCurrent': ('LongTermDebtCurrent',),
    'borrowings': ('ShortTermBorrowings', 'CommercialPaper'),
    'debtNoncurrent': ('LongTermDebtNoncurrent',),
    'debtTotal': ('LongTermDebt',),
    'operatingLeases': ('OperatingLeaseLiability',),
    'financeLeases': ('FinanceLeaseLiability',),
    'inventories': ('InventoryNet',),
    'ppe': ('PropertyPlantAndEquipmentNet',),
    'goodwill': ('Goodwill',),
    'retained': ('RetainedEarningsAccumulatedDeficit',),
}


def _days(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _shares(dei, gaap):
    """Shares outstanding by date: the cover-page count (summed over classes on one date), else the balance sheet's."""
    out = {}
    for source, tag in ((dei, 'EntityCommonStockSharesOutstanding'), (gaap, 'CommonStockSharesOutstanding')):
        by_day = {}
        for e in (((source.get(tag) or {}).get('units') or {}).get('shares')) or []:
            if isinstance(e, dict) and isinstance(e.get('val'), (int, float)) and e.get('end') and not e.get('start'):
                # one entry per class and filing: keep the latest filing's classes for each day
                day = by_day.setdefault(e['end'], {})
                day.setdefault(e.get('filed') or '', []).append(float(e['val']))
        for end, filings in by_day.items():
            out.setdefault(end, sum(filings[max(filings)]))
        if out:
            return out
    return out


def _series(facts, tags, instant, unit='USD'):
    """{(start, end): value} for flows or {end: value} for balances, the latest filing winning.

    Companies switch tags over the years, so every tag is read and, for each period, the first tag in the list that
    reports it wins."""
    merged = {}
    for tag in tags:
        entries = (((facts.get(tag) or {}).get('units') or {}).get(unit)) or []
        out, filed = {}, {}
        for e in entries:
            if not isinstance(e, dict) or e.get('form') not in ('10-K', '10-Q', '20-F', '10-K/A', '10-Q/A') or not isinstance(e.get('val'), (int, float)):
                continue
            end, start = e.get('end'), e.get('start')
            try:
                key = end if instant else (start, end)
                if not instant and (not start or not 80 <= _days(start, end) <= 380):
                    continue
                date.fromisoformat(end)
            except (TypeError, ValueError):
                continue
            if instant and start:
                continue
            if (e.get('filed') or '') >= filed.get(key, ''):
                filed[key], out[key] = e.get('filed') or '', float(e['val'])
        for key, value in out.items():
            merged.setdefault(key, value)
    return merged


def _fiscal_name(end):
    """The fiscal year's name: the year it ends in, or the year before for a 52/53-week year that runs into the first
    days of January."""
    day = date.fromisoformat(end)
    return day.year - 1 if day.month == 1 and day.day <= 7 else day.year


def dilution(basic, diluted):
    """Diluted over basic earnings per share, 1 when either is missing or the two don't make sense together."""
    if basic and diluted and basic > 0 and diluted > 0 and 0.5 <= diluted / basic <= 1:
        return diluted / basic
    return 1.0


def _quarters(flow, years):
    """Quarter values ending at each quarter end, from direct quarters or year-to-date totals less the quarters before.

    A year-to-date total counts only when every earlier quarter of that year is known, so a full year whose quarters
    were never filed is not booked as its last quarter."""
    out = {}
    for fs, fe in years:
        ends = sorted({e for (s, e) in flow if fs < e <= fe and (s == fs or 80 <= _days(s, e) <= 100)})
        total, seen = 0.0, set()
        for end in ends:
            place = max(1, min(4, round(_days(fs, end) / 91.3)))
            direct = next((v for (s, e), v in flow.items() if e == end and 80 <= _days(s, e) <= 100), None)
            ytd = flow.get((fs, end))
            if direct is not None:
                value = direct
            elif ytd is not None and seen == set(range(1, place)):
                value = ytd - total
            else:
                continue
            out[end] = value
            total += value
            seen.add(place)
    return out


_facts_cache = {}


def _facts(cik):
    """The company's facts by taxonomy, kept a day: one download serves both the annual and the quarterly table."""
    with _lock:
        hit = _facts_cache.get(cik)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    # A large company's file runs to megabytes, so it gets more time than the SEC's other lookups.
    response = requests.get(company_financials._FACTS_URL.format(cik=cik), headers=company_financials._HEADERS,
                            timeout=(6, 30), allow_redirects=False)
    if response.status_code != 200:
        raise requests.RequestException(f'SEC returned HTTP {response.status_code}')
    facts = response.json().get('facts') or {}
    with _lock:
        if len(_facts_cache) > 64:
            _facts_cache.clear()
        _facts_cache[cik] = (time.monotonic() + DAY, facts)
    return facts


def _debt(long_current, borrowings, noncurrent, long_total):
    """Borrowings without leases: long-term debt due within a year plus short-term borrowings, and the long-term part
    (the noncurrent line, else total long-term debt). DebtCurrent is left out because it holds lease obligations."""
    parts = [x for x in (long_current, borrowings) if x is not None]
    current = sum(parts) if parts else None
    if noncurrent is not None:
        return (current or 0) + noncurrent
    if long_total is not None:
        return long_total + (borrowings or 0)  # total long-term debt already holds the part due within a year
    return current


def rows(symbol, period):
    """Rows oldest first: {'end', fields...}, in US dollars; [] when the SEC has no filings for the ticker."""
    cik = company_financials._KNOWN_CIKS.get(symbol) or company_financials._ticker_index().get(symbol.replace('.', '-'))
    if not cik:
        return []
    taxonomies = _facts(cik)
    facts = taxonomies.get('us-gaap') or {}
    counts = _shares(taxonomies.get('dei') or {}, facts)
    # Companies with more than one class of stock (Meta, Alphabet) file their counts by class, which companyfacts
    # leaves out, so the period's weighted basic shares stand in: with the diluted-to-basic ratio they give diluted EPS.
    weighted = {}
    for (s, e), v in sorted(_series(facts, ('WeightedAverageNumberOfSharesOutstandingBasic',), False, 'shares').items(),
                            key=lambda item: -_days(*item[0])):
        weighted[e] = v  # the shortest period ending that day, the quarter's own rather than the year to date
    flows = {k: _series(facts, tags, False) for k, tags in FLOW_TAGS.items()}
    flows.update({k: _series(facts, tags, False, 'USD/shares') for k, tags in EPS_TAGS.items()})
    stocks = {k: _series(facts, tags, True) for k, tags in STOCK_TAGS.items()}
    years = sorted({(s, e) for (s, e) in flows['revenue'] or flows['netIncome'] if 300 <= _days(s, e) <= 380})
    if period == 'annual':
        values = {k: {e: v for (s, e), v in f.items() if (s, e) in years} for k, f in flows.items()}
        yearly = {}
        ends = sorted({e for _, e in years})[-10:]
    else:
        # The fiscal year under way has no annual total yet; its quarters still count, from its own start, the day
        # after the last full year ends.
        under_way = []
        if years:
            last = date.fromisoformat(years[-1][1])
            under_way = [((last + timedelta(days=1)).isoformat(), (last + timedelta(days=371)).isoformat())]
        values = {k: _quarters(f, years + under_way) for k, f in flows.items() if k not in EPS_TAGS}
        # Each quarter's place in its fiscal year, named for the year the fiscal year ends in, as the SEC filings do.
        named = [(fs, fe, _fiscal_name(fe)) for fs, fe in years]
        if under_way and named:
            named.append((*under_way[0], named[-1][2] + 1))
        # Earnings per share don't add up across quarters, so only a quarter's own figure counts; a fourth quarter,
        # filed only inside the annual report, takes its full year's ratio of diluted to basic.
        for k in EPS_TAGS:
            values[k] = {e: v for (s, e), v in flows[k].items() if 80 <= _days(s, e) <= 100}
        yearly = {e: dilution(flows['epsBasic'].get((s, e)), flows['epsDiluted'].get((s, e))) for s, e in years}
        # Seven years of quarters: the multiples' history and five-year growth need them; the table shows the last twelve.
        ends = sorted(set().union(*(set(v) for k, v in values.items() if k not in EPS_TAGS)))[-QUARTERS:]
    out = []
    for end in ends:
        row = {'end': date.fromisoformat(end), **{k: values[k].get(end) for k in FLOW_TAGS}}
        if period != 'annual':
            fiscal = next(((name, max(1, min(4, round(_days(fs, end) / 91.3)))) for fs, fe, name in named if fs < end <= fe), None)
            if fiscal:
                row['fiscalYear'], row['fiscalQuarter'] = fiscal
        if period != 'annual' and end not in values['epsDiluted'] and end in yearly:
            row['dilution'] = yearly[end]
        else:
            row['dilution'] = dilution(values['epsBasic'].get(end), values['epsDiluted'].get(end))
        for k in STOCK_TAGS:
            row[k] = stocks[k].get(end)
        parts = [row.pop(k) for k in PARTS]
        if row['da'] is None and parts[0] is not None:
            row['da'] = parts[0] + (parts[1] or 0)
        if row['ebit'] is not None and row['da'] is not None:
            row['ebitda'] = row['ebit'] + row['da']
        else:
            row['ebitda'] = None
        if row['taxes'] is not None:
            row['taxes'] = -row['taxes']  # an expense, shown as it reduces profit
        if row['investments'] is not None and row['cash'] is not None:
            row['cash'] += row['investments']
        row['debt'] = _debt(row.pop('debtCurrent'), row.pop('borrowings'),
                            row.pop('debtNoncurrent'), row.pop('debtTotal'))
        leases = [row.pop('operatingLeases'), row.pop('financeLeases')]
        row['debtWithLeases'] = (row['debt'] or 0) + sum(x for x in leases if x is not None) if row['debt'] is not None or any(x is not None for x in leases) else None
        row.pop('investments')
        row['capex'] = abs(row['capex']) if row['capex'] is not None else None
        for k in ('dividends', 'buyback', 'interestExpense'):
            row[k] = abs(row[k]) if row[k] is not None else None
        row['freeCash'] = row['operatingCash'] - row['capex'] if row['operatingCash'] is not None and row['capex'] is not None else None
        # The count closest after the period end (a filing's cover states it a few weeks later), else the last before it.
        after = [d for d in counts if d >= end and _days(end, d) <= 120]
        before = [d for d in counts if d < end]
        row['shares'] = counts[min(after)] if after else weighted.get(end) or (counts[max(before)] if before else None)
        row['eps'] = row['netIncome'] / row['shares'] if row['netIncome'] is not None and row['shares'] else None
        out.append(row)
    return out


def cached_rows(symbol, period):
    key = (symbol, period)
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    try:
        found = rows(symbol, period)
    except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError):
        logger.info('sec_statements issuer=%s outcome=unavailable', symbol)
        found = []
    with _lock:
        if len(_cache) > 1000:
            _cache.clear()
        _cache[key] = (time.monotonic() + (DAY if found else 600), found)
    return found


SUBMISSIONS_URL = 'https://data.sec.gov/submissions/CIK{cik:010d}.json'
_filings_cache = {}


def _recent_filings(cik):
    """The company's latest filings (form, items, filing date), kept an hour so a new earnings release shows soon."""
    with _lock:
        hit = _filings_cache.get(cik)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    response = requests.get(SUBMISSIONS_URL.format(cik=cik), headers=company_financials._HEADERS, timeout=(6, 15),
                            allow_redirects=False)
    if response.status_code != 200:
        raise requests.RequestException(f'SEC returned HTTP {response.status_code}')
    recent = (response.json().get('filings') or {}).get('recent') or {}
    rows = list(zip(recent.get('form') or [], recent.get('items') or [], recent.get('filingDate') or []))
    with _lock:
        if len(_filings_cache) > 256:
            _filings_cache.clear()
        _filings_cache[cik] = (time.monotonic() + 3600, rows)
    return rows


def latest_reported(symbol):
    """(fiscal year, quarter) of the newest quarter the company has reported, or None.

    The last 10-Q or 10-K says which fiscal quarter it covers. Results come out first in an 8-K under item 2.02, weeks
    before the 10-Q, so an 8-K like that filed more than a month after the last 10-Q or 10-K means the next quarter is out."""
    cik = company_financials._KNOWN_CIKS.get(symbol) or company_financials._ticker_index().get(symbol.replace('.', '-'))
    if not cik:
        return None
    covers = [e for e in ((_facts(cik).get('dei') or {}).get('EntityCommonStockSharesOutstanding') or {}).get('units', {}).get('shares', [])
              if e.get('form') in ('10-Q', '10-K') and e.get('fy') and e.get('fp') in ('Q1', 'Q2', 'Q3', 'FY') and e.get('filed')]
    if not covers:
        return None
    last = max(covers, key=lambda e: e['filed'])
    year, quarter = int(last['fy']), 4 if last['fp'] == 'FY' else int(last['fp'][1])
    try:
        filings = _recent_filings(cik)
    except (requests.RequestException, ValueError):
        filings = []
    after = (date.fromisoformat(last['filed']) + timedelta(days=30)).isoformat()
    if any(form == '8-K' and '2.02' in (items or '') and (filed or '') > after for form, items, filed in filings):
        year, quarter = (year + 1, 1) if quarter == 4 else (year, quarter + 1)
    return year, quarter
