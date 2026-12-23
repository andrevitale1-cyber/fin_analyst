"""Annual and quarterly statement lines of a US company from the SEC's companyfacts, for the asset page's results table.

10-Qs report cash flows year to date, so a quarter is its year-to-date total less the one before it, and the
fourth quarter is the full year less the first nine months."""
from datetime import date, timedelta
from functools import lru_cache
import json
import logging
import math
from pathlib import Path
import re
import threading
import time

import requests

import company_financials

logger = logging.getLogger('uvicorn.error')
_lock = threading.Lock()
_cache = {}
DAY = 86400
QUARTERS = 28
YEARS = 10

# The 40-F is a Canadian company's annual report (Shopify's until 2021).
FORMS = ('10-K', '10-Q', '20-F', '40-F', '10-K/A', '10-Q/A')
OTHER_DA = 'OtherDepreciationAndAmortization'
# D&A under names that some companies give to only a part of it (the cost of sales' share, the oil fields').
PARTIAL_DA = ('UtilitiesOperatingExpenseDepreciationAndAmortization', 'CostOfGoodsAndServicesSoldDepreciationAndAmortization',
              'CostDepreciationAmortizationAndDepletion', 'ResultsOfOperationsDepreciationDepletionAmortizationAndAccretion')
FLOW_TAGS = {
    'grossProfit': ('GrossProfit',),
    'revenue': ('RevenueFromContractWithCustomerExcludingAssessedTax', 'Revenues', 'SalesRevenueNet', 'RevenueFromContractWithCustomerIncludingAssessedTax',
                'RegulatedAndUnregulatedOperatingRevenue', 'RevenuesNetOfInterestExpense'),
    'netIncome': ('NetIncomeLoss', 'ProfitLoss'),
    'ebit': ('OperatingIncomeLoss',),
    # Microsoft and others report D&A only as "depreciation, amortization and other" in the cash flow statement.
    'da': ('DepreciationDepletionAndAmortization', 'DepreciationAndAmortization', 'DepreciationAmortizationAndOther',
           'DepreciationAmortizationAndAccretionNet', 'DepreciationDepletionAndAmortizationPropertyPlantAndEquipment',
           OTHER_DA, *PARTIAL_DA),
    # "Other income", with the interest in it for most companies and beside it for others (Walmart, Comcast): see _derived.
    'financialResult': ('NonoperatingIncomeExpense',),
    'pretax': ('IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments',
               'IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest'),
    'netInterest': ('InterestIncomeExpenseNonoperatingNet', 'InterestIncomeExpenseNet'),
    'taxes': ('IncomeTaxExpenseBenefit',),
    'discontinued': ('IncomeLossFromDiscontinuedOperationsNetOfTax',),
    'operatingCash': ('NetCashProvidedByUsedInOperatingActivities', 'NetCashProvidedByUsedInOperatingActivitiesContinuingOperations'),
    # Nvidia and Amazon tag their purchases of equipment and intangibles together as productive assets.
    'capex': ('PaymentsToAcquirePropertyPlantAndEquipment', 'PaymentsToAcquireProductiveAssets'),
    # Lines that make up the capex of companies without either of those: improvements, wells, and "other" equipment.
    'improvements': ('PaymentsForCapitalImprovements',),
    'wells': ('PaymentsToAcquireOilAndGasPropertyAndEquipment', 'PaymentsToExploreAndDevelopOilAndGasProperties'),
    'otherCapex': ('PaymentsToAcquireOtherPropertyPlantAndEquipment', 'PaymentsToAcquireOtherProductiveAssets'),
    # The declared dividends and the shares taken into treasury, from the statement of equity, stand in for a cash line
    # the company names its own way.
    'dividends': ('PaymentsOfDividends', 'PaymentsOfDividendsCommonStock', 'PaymentsOfOrdinaryDividends', 'DividendsCommonStockCash',
                  'DividendsCommonStock', 'PartnersCapitalAccountDistributions'),
    'buyback': ('PaymentsForRepurchaseOfCommonStock', 'PaymentsForRepurchaseOfEquity', 'TreasuryStockValueAcquiredCostMethod',
                'StockRepurchasedAndRetiredDuringPeriodValue', 'StockRepurchasedDuringPeriodValue'),
    'sbc': ('ShareBasedCompensation', 'AllocatedShareBasedCompensationExpense'),
    'rnd': ('ResearchAndDevelopmentExpense', 'ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost',
            'ResearchAndDevelopmentExpenseSoftwareExcludingAcquiredInProcessCost'),
    'interestExpense': ('InterestExpense', 'InterestExpenseNonoperating', 'InterestExpenseDebt', 'InterestAndDebtExpense',
                        'InterestExpenseOperating', 'InterestExpenseBorrowings'),
    # Parts of D&A for companies whose cash flow line is their own tag (Microsoft's "depreciation, amortization and
    # other" isn't in the standard taxonomy): depreciation and the amortization of intangibles, each from its note.
    'depreciation': ('Depreciation', 'DepreciationNonproduction'),
    'amortization': ('AmortizationOfIntangibleAssets', 'AdjustmentForAmortization'),
    # The cost of sales, for companies that state it but not the gross profit. Costs "excluding depreciation" stay out.
    'costOfSales': ('CostOfRevenue', 'CostOfGoodsAndServicesSold'),
    'salesTaxes': ('ExciseAndSalesTaxes', 'ExciseTaxesCollected'),
    # What is left for the common shares after preferred dividends and other classes' part: earnings per share use it.
    'netCommon': ('NetIncomeLossAvailableToCommonStockholdersBasic',),
}
PARTS = ('depreciation', 'amortization')
# Lines several tags state with different reach (contracts only, one segment, intangibles only): the widest one counts.
WIDEST = ('revenue', 'da')
# Earnings per share as filed, basic and diluted, in dollars per share. Only their ratio is used: it says how much the
# options, convertibles and other dilutive securities lower the earnings of each share, whatever the split basis.
EPS_TAGS = {'epsBasic': ('EarningsPerShareBasic', 'EarningsPerShareBasicAndDiluted'),
            'epsDiluted': ('EarningsPerShareDiluted', 'EarningsPerShareBasicAndDiluted')}
