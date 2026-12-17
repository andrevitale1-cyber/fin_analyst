"""Annual and quarterly statement lines of a US company from the SEC's companyfacts, for the asset page's results table.

10-Qs report cash flows year to date, so a quarter is its year-to-date total less the one before it, and the
fourth quarter is the full year less the first nine months."""
from datetime import date
import logging
import threading
import time

import requests

import company_financials

logger = logging.getLogger('uvicorn.error')
_lock = threading.Lock()
_cache = {}
DAY = 86400

FLOW_TAGS = {
    'grossProfit': ('GrossProfit',),
    'revenue': ('RevenueFromContractWithCustomerExcludingAssessedTax', 'Revenues', 'SalesRevenueNet', 'RevenueFromContractWithCustomerIncludingAssessedTax'),
    'netIncome': ('NetIncomeLoss', 'ProfitLoss'),
    'ebit': ('OperatingIncomeLoss',),
    'da': ('DepreciationDepletionAndAmortization', 'DepreciationAndAmortization', 'DepreciationDepletionAndAmortizationPropertyPlantAndEquipment'),
    'financialResult': ('NonoperatingIncomeExpense',),
    'taxes': ('IncomeTaxExpenseBenefit',),
    'discontinued': ('IncomeLossFromDiscontinuedOperationsNetOfTax',),
    'operatingCash': ('NetCashProvidedByUsedInOperatingActivities',),
    'capex': ('PaymentsToAcquirePropertyPlantAndEquipment',),
    'dividends': ('PaymentsOfDividends', 'PaymentsOfDividendsCommonStock'),
}
STOCK_TAGS = {
    'equity': ('StockholdersEquity',),
    'assets': ('Assets',),
    'currentAssets': ('AssetsCurrent',),
    'currentLiabilities': ('LiabilitiesCurrent',),
    'cash': ('CashAndCashEquivalentsAtCarryingValue',),
    'investments': ('ShortTermInvestments', 'MarketableSecuritiesCurrent', 'AvailableForSaleSecuritiesDebtSecuritiesCurrent'),
    'debtCurrent': ('LongTermDebtCurrent',),
    'debtNoncurrent': ('LongTermDebtNoncurrent',),
    'operatingLeases': ('OperatingLeaseLiability',),
    'financeLeases': ('FinanceLeaseLiability',),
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


def _series(facts, tags, instant):
    """{(start, end): value} for flows or {end: value} for balances, the latest filing winning, from the first tag with data."""
    for tag in tags:
        entries = (((facts.get(tag) or {}).get('units') or {}).get('USD')) or []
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
        if out:
            return out
    return {}


def _quarters(flow, years):
    """Quarter values ending at each quarter end, from direct quarters or year-to-date totals less the quarters before."""
    out = {}
    for fs, fe in years:
        ends = sorted({e for (s, e) in flow if fs < e <= fe and (s == fs or 80 <= _days(s, e) <= 100)})
        total, known = 0.0, True
        for end in ends:
            direct = next((v for (s, e), v in flow.items() if e == end and 80 <= _days(s, e) <= 100), None)
            ytd = flow.get((fs, end))
            if direct is not None:
                value = direct
            elif ytd is not None and known:
                value = ytd - total
            else:
                known = False  # a missing quarter would put the rest of the year off
                continue
            out[end] = value
            total += value
    return out


_facts_cache = {}


def _facts(cik):
    """The company's facts by taxonomy, kept a day: one download serves both the annual and the quarterly table."""
    with _lock:
        hit = _facts_cache.get(cik)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    facts = company_financials._get_json(company_financials._FACTS_URL.format(cik=cik)).get('facts') or {}
    with _lock:
        if len(_facts_cache) > 64:
            _facts_cache.clear()
        _facts_cache[cik] = (time.monotonic() + DAY, facts)
    return facts


def rows(symbol, period):
    """Rows oldest first: {'end', fields...}, in US dollars; [] when the SEC has no filings for the ticker."""
    cik = company_financials._KNOWN_CIKS.get(symbol) or company_financials._ticker_index().get(symbol.replace('.', '-'))
    if not cik:
        return []
    taxonomies = _facts(cik)
    facts = taxonomies.get('us-gaap') or {}
    counts = _shares(taxonomies.get('dei') or {}, facts)
    flows = {k: _series(facts, tags, False) for k, tags in FLOW_TAGS.items()}
    stocks = {k: _series(facts, tags, True) for k, tags in STOCK_TAGS.items()}
    years = sorted({(s, e) for (s, e) in flows['revenue'] or flows['netIncome'] if 300 <= _days(s, e) <= 380})
    if period == 'annual':
        values = {k: {e: v for (s, e), v in f.items() if (s, e) in years} for k, f in flows.items()}
        ends = sorted({e for _, e in years})[-8:]
    else:
        values = {k: _quarters(f, years) for k, f in flows.items()}
        ends = sorted(set().union(*(set(v) for v in values.values())))[-12:]
    out = []
    for end in ends:
        row = {'end': date.fromisoformat(end), **{k: values[k].get(end) for k in FLOW_TAGS}}
        for k in STOCK_TAGS:
            row[k] = stocks[k].get(end)
        if row['ebit'] is not None and row['da'] is not None:
            row['ebitda'] = row['ebit'] + row['da']
        else:
            row['ebitda'] = None
        if row['taxes'] is not None:
            row['taxes'] = -row['taxes']  # an expense, shown as it reduces profit
        if row['investments'] is not None and row['cash'] is not None:
            row['cash'] += row['investments']
        debt = [row.pop('debtCurrent'), row.pop('debtNoncurrent')]
        row['debt'] = sum(d for d in debt if d is not None) if any(d is not None for d in debt) else None
        leases = [row.pop('operatingLeases'), row.pop('financeLeases')]
        row['debtWithLeases'] = (row['debt'] or 0) + sum(x for x in leases if x is not None) if row['debt'] is not None or any(x is not None for x in leases) else None
        row.pop('investments')
        row['capex'] = abs(row['capex']) if row['capex'] is not None else None
        row['dividends'] = abs(row['dividends']) if row['dividends'] is not None else None
        row['freeCash'] = row['operatingCash'] - row['capex'] if row['operatingCash'] is not None and row['capex'] is not None else None
        # The count closest after the period end (a filing's cover states it a few weeks later), else the last before it.
        after = [d for d in counts if d >= end and _days(end, d) <= 120]
        before = [d for d in counts if d < end]
        row['shares'] = counts[min(after)] if after else (counts[max(before)] if before else None)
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