STOCK_TAGS = {
    'equity': ('StockholdersEquity', 'PartnersCapital'),
    'equityWithMinority': ('StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest',),
    'minority': ('MinorityInterest',),
    'assets': ('Assets',),
    'currentAssets': ('AssetsCurrent',),
    'currentLiabilities': ('LiabilitiesCurrent',),
    'cash': ('CashAndCashEquivalentsAtCarryingValue', 'Cash'),
    'cashWithRestricted': ('CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents',
                           'CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsIncludingDisposalGroupAndDiscontinuedOperations'),
    'investments': ('ShortTermInvestments', 'MarketableSecuritiesCurrent', 'AvailableForSaleSecuritiesDebtSecuritiesCurrent',
                    'DebtSecuritiesCurrent', 'DebtSecuritiesAvailableForSaleExcludingAccruedInterestCurrent'),
    'debtCurrent': ('LongTermDebtCurrent',),
    'borrowings': ('ShortTermBorrowings', 'CommercialPaper', 'OtherShortTermBorrowings'),
    'debtNoncurrent': ('LongTermDebtNoncurrent',),
    'debtTotal': ('LongTermDebt',),
    'inventories': ('InventoryNet',),
    'ppe': ('PropertyPlantAndEquipmentNet', 'PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization',
            'PublicUtilitiesPropertyPlantAndEquipmentNet', 'RealEstateInvestmentPropertyNet'),
    'goodwill': ('Goodwill',),
    'retained': ('RetainedEarningsAccumulatedDeficit', 'RetainedEarningsUnappropriated'),
}
# Debt as companies state it on the balance sheet: the part due after a year, the part due within it, or one total.
# Lines in the same group are names for the same thing; lines in different groups add up.
LONG_DEBT = (('ConvertibleDebtNoncurrent', 'ConvertibleLongTermNotesPayable', 'ConvertibleNotesPayableNoncurrent'),
             ('LongTermNotesAndLoans', 'LongTermNotesPayable', 'SeniorLongTermNotes', 'UnsecuredLongTermDebt'),
             ('LongTermLineOfCredit',), ('SecuredLongTermDebt', 'LongTermLoansPayable', 'LongTermLoansFromBank'), ('OtherLongTermDebtNoncurrent',))
SHORT_DEBT = (('ConvertibleDebtCurrent', 'ConvertibleNotesPayableCurrent'), ('NotesPayableCurrent', 'SeniorNotesCurrent', 'NotesAndLoansPayableCurrent'),
              ('SecuredDebtCurrent', 'LoansPayableCurrent'), ('UnsecuredDebtCurrent',), ('LinesOfCreditCurrent',), ('OtherLongTermDebtCurrent',))
# The lines that hold the debt due after a year, alone or in a total: a zero in one of these says there is none.
LONG_LINES = (*STOCK_TAGS['debtNoncurrent'], *STOCK_TAGS['debtTotal'], 'LongTermDebtAndCapitalLeaseObligations',
              'LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities', 'DebtLongtermAndShorttermCombinedAmount',
              'DebtAndCapitalLeaseObligations', *(tag for group in LONG_DEBT for tag in group))
# Any line that says money is owed, whatever its reach. What a company lends, its issuance costs and unused credit don't.
OWED = re.compile(r'Debt|Borrowing|Notes(AndLoans)?Payable|LoansPayable|LineOfCredit|CommercialPaper|SeniorNotes|FederalHomeLoan|JuniorSubordinated|NotesAndLoans$|LoansFromBank')
NOT_OWED = re.compile(r'Netting|Collateral|Pledged|Unused|BankStock|AssetsCarrying|Securit|Capitalization|FairValue|FaceAmount|Receivable|Unamortized|Cost|Capacity|OtherThan|Conver(sion|ted)|Fee|Extinguish|DebtorIn|Accretion|Discount|Premium|Derivative|Gain|Loss')
# Signs of debt that state no balance of it: its fair value, its face amount, and money borrowed in the period.
SIGNS = re.compile(r'(Debt|Borrowing|Notes|LineOfCredit).*(FairValue|FaceAmount)|Proceeds.*(Debt|Borrowing|Notes|LoansPayable|LinesOfCredit|LineOfCredit|CommercialPaper|FederalHomeLoan)')
INTEREST = (*FLOW_TAGS['interestExpense'], 'InterestPaidNet', 'InterestPaid')
# Berkshire states its average count in class A equivalents, each worth 1,500 class B shares.
UNITS = {'BRK-B': 1500, 'BRK.B': 1500}
# Companies without an operating income line whose "other income" holds all their interest (Lilly's and Biogen's notes on it say so).
INTEREST_IN_OTHER = (59478, 875045)
# Figures the companies published that aren't in companyfacts, because they tag the line with a name of their own:
# {cik: {tag: [{start, end, val, form, quote, url}]}}. The SEC's own figure for a period always comes first. "only" lists
# the lines read from one tag alone, {line: tag}, for a company whose other tags for it hold a part of the line (Cisco).
EXTRA = Path(__file__).with_name('data') / 'sec_extra.json'


@lru_cache(maxsize=100_000)  # the same few dates are compared again and again
def _days(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _shares(dei, gaap, stated=None):
    """Shares outstanding by date: the cover-page count (summed over classes on one date), else the balance sheet's.

    stated, when given, gets the day a balance sheet's count was last filed: later reports state past dates over again
    on the basis after a split (Alphabet's 2021 count in its 2022 reports), so that day tells its basis, not its own."""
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
            if stated is not None and source is gaap:
                stated[end] = max(filings) or end
        if out:
            return out
    return out


def _series(facts, tags, instant, unit='USD', original=False, dates=None):
    """{(start, end): value} for flows or {end: value} for balances, the latest filing winning, or the first (original);
    dates, when given, gets the day each value was filed.

    Companies switch tags over the years, so every tag is read and, for each period, the first tag in the list that
    reports it wins."""
    merged = {}
    for tag in tags:
        entries = (((facts.get(tag) or {}).get('units') or {}).get(unit)) or []
        out, filed = {}, {}
        for e in entries:
            if not isinstance(e, dict) or e.get('form') not in FORMS or not isinstance(e.get('val'), (int, float)):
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
            if key not in filed or ((e.get('filed') or '') < filed[key] if original else (e.get('filed') or '') >= filed[key]):
                filed[key], out[key] = e.get('filed') or '', float(e['val'])
        for key, value in out.items():
            if key not in merged:
                merged[key] = value
                if dates is not None:
                    dates[key] = filed[key]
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


def _quarters(flow, years, original=None, skipped=False):
    """Quarter values ending at each quarter end, from direct quarters or year-to-date totals less the quarters before.

    A year-to-date total counts only when every earlier quarter of that year is known, so a full year whose quarters
    were never filed is not booked as its last quarter. The last quarter is the year less its first nine months as they
    stood when the annual report came out (original): a later sale of a business restates the months, not that year.

    skipped: also the quarters that need no more than the filed totals around them: the year to date less the one at the
    quarter before, when an earlier quarter isn't known (the last quarter before a company went public), and the year to
    date less the quarter that closes it, when the SEC's file lacks the report before (United Rentals' June of 2026)."""
    out, original = {}, original or flow
    for fs, fe in years:
        mine = {e: v for (s, e), v in flow.items() if s == fs and e <= fe}  # year to date by end
        direct = {}
        for (s, e), v in flow.items():
            if fs < e <= fe and 80 <= _days(s, e) <= 100:
                direct.setdefault(e, (s, v))
        for e in sorted(direct, reverse=True) if skipped else ():
            before = (date.fromisoformat(direct[e][0]) - timedelta(days=1)).isoformat()
            if e in mine and before > fs and _days(fs, before) >= 80 and not any(abs(_days(before, d)) <= 10 for d in (*mine, *direct)):
                mine[before] = mine[e] - direct[e][1]
        place = lambda end: max(1, min(4, round(_days(fs, end) / 91.3)))
        total, seen = 0.0, set()
        for end in sorted({e for e in mine if fs < e} | set(direct)):
            at, ytd = place(end), mine.get(end)
            if end in direct:
                value = direct[end][1]
            elif ytd is not None:
                before = total if seen == set(range(1, at)) else None
                if before is None and skipped and at not in seen:
                    before = next((v for d, v in mine.items() if place(d) == at - 1 and 75 <= _days(d, end) <= 125), None)
                if before is None:
                    continue
                nine = next((v for (s, e), v in original.items() if s == fs and 260 <= _days(s, e) <= 290), None) if end == fe else None
                value = ytd - before if nine is None else original.get((fs, end), ytd) - nine
            else:
                continue
            out[end] = value
            total += value
            seen.add(at)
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


@lru_cache(maxsize=1)
def _extra():
    try:
        return json.loads(EXTRA.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        logger.exception('sec_extra outcome=unreadable')
        return {}


def _with_extra(cik, facts):
    """The us-gaap facts with the figures of sec_extra.json in the periods the SEC's file lacks; facts isn't changed."""
    more = dict(_extra().get(str(cik)) or {})
    more.pop('name', None)
    alone = more.pop('only', None) or {}
    dropped = {t for line, tag in alone.items() for t in (*FLOW_TAGS[line], *(t for k in PARTS if line == 'da' for t in FLOW_TAGS[k])) if t != tag}
    out = {tag: fact for tag, fact in facts.items() if tag not in dropped}
    for tag, entries in more.items():
        units = (facts.get(tag) or {}).get('units') or {}
        filed = units.get('USD') or []
        known = {(e.get('start'), e.get('end')) for e in filed if isinstance(e, dict) and e.get('form') in FORMS}
        out[tag] = {'units': {**units, 'USD': [*filed, *(e for e in entries if (e['start'], e['end']) not in known)]}}
    return out


def _twelve(flow, original, end, beside=0):
    """The twelve months ending at end, with the signs as filed: that full year, or the last full year plus this year to
    date less the same months a year before. None when the filings don't give it. No single quarter is needed, so a line
    stated only year to date, or not at all in some quarter, still adds up.

    The full year and the months taken off it are both as first filed (original). When the company has since restated
    those months, for a business it sold, and that moves the sum by more than 5%, neither basis is right: not a number.
    beside: what the line is added to, for a sum the 5% are of (D&A on top of the operating income)."""
    start = min((s for s, e in flow if e == end), default=None)
    if start is None:
        return None
    span = _days(start, end)
    if span >= 340:
        return flow[start, end]
    year = next(((s, e) for s, e in original if e <= start and _days(e, start) <= 8 and _days(s, e) >= 340), None)
    before = year and next(((s, e) for s, e in original if e < start and abs(_days(s, year[0])) <= 8 and abs(_days(s, e) - span) <= 8), None)
    if not before:
        return None
    total = original[year] + flow[start, end] - original[before]
    return total if abs(flow.get(before, original[before]) - original[before]) <= 0.05 * (max(abs(total), abs(original[year])) + beside) else math.nan


OUTFLOWS = ('capex', 'improvements', 'wells', 'otherCapex', 'dividends', 'buyback', 'interestExpense')
ONLY_GROW = (*OUTFLOWS, 'da', 'rnd')  # through a year; share-based pay takes back what employees who leave forfeit


def _both_parts(depreciation, amortization):
    """Depreciation plus amortization by period. Depreciation alone stands for both only when the last full year's
    amortization was small beside it, or the company states none."""
    year = lambda flow: max(((e, v) for (s, e), v in flow.items() if _days(s, e) >= 340), default=(None, 0))[1]
    alone = year(amortization) <= 0.1 * year(depreciation)
    return {k: v + amortization.get(k, 0) for k, v in depreciation.items() if k in amortization or alone}


def _with_amortization(other, depreciation, amortization):
    """The "other" depreciation and amortization plus that of intangibles, for a company that states the two apart in its
    cash flow (AMD): its last full year says so, by being nearer to the depreciation alone than to both together."""
    year = max((k for k in other.keys() & depreciation.keys() & amortization.keys() if _days(*k) >= 340), key=lambda k: k[1], default=None)
    if year is None or other[year] - depreciation[year] >= 0.5 * amortization[year]:
        return {}
    return {k: v + amortization[k] for k, v in other.items() if k in amortization}


def _amortization(facts, original):
    """The amortization of intangibles, to the million where the note rounds it (AMD's "$2.4 billion") and the cash flow doesn't."""
    note, cash = (_series(facts, (tag,), False, original=original) for tag in FLOW_TAGS['amortization'])
    return {**cash, **{k: cash[k] if k in cash and abs(cash[k] - v) <= 0.05 * abs(v) else v for k, v in note.items()}}


def _whole_da(each, depreciation, amortization):
    """The D&A tags, each as the whole line or not at all.

    Whatever its name, a tag equal to the depreciation (Marsh's since 2022), or below the year's amortization of
    intangibles (CME, Jacobs), leaves the amortization out and takes it here; below it and not the depreciation alone
    either, the tag holds a part of each and goes. The last full year speaks for the tag, except in a year where it is
    seen to hold both. One of the PARTIAL_DA counts only when nothing else the company filed for a full year differs."""
    full = lambda flow: [k for k in flow if _days(*k) >= 340]
    near = lambda a, b, room: abs(a - b) <= room * abs(b)
    out = []
    for i, flow in enumerate(each):
        years, last = full(flow), max(full(flow), key=lambda k: k[1], default=None)
        added, first = amortization.get(last), depreciation.get(last)
        if last and any(_days(last[1], k[1]) > 370 for k in full(depreciation)):
            added = None  # a tag dropped years ago
        if i == FLOW_TAGS['da'].index(OTHER_DA) or not added or added <= 0.1 * flow[last]:
            out.append(flow)  # OTHER_DA has its own rule, _with_amortization
        elif first and near(flow[last], first, 0.02) or first is None and 0 < flow[last] < 0.98 * added:
            both = [k for k in years if k in depreciation and k in amortization and near(flow[k], depreciation[k] + amortization[k], 0.02)]
            begun = min((k for k in years if k in amortization), key=lambda k: k[1])
            small = amortization[begun] <= 0.1 * flow[begun]  # not stated in the years before because it was next to nothing
            holds = lambda p: any(s <= p[0] and p[1] <= e for s, e in both) or small and p[1] <= begun[0]
            out.append({p: v if holds(p) else v + amortization[p] for p, v in flow.items() if holds(p) or p in amortization})
        else:
            out.append({} if 0 < flow[last] < 0.98 * added else flow)
    for i, tag in enumerate(FLOW_TAGS['da']):
        if tag in PARTIAL_DA:
            years = full(out[i])
            most = lambda k: max((flow.get(k, 0) for j, flow in enumerate(out) if j != i), default=0) or out[i][k]
            if not years or not all(near(out[i][k], most(k), 0.05) for k in years):
                out[i] = {}
    return out


def _flow(facts, field, years, beside=None):
    """({end: quarter}, {end: full year}, {end: twelve months}, {end: scope}) of one line.

    Each tag is worked out on its own, because two tags may state the line with different reach, and a quarter taken as
    one tag's year less another's nine months would be neither. A tag borrows from another the periods it lacks only
    when both agree on the last period they share. The first tag in the list that gives a figure wins (the largest, for
    the lines in WIDEST); the tags put together, whatever they say, fill what is left, for a company that changed tags.
    The scope names the group of agreeing tags behind the figure: two dates with different ones don't compare (American
    Express states its whole revenue only since 2024, and the fees alone before). beside: see _twelve, by date."""
    widest, ends = field in WIDEST, sorted({e for _, e in years})
    versions = []
    for original in (False, True):
        each = [_series(facts, (t,), False, original=original) for t in FLOW_TAGS[field]]
        if field == 'da':
            parts = _series(facts, FLOW_TAGS['depreciation'], False, original=original), _amortization(facts, original)
            each = _whole_da(each, *parts) + [_both_parts(*parts), _with_amortization(each[FLOW_TAGS['da'].index(OTHER_DA)], *parts)]
            if original:  # first filed as the whole line and relabelled since (AMD's 2024): the amortization isn't added to it twice
                each[-1] = {k: latest[k] if k in latest and abs(v - parts[1][k] - latest[k]) <= 0.02 * latest[k] else v for k, v in each[-1].items()}
            latest = each[-1]
        if field == 'revenue':  # sales with the taxes on them stand in only where the filing doesn't state them without
            net, taxed = (each[FLOW_TAGS[field].index(f'RevenueFromContractWithCustomer{x}cludingAssessedTax')] for x in ('Ex', 'In'))
            for k in net.keys() & taxed.keys():
                if taxed[k] > 1.01 * net[k]:
                    del taxed[k]
        if field in OUTFLOWS:  # a period filed below zero is the filer's sign; only a quarter worked out here may take back
            each = [{k: abs(v) for k, v in flow.items()} for flow in each]
        joined, together, group = [], {}, list(range(len(each) + 1))
        for i, flow in enumerate(each):
            whole = dict(flow)
            for j, other in enumerate(each):
                shared = sorted(flow.keys() & other.keys(), key=lambda k: (k[1], _days(*k)))
                agree = lambda k: abs(flow[k] - other[k]) <= 0.01 * abs(flow[k])
                if shared and agree(shared[-1]):
                    whole = {**other, **whole}
                if any(agree(k) for k in (*shared[-1:], *[k for k in shared if _days(*k) >= 340][-1:])):
                    group = [group[i] if g == group[j] else g for g in group]
            joined.append(whole)
            together = {**flow, **together}
        versions.append((*joined, together))

    found, spent, refused = [], {}, {}
    for flow, first in zip(*versions):
        sums = _yearly_sums(flow, first, beside)
        if field in ONLY_GROW:  # twelve months below the year to date, in this tag or one before it, miss part of the line
            for (s, e), v in flow.items():
                if _days(s, e) < 340:
                    spent[e] = max(spent.get(e, v), v)
            short = {e: math.nan for e, v in sums.items() if v < 0.99 * spent.get(e, v)}
            refused |= short
            sums = {e: v for e, v in sums.items() if e not in short}
        found.append((_quarters(flow, years, first), _quarters(flow, years, first, skipped=True), {e: v for (s, e), v in flow.items() if e in ends and _days(s, e) >= 340}, sums))

    def best(candidates):
        """({end: value}, {end: group}). Of the lines in WIDEST, the largest at the latest date; the dates before it take
        the same group's figure where there is one (and it isn't a small part of the line), so the line keeps its meaning
        (Mastercard's fees before and after rebates)."""
        out, by = {}, {}
        for n, new in enumerate(candidates):
            for e, v in new.items():
                if e not in out or widest and n < len(joined) and v > out[e]:
                    out[e], by[e] = v, group[n]
        lead = by[max(out)] if widest and out else None
        for n, new in enumerate(candidates[:len(joined)]):
            for e, v in new.items():
                if group[n] == lead and (v > out[e] if by[e] == lead else v >= 0.5 * out[e]):
                    out[e], by[e] = v, lead
        return out, by

    full, scope = best([x[2] for x in found])
    if widest:  # a tag that covered only part of the line in the last full year covers only part of it since
        def whole(year, values):
            last = lambda e: max((d for d in full if d <= e), default=None)
            return {e: v for e, v in values.items() if not v < 0 and ((d := last(e)) is None or year.get(d) is not None and year[d] >= 0.8 * full[d])}
        found = [(whole(year, new), whole(year, more), year, whole(year, new_twelve)) for new, more, year, new_twelve in found]
    (quarters, by_quarter), (more, by_more), (twelve, by_twelve) = (best([x[i] for x in found]) for i in (0, 1, 3))
    if field != 'salesTaxes':  # it only corrects a revenue, so it counts as filed alone
        quarters, by_quarter = {**more, **quarters}, {**by_more, **by_quarter}
    return quarters, full, {**refused, **twelve}, {**by_quarter, **scope, **by_twelve}


def _debt(series, end, year_end, owed, interest, bank=False, repaid=None):
    """(debt without leases, finance leases) at a balance date; the debt is None when the filings don't give all of it.

    series(tag): the balances of a tag by date; year_end: the last fiscal year end, up to end; owed: the largest line that
    says money is owed (OWED) at the date and since the year end, and the largest of the other SIGNS; interest: twelve
    months of it; bank: whether it takes deposits; repaid: when the last of the LONG_LINES filed says zero, the most
    that was owed in the year up to the date, else None."""
    at = lambda *tags: next((v for tag in tags if (v := series(tag).get(end)) is not None), None)
    lately_at = lambda tag: next((v for d, v in sorted(series(tag).items(), reverse=True) if year_end <= d <= end), None)

    def lines(groups):
        found = [v for group in groups if (v := next((x for tag in group if (x := at(tag)) is not None), None)) is not None]
        return sum(found) if found else None
    less = lambda value, part: value - part if value is not None and part and value > part else value
    leases = lately_at('FinanceLeaseLiability')
    leases_short, leases_long = lately_at('FinanceLeaseLiabilityCurrent') or 0, lately_at('FinanceLeaseLiabilityNoncurrent')
    leases = leases_long + leases_short if leases is None and leases_long is not None else leases
    leases_long = max((leases or 0) - leases_short, 0) if leases_long is None else leases_long
    borrowings, whole = at(*STOCK_TAGS['borrowings']), at('DebtCurrent')
    # Due within a year. DebtCurrent holds all of it, short-term loans included, unless the long-term part alone is larger.
    due = at(*STOCK_TAGS['debtCurrent'])
    if due is None and (short := at('LongTermDebtAndCapitalLeaseObligationsCurrent')) is not None:
        # The same line as the short-term borrowings, under another name, holds no leases (IBM).
        due = short if borrowings and abs(short - borrowings) <= 0.01 * short else less(short, leases_short)
    due = lines(SHORT_DEBT) if due is None else due
    parts = [x for x in (due, borrowings) if x is not None]
    if len(parts) == 2 and abs(due - borrowings) <= 0.01 * max(parts):
        parts.pop()  # one line under two names
    current = (sum(parts) if parts else None) if whole is None else whole if whole >= (due or 0) else max(due, whole + (borrowings or 0))
    # The whole, as the filing puts it together: the part due after a year (stated with or without leases) plus the
    # current one, or a total that holds both.
    parts_of = lambda long: long + (current or 0) if long is not None else None
    total_of = lambda long: long + (borrowings or 0) if long is not None else None  # a long-term total holds its current part
    mixed, both = at('LongTermDebtAndCapitalLeaseObligations'), at('LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities')
    own = parts_of(at(*STOCK_TAGS['debtNoncurrent']))
    splits_it = any(abs(_days(d, end)) <= 400 for d in series('LongTermDebtNoncurrent'))
    total = max((x for x in (parts_of(less(mixed, leases_long)) if both is None else total_of(less(both, leases)),
                             # beside a DebtCurrent, for a company with no other line for the part due after a year, it is that part
                             (parts_of if whole is not None and mixed is None and not splits_it else total_of)(at(*STOCK_TAGS['debtTotal'])),
                             at('DebtLongtermAndShorttermCombinedAmount'), less(at('DebtAndCapitalLeaseObligations'), leases)) if x is not None), default=None)
    size, now, lately = at('Assets') or 0, owed[0] or 0, owed[1]
    fits = lambda debt, larger: larger - debt - (leases or 0) <= max(0.25 * debt, 0.03 * size)  # no line shows that a good part is missing
    if own is not None and (total is None or total <= 1.25 * own):
        total = own  # its own two lines, unless the total shows that they leave a good part out
    longer = lines(LONG_DEBT)
    # The interest must be in keeping with the debt. A bank's is its deposits' too; there, one total or both the long and
    # the short part being stated will do.
    stated = at('DebtLongtermAndShorttermCombinedAmount', 'DebtAndCapitalLeaseObligations') is not None or borrowings is not None and (total or longer)
    bears = lambda debt: interest <= 0.15 * max(debt, lately) or bank and stated
    if total and own is None and (longer or 0) > 1.02 * total:
        return None, leases  # a total smaller than the instruments beside it holds only part of the debt (Supermicro)
    if total and total >= (current or 0):
        return (total if fits(total, now) and (own is not None or bears(total)) else None), leases
    # Only instruments or the short part: they count when no larger line shows that some is missing.
    debt = longer + (current or 0) if longer is not None else current
    if debt:
        return (debt if fits(debt, lately) and bears(debt) else None), leases
    # No debt: the balance sheet is there, no line says money is owed at its date nor was owed or borrowed since the last
    # year end (unless one now says zero), and there is next to no interest, paid or booked. A missing line alone proves
    # nothing: many companies name their debt their own way.
    liabilities = at('Liabilities') or size - (at(*STOCK_TAGS['equity'], *STOCK_TAGS['equityWithMinority']) or 0)
    # After a zero in the filing, the interest may also be that of a debt repaid in the year, or the fees of an unused
    # credit line: at 5% a year, that of a debt of 3% of the assets, the part "fits" lets go (Palantir).
    paid = max(1e6, 0.003 * liabilities, 0.15 * (lately or 0), *((0.15 * repaid, 0.05 * 0.03 * size) if repaid is not None else ()))
    free = size and not now and not at('LiabilitiesSubjectToCompromise') and (owed[0] == 0 or not lately and owed[2] <= 0.01 * size) and interest <= paid
    return (0.0 if free else None), leases


def _operating_leases(series, year_end, end):
    """What is owed on operating leases: many state the total only once a year, in a note, and its two parts every quarter.
    A part missing at the date is the last one stated since the year end."""
    total, short, long = (series(f'OperatingLeaseLiability{part}') for part in ('', 'Current', 'Noncurrent'))
    if end in total:
        return total[end]
    lately = lambda flow: next((v for d, v in sorted(flow.items(), reverse=True) if year_end <= d <= end), None)
    return long[end] + (lately(short) or 0) if end in long else lately(total)


def _distinct(ends, lines, balances, quarters=False):
    """The period ends, oldest first, each period once; lines: {name: {end: value}}.

    A filing may date a period a few days off (Waters tags its segments to June 30 and its quarter to June 28): of two
    ends within ten days one stays, with a revenue and a balance sheet if either has them, or the later, and takes the
    lines only the other has when the two don't contradict each other. A company that moves its fiscal year restates past
    quarters on the new calendar beside the old ones (Ferguson): of two quarters that overlap, the one with fewer lines
    goes, unless that leaves a hole or a later year's quarter needs it to compare with."""
    out = []
    count = lambda end: sum(line.get(end) is not None for line in lines.values())
    for end in sorted(ends):
        if not out or _days(out[-1], end) > 10:
            out.append(end)
            continue
        other, kept = sorted((out[-1], end), key=lambda e: (bool(lines['revenue'].get(e)), e in balances, e))
        out[-1] = kept
        both = [(line[kept], line[other]) for line in lines.values() if line.get(kept) is not None and line.get(other) is not None]
        for line in lines.values() if all(abs(a - b) <= 0.01 * abs(a) for a, b in both) else ():
            if line.get(kept) is None and line.get(other) is not None:
                line[kept] = line[other]
    for first, second in list(zip(out, out[1:]))[::-1] if quarters else ():
        for end in sorted((first, second), key=count) if _days(first, second) < 70 and first in out and second in out else ():
            i = out.index(end)
            if 0 < i < len(out) - 1 and _days(out[i - 1], out[i + 1]) <= 125 and not any(355 <= _days(end, d) <= 375 for d in out):
                del out[i]
                break
    # What was filed before years of silence is another life of the company (Talen until 2015 and since 2024).
    return out[max((i for i in range(1, len(out)) if _days(out[i - 1], out[i]) > 800), default=0):]


def rows(symbol, period):
    """Rows oldest first: {'end', fields...}, in US dollars; [] when the SEC has no filings for the ticker.

    A quarter's row also carries 'ttm', the twelve months ending there as the filings give them (see _twelve)."""
    cik = company_financials._KNOWN_CIKS.get(symbol) or company_financials._ticker_index().get(symbol.replace('.', '-'))
    if not cik:
        return []
    taxonomies = _facts(cik)
    facts = _with_extra(cik, taxonomies.get('us-gaap') or {})
    restated = {}
    counts = _shares(taxonomies.get('dei') or {}, facts, restated)
    # Companies with more than one class of stock (Meta, Alphabet) file their counts by class, which companyfacts
    # leaves out, so the period's weighted basic shares stand in: with the diluted-to-basic ratio they give diluted EPS.
    # Without those either (Tyson), the diluted average does, and its earnings need no ratio. An average is on the share
    # basis of the day it was last filed: later reports state past years over again after a split.
    weighted, weighted_diluted, stated = {}, {}, {}
    for out, tags in ((weighted, ('WeightedAverageNumberOfSharesOutstandingBasic',)),
                      (weighted_diluted, ('WeightedAverageNumberOfDilutedSharesOutstanding',))):
        filed = {}
        for (s, e), v in sorted(_series(facts, tags, False, 'shares', dates=filed).items(), key=lambda item: -_days(*item[0])):
            stated[e] = filed[s, e] or e
            out[e] = v * UNITS.get(symbol, 1)  # the shortest period ending that day, the quarter's own rather than the year to date
    # Fiscal years from whichever line gives them: a company that dropped its revenue tag still has its other years.
    starts, closings = {}, []
    for k in ('operatingCash', 'netIncome', 'revenue'):
        for s, e in _series(facts, FLOW_TAGS[k], False):
            if 300 <= _days(s, e) <= 380:
                starts[e] = s
                closings.append(e)
    # Some also file any twelve months (Amazon's cash flows, Southwest Gas): of two that overlap, the one closing at
    # the company's usual time of the year is the fiscal year.
    usual = lambda e: sum(abs((_days(e, d) + 182) % 365.25 - 182) <= 10 for d in closings)
    closing = {e: usual(e) for e in starts}
    starts = {e: s for e, s in starts.items() if not any(e != d and abs(_days(e, d)) < 300 and closing[d] > closing[e] for d in starts)}
    years = sorted((s, e) for e, s in starts.items())
    under_way = []
    if years and period != 'annual':
        # The fiscal year under way has no annual total yet; its quarters still count, from its own start, the day
        # after the last full year ends.
        last = date.fromisoformat(years[-1][1])
        under_way = [((last + timedelta(days=1)).isoformat(), (last + timedelta(days=371)).isoformat())]
    read = {k: _flow(facts, k, years + under_way) for k in FLOW_TAGS if k not in PARTS}
    _derived(read, bool(_series(facts, STOCK_TAGS['currentLiabilities'], True)), cik in INTEREST_IN_OTHER)
    # A small restatement of the D&A may be a large part of it and still nothing beside the EBITDA (eBay): then only the
    # EBITDA has a number.
    whole_da = {}
    if any(math.isnan(v) for v in read['da'][2].values()):
        earned = {e: v for e, v in read['ebit'][2].items() if v > 0}
        whole_da = _flow(facts, 'da', years + under_way, earned)[2]
    eps = {k: _series(facts, tags, False, 'USD/shares') for k, tags in EPS_TAGS.items()}
    kept = {}

    def series(tag):
        if tag not in kept:
            kept[tag] = _series(facts, (tag,), True)
        return kept[tag]

    # The largest line of each kind by date: what is owed, the other signs of debt, twelve months of interest.
    owed, signs, interest = {}, {}, {}
    for tag in facts:
        if OWED.search(tag) and not NOT_OWED.search(tag):
            for end, value in series(tag).items():
                owed[end] = max(owed.get(end, 0), value)
        elif SIGNS.search(tag) and not re.search(r'Securit|Receivable|Investment|Premium|Discount|Gain|Loss|Adjustment', tag):
            for end, value in (*series(tag).items(), *((e, v) for (_, e), v in _series(facts, (tag,), False).items())):
                signs[end] = max(signs.get(end, 0), value)
    long_owed = {}
    for tag in LONG_LINES:
        for end, value in series(tag).items():
            long_owed[end] = max(long_owed.get(end, 0), value)
    for tag in INTEREST:
        for end, value in _yearly_sums(_series(facts, (tag,), False)).items():
            interest[end] = max(interest.get(end, 0), abs(value))
    deposits = {*series('Deposits'), *(e for _, e in _series(facts, ('InterestExpenseDeposits',), False))}
    if period == 'annual':
        ratios = {}
        values = {k: full for k, (_, full, _, _) in read.items()}
        # Ten years for the table and the charts, and the one before, for the first one's change over a year.
        ends = _distinct([e for _, e in years], values, series('Assets'))[-YEARS - 1:]
        for s, e in years:
            for k in EPS_TAGS:
                ratios[k, e] = eps[k].get((s, e))
        yearly = {}
    else:
        values = {k: quarters for k, (quarters, _, _, _) in read.items()}
        # Each quarter's place in its fiscal year, named for the year the fiscal year ends in, as the SEC filings do.
        named = [(fs, fe, _fiscal_name(fe)) for fs, fe in years]
        if under_way:
            named.append((*under_way[0], named[-1][2] + 1))
        # Earnings per share don't add up across quarters, so only a quarter's own figure counts; a fourth quarter,
        # filed only inside the annual report, takes its full year's ratio of diluted to basic.
        ratios = {(k, e): v for k in EPS_TAGS for (s, e), v in eps[k].items() if 80 <= _days(s, e) <= 100}
        yearly = {e: dilution(eps['epsBasic'].get((s, e)), eps['epsDiluted'].get((s, e))) for s, e in years}
        # Seven years of quarters: the multiples' history and five-year growth need them; the table shows the last twelve.
        ends = _distinct(set().union(*values.values()), values, series('Assets'), quarters=True)[-QUARTERS:]
    out = []
    for end in ends:
        at = lambda *tags: next((v for tag in tags if (v := series(tag).get(end)) is not None), None)
        year_end = max((e for _, e in years if e <= end), default=end)
        most = lambda kind: max((v for d, v in kind.items() if year_end <= d <= end), default=0)
        row = {'end': date.fromisoformat(end), **_lines({k: v.get(end) for k, v in values.items()}), 'scope': read['revenue'][3].get(end)}
        if period != 'annual':
            # A line left out here is one the filings don't add up for: the four quarters may. None is one nothing can.
            row['ttm'] = {k: None if math.isnan(v) else v for k, v in _lines({k: twelve.get(end) for k, (_, _, twelve, _) in read.items()}).items() if v is not None}
            if 'da' in row['ttm'] and row['ttm']['da'] is None and (ebit := row['ttm'].get('ebit')) and not math.isnan(whole_da.get(end, math.nan)):
                row['ttm']['ebitda'] = ebit + whole_da[end]
            fiscal = next(((name, max(1, min(4, round(_days(fs, end) / 91.3)))) for fs, fe, name in named if fs < end <= fe), None)
            if fiscal:
                row['fiscalYear'], row['fiscalQuarter'] = fiscal
        if end in yearly and ('epsDiluted', end) not in ratios:
            row['dilution'] = yearly[end]
        else:
            row['dilution'] = dilution(ratios.get(('epsBasic', end)), ratios.get(('epsDiluted', end)))
        for k in ('assets', 'currentAssets', 'currentLiabilities', 'inventories', 'ppe', 'goodwill', 'retained', 'equity', 'cash'):
            row[k] = at(*STOCK_TAGS[k])
        if row['equity'] is None and (whole := at(*STOCK_TAGS['equityWithMinority'])) is not None:
            row['equity'] = whole - (at(*STOCK_TAGS['minority']) or 0)
        if row['cash'] is None and (mixed := at(*STOCK_TAGS['cashWithRestricted'])) is not None:
            row['cash'] = max(mixed - (at('RestrictedCash', 'RestrictedCashAndCashEquivalentsAtCarryingValue', 'RestrictedCashAndCashEquivalents') or 0), 0)
        investments = at(*STOCK_TAGS['investments'])
        if investments is not None and row['cash'] is not None:
            row['cash'] += investments
        word = max((d for d in long_owed if d <= end), default=None)
        repaid = max((v for d, v in owed.items() if d == word or 0 <= _days(d, end) <= 380), default=0) if word and not long_owed[word] else None
        row['debt'], finance = _debt(series, end, year_end, (owed.get(end), most(owed), most(signs)), most(interest), end in deposits, repaid)
        leases = [x for x in (_operating_leases(series, year_end, end), finance) if x is not None]
        row['debtWithLeases'] = (row['debt'] or 0) + sum(leases) if row['debt'] is not None or leases else None
        # The count closest after the period end (a filing's cover states it a few weeks later), else the period's
        # average, else the last count before it if it isn't older than a year end.
        after = [d for d in counts if d >= end and _days(end, d) <= 120]
        before = [d for d in counts if d < end and _days(d, end) <= 100]
        row['shares'], row['counted'] = (counts[min(after)], restated.get(min(after), min(after))) if after else (weighted.get(end), stated.get(end, end))
        if not row['shares'] and weighted_diluted.get(end):
            row['shares'], row['dilution'] = weighted_diluted[end], 1.0
        if not row['shares'] and before:
            row['shares'], row['counted'] = counts[max(before)], restated.get(max(before), max(before))
        row['counted'] = date.fromisoformat(row['counted'])
        row['eps'] = row['netIncome'] / row['shares'] if row['netIncome'] is not None and row['shares'] else None
        out.append(row)
    return out


def _derived(read, classified, interest_in_other):
    """Fill the operating income and the financial result from the income before taxes, in place; it leaves read.

    The financial result is what stands between the operating income and the income before taxes, so that the lines add up.
    The filed "other income" is that for most companies, and leaves the interest out for the rest (Walmart, Netflix, Comcast):
    it stands in for a period without the income before taxes only when the two agree where both are known.

    A company that never states an operating income (Nike, J&J, Merck) gets its earnings before interest and taxes: the
    income before taxes plus the interest. classified: whether its balance sheet has current liabilities; one without is
    a lender's or a lessor's (Deere, banks), for whom interest is a cost of the business."""
    pretax, net, spent, other, ebit = (read[k] for k in ('pretax', 'netInterest', 'interestExpense', 'financialResult', 'ebit'))
    del read['pretax'], read['netInterest']
    known = lambda values, e: values.get(e) is not None and not math.isnan(values[e])
    close = lambda a, b, size: abs(a - b) <= 0.01 * max(abs(a), abs(b), abs(size))
    last = max(pretax[1], default=None)
    since = (date.fromisoformat(last) - timedelta(days=365 * YEARS)).isoformat() if last else ''
    if last and classified and not any(known(ebit[i], e) for i in (0, 1) for e in ebit[i] if e > since):
        for i in range(3):
            for e in pretax[i]:
                if not known(pretax[i], e):
                    continue
                if interest_in_other:
                    interest = -other[i][e] if known(other[i], e) else None
                elif known(spent[1], last):  # one meaning for the whole series: the expense, or the net for who states only that
                    interest = spent[i][e] if known(spent[i], e) else None
                else:
                    interest = -net[i][e] if known(net[i], e) else None
                if interest is not None:
                    ebit[i][e] = pretax[i][e] + interest
    whole = [close(pretax[i][e] - ebit[i][e], other[i][e], ebit[i][e]) for i in (1, 0) for e in sorted(other[i], reverse=True)
             if known(other[i], e) and known(pretax[i], e) and known(ebit[i], e)]
    for i in range(3):
        for e in {*other[i], *pretax[i]}:
            if known(pretax[i], e) and known(ebit[i], e):
                other[i][e] = pretax[i][e] - ebit[i][e]
            elif whole and sum(whole) < 0.9 * len(whole):
                other[i].pop(e, None)


def _yearly_sums(flow, original=None, beside=None):
    return {e: v for e in {e for _, e in flow} if (v := _twelve(flow, original or flow, e, (beside or {}).get(e, 0))) is not None}


def _lines(v):
    """The page's lines from the filed ones of one period, a quarter or a year."""
    taxes, filed = v.pop('salesTaxes'), v['grossProfit']
    cost = v.pop('costOfSales')
    if taxes and filed is not None and cost is not None and v['revenue'] is not None and abs(v['revenue'] - taxes - filed - cost) <= 0.01 * v['revenue']:
        v['revenue'] -= taxes  # sales stated with the excise taxes on them (Brown-Forman): the gross profit says which are net
    if v['grossProfit'] is None and cost is not None and v['revenue'] is not None:
        v['grossProfit'] = v['revenue'] - cost
    lines = [v.pop(k) for k in ('improvements', 'wells', 'otherCapex')]
    if v['capex'] is None and (found := [x for x in lines if x is not None]):
        # "Other" equipment may be a small part of the purchases (Delta's ground equipment, not its aircraft), so without
        # an improvements line the sum counts only when it is in keeping with the depreciation.
        v['capex'] = sum(found) if lines[0] is not None or v['da'] and sum(found) >= 0.5 * v['da'] else None
    v['ebitda'] = v['ebit'] + v['da'] if v['ebit'] is not None and v['da'] is not None else None
    v['taxes'] = -v['taxes'] if v['taxes'] is not None else None  # an expense, shown as it reduces profit
    v['freeCash'] = v['operatingCash'] - v['capex'] if v['operatingCash'] is not None and v['capex'] is not None else None
    return v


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
