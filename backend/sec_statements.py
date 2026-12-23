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
# A bank's total revenue, for the many that don't tag one: net interest income plus noninterest income, of one filing.
BETWEEN = 'IncomeBeforeTaxesLessOperatingIncome'
BANK_REVENUE, BANK_PARTS = 'NetInterestAndNoninterestIncome', ('InterestIncomeExpenseNet', 'NoninterestIncome')
COMMON, COMMON_AS_WHOLE = 'NetIncomeLossAvailableToCommonStockholdersBasic', 'NetIncomeWithoutPreferredDividends'
OTHER_DA = 'OtherDepreciationAndAmortization'
# D&A under names that some companies give to only a part of it (the cost of sales' share, the oil fields').
PARTIAL_DA = ('UtilitiesOperatingExpenseDepreciationAndAmortization', 'CostOfGoodsAndServicesSoldDepreciationAndAmortization',
              'CostDepreciationAmortizationAndDepletion', 'ResultsOfOperationsDepreciationDepletionAmortizationAndAccretion')
FLOW_TAGS = {
    'grossProfit': ('GrossProfit',),
    'revenue': ('RevenueFromContractWithCustomerExcludingAssessedTax', 'Revenues', 'SalesRevenueNet', 'RevenueFromContractWithCustomerIncludingAssessedTax',
                'RegulatedAndUnregulatedOperatingRevenue', 'RegulatedOperatingRevenue', 'RevenuesNetOfInterestExpense', BANK_REVENUE),
    # Booking and Viatris state only what is left for the common shares; see _filed for when it counts.
    'netIncome': ('NetIncomeLoss', 'ProfitLoss', COMMON_AS_WHOLE),
    'ebit': ('OperatingIncomeLoss',),
    # Microsoft and others report D&A only as "depreciation, amortization and other" in the cash flow statement.
    'da': ('DepreciationDepletionAndAmortization', 'DepreciationAndAmortization', 'DepreciationAmortizationAndOther',
           'DepreciationAmortizationAndAccretionNet', 'DepreciationDepletionAndAmortizationPropertyPlantAndEquipment',
           OTHER_DA, *PARTIAL_DA),
    # "Other income", with the interest in it for most companies and beside it for others (Walmart, Comcast): see _derived.
    'financialResult': ('NonoperatingIncomeExpense',),
    'pretax': ('IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments',
               'IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest'),
    # For companies that name the income before taxes their own way (P&G, Oracle, McDonald's): see _before_taxes.
    'profit': ('ProfitLoss',),
    'equityMethod': ('IncomeLossFromEquityMethodInvestments',),
    'domestic': ('IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic',),
    'foreign': ('IncomeLossFromContinuingOperationsBeforeIncomeTaxesForeign',),
    'between': (BETWEEN,),  # the income before taxes less the operating income of the same report, made in _filed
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
    'netCommon': (COMMON,),
}
PARTS = ('depreciation', 'amortization')
MINORITY = ('MinorityInterest', 'NetIncomeLossAttributableToNoncontrollingInterest', 'NetIncomeLossAttributableToRedeemableNoncontrollingInterest')
# The lines a company states over again, without a business it sold, in the years and months of later reports.
RESTATED = ('revenue', 'grossProfit', 'costOfSales', 'ebit', 'pretax')
BREAK = 0.03  # two figures for one period further apart than this are on two bases, and their changes over a year mislead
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
# the lines read from one tag alone, {line: tag}, for a company whose other tags for it hold a part of the line (Cisco);
# "with", the two tags of a line stated in two, see _put_together.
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


def _span(entry):
    """(start, end) of a flow's entry in a report of FORMS or of a change of fiscal year, None for any other."""
    if not isinstance(entry, dict) or entry.get('form') not in (*FORMS, '10-KT') or not isinstance(entry.get('val'), (int, float)):
        return None
    try:
        start, end = entry.get('start'), entry.get('end')
        return (start, end) if start and 80 <= _days(start, end) <= 380 else None
    except (TypeError, ValueError):
        return None


def _well_dated(entries):
    """The entries of one tag without those that a report gives the wrong dates.

    A later report that repeats one figure for two periods (Comfort Systems' first quarter of 2025, also as all of 2025) is
    wrong about the one where the other reports say something else. The full year filed as its last quarter goes too, and
    it is the year when the report doesn't date it otherwise (L3Harris in 2025). A year comes from the annual reports."""
    spans = [(k, e) for e in entries if (k := _span(e))]
    values, reports, first = {}, {}, {}
    for key, e in spans:
        first[key] = min(first.get(key, '9'), e.get('filed') or '')
        values.setdefault(key, set()).add(e['val'])
        reports.setdefault((e.get('filed'), e['val']), set()).add(key)
    apart = lambda a, b: abs(a - b) > 0.005 * max(abs(a), abs(b))
    contested = {k for k, v in values.items() if len(v) > 1 and any(apart(x, y) for x in v for y in v)}
    annual = {k for k, e in spans if _days(*k) >= 340 and not e['form'].startswith('10-Q')}
    years = {k[1]: (k, e['val']) for k, e in spans if _days(*k) >= 340}
    nine = {k: e['val'] for k, e in spans if 240 <= _days(*k) <= 300}
    before = lambda end: next(((k, v) for k, v in nine.items() if 75 <= _days(k[1], end) <= 125), None)
    held = {(k, e.get('filed')): e['val'] for k, e in spans}
    # Of two quarters a year apart, a figure in whole millions may simply be the same (News Corp's 114).
    twice = lambda key, e: any(k not in contested and (e['val'] % 1e6 or k[0] <= key[1] and key[0] <= k[1]) for k in reports[e.get('filed'), e['val']])

    def to_date(key, e):
        """Whether a quarter's figure is the one of the year to that day, with its share in the months before (SAIC's July of 2024)."""
        longer = [k for k in reports[e.get('filed'), e['val']] if k[1] == key[1] and 150 <= _days(*k) <= 300]
        return abs(e['val']) >= 1e7 and any(0.35 <= v / e['val'] <= 0.75 for s, _ in longer for (k, _), v in held.items() if k[0] == s and 0 <= _days(k[1], key[0]) <= 5)

    def wrong(key, e):
        if key in contested and e['val'] and (e.get('filed') or '') > first[key] and twice(key, e):
            return True
        if e['val'] and _days(*key) <= 100 and to_date(key, e):
            return True
        if key in annual and e['form'].startswith('10-Q'):
            return True
        if _days(*key) <= 100 and (year := years.get(key[1])) and year[1] and not apart(e['val'], year[1]) and (rest := before(key[1])):
            return rest[0][0] == year[0][0] and abs(year[1] - rest[1] - e['val']) > 0.05 * abs(e['val'])
        return False
    bad = [(k, e) for k, e in spans if wrong(k, e)]
    gone, mistaken = {id(e) for _, e in bad}, {e.get('filed') for k, e in bad if _days(*k) <= 100}
    out = []
    for e in entries:
        if id(e) in gone:
            continue
        key = _span(e) if mistaken and e.get('filed') in mistaken else None
        if key and _days(*key) <= 100 and e['form'].startswith('10-K') and key[1] not in years and (rest := before(key[1])) and 1.15 <= e['val'] / (rest[1] or math.inf) <= 2:
            e = {**e, 'start': rest[0][0]}
        out.append(e)
    return out


def _new_calendar(entries):
    """The entries plus the twelve months to the end of a 10-KT, the report of a change of fiscal year: the last full year
    plus the months the report is on less the same months a year before, all three stated in it (Ferguson's 2025)."""
    spans = {k: e for e in entries if (k := _span(e)) and e['form'] == '10-KT'}
    out = [e for e in entries if not isinstance(e, dict) or e.get('form') != '10-KT']
    full = {k[1] for e in out if (k := _span(e)) and _days(*k) >= 340}
    for (start, end), e in spans.items():
        if _days(start, end) >= 340 or end in full:
            continue
        last = next((k for k in spans if _days(*k) >= 340 and 0 < _days(k[1], start) <= 8), None)
        ago = last and next((k for k in spans if abs(_days(last[0], k[0])) <= 8 and abs(_days(*k) - _days(start, end)) <= 8), None)
        if ago:
            out.append({**e, 'form': '10-K', 'moved': True, 'val': spans[last]['val'] + e['val'] - spans[ago]['val'],
                        'start': (date.fromisoformat(ago[1]) + timedelta(days=1)).isoformat()})
    return out


def _one_basis(tags):
    """({tag: entries}, {year ends whose last quarter can't be told}, {year end put on a new basis: (start,
    end of the nine months, day of the annual report)}) of one line, for a year first reported without a
    business that the reports of its months still held (Occidental's 2025).

    That annual report restates the year before too, while the report of the nine months left theirs as they were. The
    months are then the ones a later report restates in keeping with the year, and with none yet, the quarter is neither."""
    spans = {}  # {period: {report: values}}
    for entries in tags.values():
        for e in entries:
            if key := _span(e):
                spans.setdefault(key, {}).setdefault(e.get('filed') or '', []).append(float(e['val']))
    near = lambda key, days, end: next((k for k in spans if abs(_days(*k) - days) <= 8 and abs(_days(k[1], end) - 365) <= 15), None)

    def shift(key, report):
        """How far a report moves a period from what was first filed for it, None when it says nothing of it or is the first."""
        filed = spans.get(key) or {}
        if report not in filed or report == min(filed):
            return None
        return min((b / a - 1 for a in filed[min(filed)] for b in filed[report] if a), key=abs, default=None)
    unknown, rebased = set(), {}
    for year in [k for k in spans if _days(*k) >= 340]:
        report, prior = min(spans[year]), near(year, _days(*year), year[1])
        nine = next((k for k in spans if k[0] == year[0] and 240 <= _days(*k) <= 300), None)
        # Only what its own annual report says, and the one before: a tag may have been taken up years later.
        if not prior or not nine or min(spans[nine]) >= report or not report or not 0 < _days(year[1], report) <= 200:
            continue
        moved, ago = shift(prior, report), near(nine, _days(*nine), nine[1])
        then = ago and shift(ago, min(spans[nine]))
        if moved is None or abs(moved) <= 0.05 or then is None or abs(then) > 0.4 * abs(moved):
            continue
        fits = lambda x: x is not None and x * moved > 0 and abs(x - moved) <= max(0.05, 0.5 * abs(moved))
        if any(e['val'] and f == year[1] and _days(s, f) <= 100 for entries in tags.values() for e in entries if (k := _span(e)) for s, f in (k,)):
            continue  # the quarter is there by itself
        if any(f > report and fits(shift(nine, f)) for f in spans[nine]):
            months = {k for k in spans if k[0] == year[0] and k[1] <= nine[1]}
            tags = {tag: _later(entries, months, report) for tag, entries in tags.items()}
            rebased[year[1]] = year[0], nine[1], report
        elif not any(f > report and abs(shift(nine, f)) <= 0.005 for f in spans[nine]):  # a later report may say that its months didn't change (Trex's 2025)
            unknown.add(year[1])
    return tags, unknown, rebased


def _follow(tags, unknown, rebased, sales):
    """The same for a line beside a revenue that was put on a new basis, where its own figures don't tell (a business sold at
    a loss, or with no profit): its months are the ones restated since, or the last quarter can't be told."""
    unknown, rebased = set(unknown), dict(rebased)
    for end, (start, nine, report) in sales.items():
        if end in rebased or end in unknown:
            continue
        months = {k for entries in tags.values() for e in entries if (k := _span(e)) and k[0] == start and k[1] <= nine}
        closing = [e for entries in tags.values() for e in entries if (k := _span(e)) and k in months and k[1] == nine and _days(*k) >= 240]
        if any((e.get('filed') or '') > report for e in closing):
            tags = {tag: _later(entries, months, report) for tag, entries in tags.items()}
            rebased[end] = start, nine, report
        elif closing:
            unknown.add(end)
    return tags, unknown, rebased


def _one_scale(tags):
    """The same for one line under two tags, where one of them is a thousand times off the other in a period (Plexus' 2025
    revenue in thousands): the one nearer to what the company states for other periods counts."""
    spans = {}
    for tag, entries in tags.items():
        for e in entries:
            if (key := _span(e)) and e['val']:
                spans.setdefault(key, {}).setdefault(tag, []).append(abs(float(e['val'])))
    usual = sorted(v for found in spans.values() for values in found.values() for v in values)
    if not usual:
        return tags
    middle, bad = usual[len(usual) // 2], set()
    for key, found in spans.items():
        for a, b in ((a, b) for a in found for b in found if a < b):
            x, y = found[a][-1], found[b][-1]
            if 0.99 <= max(x, y) / min(x, y) / 1e3 <= 1.01:
                bad.add((key, max((a, x), (b, y), key=lambda t: abs(math.log(t[1] / middle)))[0]))
    return {tag: [e for e in entries if (_span(e), tag) not in bad] for tag, entries in tags.items()} if bad else tags


def _in_scale(entries):
    """The entries without the ones a report gives a thousand times larger or smaller than most others give that period
    (Coherent's 2023 depreciation, 681.7 million in three reports and billion in the last)."""
    spans = {}
    for e in entries:
        if key := _span(e):
            spans.setdefault(key, []).append(abs(float(e['val'])))
    off = lambda v, others: 2 * sum(0.99 <= v / o / x <= 1.01 for o in others if o for x in (1e3, 1e-3)) > len(others)
    return [e for e in entries if not ((key := _span(e)) and len(spans[key]) > 2 and off(abs(float(e['val'])), spans[key]))]


def _between(out):
    """The entries of BETWEEN: the financial result, whichever report it comes from, is between two lines of that report."""
    lines = lambda tag: {(k, e.get('filed') or ''): e for e in ((out.get(tag) or {}).get('units') or {}).get('USD') or [] if (k := _span(e))}
    pretax, ebit = {}, lines(FLOW_TAGS['ebit'][0])
    for found in sorted((lines(tag) for tag in FLOW_TAGS['pretax']), key=len):
        pretax.update(found)
    last = lambda found: {k: e for (k, _), e in sorted(found.items(), key=lambda x: x[0][1])}
    pairs = {(k, f): (e, ebit[k, f]) for (k, f), e in pretax.items() if (k, f) in ebit}
    latest = last(pretax), last(ebit)
    for (k, f), e in (*pretax.items(), *ebit.items()):  # a published figure from sec_extra.json has no report
        if not f and k in latest[0] and k in latest[1]:
            pairs[k, f] = latest[0][k], latest[1][k]
    return [{**max(pair, key=lambda e: e.get('filed') or ''), 'val': pair[0]['val'] - pair[1]['val']} for pair in pairs.values()]


def _later(entries, periods, report):
    """The entries without what was filed before that report for these periods, where the same tag has something since."""
    since = {k for e in entries if (k := _span(e)) in periods and (e.get('filed') or '') > report}
    return [e for e in entries if _span(e) not in since or (e.get('filed') or '') > report]


def _filed(facts):
    """The us-gaap facts ready to read: periods dated right and on one basis, the year around a change of fiscal year, and
    a bank's total revenue. facts isn't changed."""
    out = dict(facts)
    usd = lambda tag: ((facts.get(tag) or {}).get('units') or {}).get('USD') or []
    sales = {}
    for field, tags in FLOW_TAGS.items():  # the revenue comes first
        every = {tag: _new_calendar(_well_dated(_in_scale(entries))) for tag in tags if (entries := usd(tag))}
        every = _one_scale(every) if len(every) > 1 else every
        if field == 'pretax' and len(every) == 2:  # one before and one after the part in other companies' profit: the usual one
            few, usual = sorted(every, key=lambda tag: len(every[tag]))
            held = {(_span(e), e.get('filed')) for e in every[usual]}
            every[few] = [e for e in every[few] if (_span(e), e.get('filed')) not in held]
        lines, unknown, rebased = _one_basis(every) if field in RESTATED else (every, (), {})
        if field == 'revenue':
            sales = rebased
        elif sales and field in (*RESTATED, 'da', *PARTS, 'interestExpense', 'netInterest'):
            lines, unknown, rebased = _follow(lines, unknown, rebased, sales)
        for tag, entries in lines.items():  # every: with the reports that _one_basis leaves out, for _pairs
            out[tag] = {'units': {**facts[tag]['units'], 'USD': entries}, 'unknown': unknown, 'rebased': rebased, 'every': every[tag]}
    if between := _between(out):
        # Two bases that leave what is between the two lines as it was don't matter to it (CrowdStrike's fiscal 2026).
        now, was = (_series({BETWEEN: {'units': {'USD': between}}}, (BETWEEN,), False, original=original) for original in (False, True))
        same = {end for s, end in now if _days(s, end) >= 340 and (nine := next((k for k in now if k[0] == s and 240 <= _days(*k) <= 300), None))
                and abs(now[nine] - was[nine]) <= 0.02 * abs(was[nine]) and now[s, end] == was[s, end]}
        out[BETWEEN] = {'units': {'USD': between}, 'unknown': {*(out[FLOW_TAGS['ebit'][0]].get('unknown') or ()), *(e for tag in FLOW_TAGS['pretax'] for e in (out.get(tag) or {}).get('unknown') or ())} - same}
    net, other = ({(k, e.get('filed')): e for e in ((out.get(tag) or {}).get('units') or {}).get('USD') or [] if (k := _span(e))} for tag in BANK_PARTS)
    total = [{**e, 'val': e['val'] + other[k]['val']} for k, e in net.items() if k in other]
    if total:
        out[BANK_REVENUE] = {'units': {'USD': total}}
        # Beside it, a line below it at the last date they share is only the fees, in every period.
        whole = _series(out, (BANK_REVENUE,), False)
        for tag in FLOW_TAGS['revenue'][:-1]:
            flow = _series(out, (tag,), False)
            last = max(flow.keys() & whole.keys(), key=lambda k: (k[1], _days(*k)), default=None)
            if last and flow[last] < 0.9 * whole[last]:
                out[tag] = {'units': {}}
            elif last:  # the total as the bank states it comes first
                total = [e for e in total if _span(e) not in flow]
        out[BANK_REVENUE] = {'units': {'USD': total}}
    # The part of the common shares stands in for a net income that isn't tagged when there is nothing between the two.
    stated, common = _series(out, FLOW_TAGS['netIncome'][:2], False), _series(out, (COMMON,), False)
    last = max(stated.keys() & common.keys(), key=lambda k: (k[1], _days(*k)), default=None)
    if common and (last is None or abs(stated[last] - common[last]) <= 0.001 * abs(stated[last])):
        out[COMMON_AS_WHOLE] = out[COMMON]
    # Where a report tags only the common shares' part, it is the net income before the whole one is, with the part of
    # other owners in it (Freeport's 2025: 2,204 million, and 4,152 with theirs).
    parent = _series(out, FLOW_TAGS['netIncome'][:1], False)
    shared = parent.keys() & common.keys()
    if len(shared) >= 4 and all(abs(parent[k] - common[k]) <= 0.001 * abs(parent[k]) for k in shared):
        net = out[FLOW_TAGS['netIncome'][0]]
        net['units'] = {**net['units'], 'USD': [*net['units']['USD'], *(e for e in out[COMMON]['units']['USD'] if _span(e) and _span(e) not in parent)]}
    return out


def _fiscal_name(end, before=False):
    """The fiscal year's name: the year it ends in, or the year before for a 52/53-week year that runs into the first
    days of January, and for a company that names its year ending in January or February so (before)."""
    day = date.fromisoformat(end)
    return day.year - 1 if day.month == 1 and day.day <= 7 or before and day.month <= 2 else day.year


def _named_before(facts):
    """Whether the company names a year that ends in January or February for the year before (Home Depot's fiscal 2025
    ended in February of 2026; Nvidia's fiscal 2026, in January of it), as nearly all its reports say. Some reports give
    the wrong year, so a few of them prove nothing (TJX, CrowdStrike)."""
    last = {}
    for tag in (*FLOW_TAGS['operatingCash'], *FLOW_TAGS['netIncome']):
        for e in ((facts.get(tag) or {}).get('units') or {}).get('USD') or []:
            if e.get('form') in ('10-K', '10-Q') and e.get('fy') and (k := _span(e)) and (e['form'] == '10-Q' or _days(*k) >= 340):
                last[e.get('filed')] = max(last.get(e.get('filed'), ('',)), (k[1], int(e['fy']), e['form']))
    annual = [fy < int(end[:4]) for end, fy, form in last.values() if form == '10-K' and '01-08' <= end[5:] <= '02-29']
    votes = annual + [fy <= int(end[:4]) for end, fy, form in last.values() if form == '10-Q' and '03-15' <= end[5:] <= '12-15']
    return sum(annual) > len(annual) / 2 and sum(votes) >= 0.75 * len(votes)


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
                # Two totals to date, one restated since without a business and the other not (Baxter's September of 2023).
                last = next((d for d in mine if place(d) == at - 1 and 75 <= _days(d, end) <= 125), None)
                if nine is None and last and (fs, end) in original and (fs, last) in original:
                    moved = [abs(mine[d] - original[fs, d]) > 0.05 * abs(original[fs, d]) for d in (end, last)]
                    first, pace = original[fs, end] - original[fs, last], lambda v, whole: abs(v - whole / at) / (abs(whole) / at or 1)
                    if moved[0] != moved[1] and pace(value, ytd) > 0.4 and pace(first, original[fs, end]) < 0.1:
                        value = first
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
    more.pop('plain', None)
    alone, beside = more.pop('only', None) or {}, more.pop('with', None) or {}
    dropped = {t for line, tag in alone.items() for t in (*FLOW_TAGS[line], *(t for k in PARTS if line == 'da' for t in FLOW_TAGS[k])) if t != tag}
    out = {tag: fact for tag, fact in facts.items() if tag not in dropped}
    for tag, entries in more.items():
        units = (facts.get(tag) or {}).get('units') or {}
        instead = {(e['start'], e['end']) for e in entries if e.get('instead')}  # the SEC's file has it wrong, and the entry says why
        filed = [e for e in units.get('USD') or [] if not instead or not isinstance(e, dict) or (e.get('start'), e.get('end')) not in instead]
        known = {(e.get('start'), e.get('end')) for e in filed if isinstance(e, dict) and e.get('form') in FORMS}
        out[tag] = {'units': {**units, 'USD': [*filed, *(e for e in entries if (e['start'], e['end']) not in known)]}}
    for tag, other in beside.items():
        out[tag] = {'units': {'USD': _put_together(facts, tag, other)}}
    return out


def _put_together(facts, tag, other):
    """The entries of a line that its cash flow states in two (Texas Instruments' amortization of acquired intangibles and of
    software), added up: "with" in sec_extra.json says which two. Reports that put both under the first tag count as they are,
    and a period without the first counts only when no longer one has something there."""
    first, second = ({k: e for e in sorted(((facts.get(t) or {}).get('units') or {}).get('USD') or [], key=lambda e: e.get('filed') or '')
                      if (k := _span(e))} for t in (tag, other))
    apart = [k for k, e in first.items() if e['val'] and not (k in second and second[k]['val'] == e['val'])]
    out = []
    for key, e in second.items():
        value = first[key]['val'] if key in first else 0
        if key in first or not any(s <= key[0] and key[1] <= end for s, end in apart):
            out.append({**e, 'val': e['val'] + (0 if value == e['val'] else value)})
    return out + [e for k, e in first.items() if k not in second]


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


def _parts_of_revenue(each, costs, earned, classified):
    """[(place of the tag that isn't the total, place of the one that is)] in each, the revenue by tag, for the contracts
    with customers and "Revenues" of a company that states them more than 1% apart.

    The total is the one that is the costs plus the operating income: Williams's contracts come before what its segments
    sell each other. Without those lines, "Revenues" is the total where it is time and again above and below
    the contracts, since the gains and losses on derivatives move it (Occidental, Vistra); where it is always below, it is
    one part of them (BlackRock's fees), and the larger counts, as before. classified: whether its balance sheet has
    current liabilities; a fund manager's or a landlord's hasn't, and there either tag may be a part (Ares)."""
    out, total, fits = [], FLOW_TAGS['revenue'].index('Revenues'), lambda k, v: abs(costs[k] + earned[k] - v) <= 0.005 * abs(v)
    for contracts in (FLOW_TAGS['revenue'].index(f'RevenueFromContractWithCustomer{x}cludingAssessedTax') for x in ('Ex', 'In')):
        differ = _differ(each[contracts], each[total])
        votes = [sum(fits(k, each[i][k]) for k in differ if k in costs and k in earned) for i in (contracts, total)]
        above = [each[total][k] > each[contracts][k] for k in sorted(_differ(each[contracts], each[total], 0.003), key=lambda k: k[1]) if _days(*k) <= 100]
        swings = sum(a != b for a, b in zip(above, above[1:]))
        if votes[1] > votes[0] or votes[0] == votes[1] and classified and swings >= 4:
            out.append((contracts, total))
        elif votes[0] > votes[1]:
            out.append((total, contracts))
    return out


def _differ(one, other, room=0.01):
    return [k for k in one.keys() & other.keys() if abs(one[k] - other[k]) > room * abs(other[k])]


def _whole_revenue(each, parts):
    """The revenue by tag without what those tags state from the day they part ways with the total until it ends."""
    out = list(each)
    for wrong, right in parts:
        if differ := _differ(each[wrong], each[right]):
            first, last = min(e for _, e in differ), max(e for _, e in each[right])
            out[wrong] = {k: v for k, v in out[wrong].items() if k[1] < first or k[0] > last}
    return out


def _by_quarter(flow, quarters):
    """A flow with those quarters, where it has only the years to date around them (Jacobs' depreciation)."""
    out = dict(flow)
    for s, e in quarters:
        if _days(s, e) <= 100 and (s, e) not in out:
            before = next((v for (b, d), v in flow.items() if 0 <= _days(d, s) <= 5 and (b, e) in flow), None)
            whole = next((flow[b, e] for b, d in flow if 0 <= _days(d, s) <= 5 and (b, e) in flow), None)
            if before is not None:
                out[s, e] = whole - before
    return out


def _both_parts(depreciation, amortization):
    """Depreciation plus amortization by period. Depreciation alone stands for both only when the last full year's
    amortization was small beside it, or the company states none."""
    year = lambda flow: max(((e, v) for (s, e), v in flow.items() if _days(s, e) >= 340), default=(None, 0))[1]
    whole = _by_quarter(depreciation, amortization)
    alone = year(amortization) <= 0.1 * year(depreciation)
    out = {k: v + amortization.get(k, 0) for k, v in whole.items() if k in amortization or alone}
    for s, e in whole.keys() - depreciation.keys():
        # Such a quarter counts where it is nearer to the year's pace than the totals to date less one another are.
        begun, before = next(((b, d) for b, d in depreciation if 0 <= _days(d, s) <= 5 and (b, e) in depreciation), (None, None))
        if (begun, e) in out and (begun, before) in out:
            pace = out[begun, e] * _days(s, e) / _days(begun, e)
            if abs(out[begun, e] - out[begun, before] - pace) <= abs(out[s, e] - pace) + 0.05 * abs(pace):
                del out[s, e]
    return out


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
    if any(v < 0 for v in cash.values()) and any(v > 0 and _days(*k) >= 340 for k, v in cash.items()):
        # Tyson files its months below zero (Ford's amortization, always so, isn't of intangibles), and a note on a part of
        # the line for the year alone, 239 million beside the 268 of its cash flow.
        cash = {k: abs(v) for k, v in cash.items()}
        note = {k: v for k, v in note.items() if _days(*k) < 340 or k not in cash or not any(s == k[0] and (s, e) not in note for s, e in cash)}
    # A note on a part of it (Solstice's, 3 million of the 42 in its cash flow) doesn't count.
    return {**cash, **{k: cash[k] if k in cash and (abs(cash[k] - v) <= 0.05 * abs(v) or v <= 0.5 * cash[k]) else v for k, v in note.items()}}


def _whole_da(each, depreciation, amortization, first_filed=None, latest=None):
    """The D&A tags, each as the whole line or not at all.

    Whatever its name, a tag equal to the depreciation (Marsh's since 2022), or below the year's amortization of
    intangibles (CME, Jacobs), leaves the amortization out and takes it here; below it and not the depreciation alone
    either, the tag holds a part of each and goes. The last full year speaks for the tag, except in a year where it is
    seen to hold both. One of the PARTIAL_DA counts only when nothing else the company filed for a full year differs.

    first_filed, latest: the tags as they were and as they are. A company that starts to state the amortization apart restates
    the year before so (Home Depot in 2024): what it first filed there is the whole line, and so is a quarter of that year
    it says nothing new of."""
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
            was, now = (first_filed[i], latest[i]) if first_filed else (flow, flow)
            split = {k for k in was.keys() & now.keys() & amortization.keys() if amortization[k] > 0.02 * was[k] and near(now[k] + amortization[k], was[k], 0.005)}
            old = lambda p: p in was and near(flow[p], was[p], 0.001) and (p in split or p not in amortization and any(s == p[0] for s, _ in split))
            holds = lambda p: any(s <= p[0] and p[1] <= e for s, e in both) or small and p[1] <= begun[0] or old(p)
            out.append({p: v if holds(p) else v + amortization[p] for p, v in _by_quarter({p: v for p, v in flow.items() if near(v, was.get(p, v), 0.001)}, [p for p in amortization if not holds(p)]).items() | flow.items() if holds(p) or p in amortization})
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
    filed = {original: [_series(facts, (t,), False, original=original) for t in FLOW_TAGS[field]] for original in (False, True)}
    for original in (False, True):
        each = [dict(flow) for flow in filed[original]]
        if field == 'da':
            parts = _series(facts, FLOW_TAGS['depreciation'], False, original=original), _amortization(facts, original)
            each = _whole_da(each, *parts, filed[True], filed[False]) + [_both_parts(*parts), _with_amortization(each[FLOW_TAGS['da'].index(OTHER_DA)], *parts)]
            if original:  # first filed as the whole line and relabelled since (AMD's 2024): the amortization isn't added to it twice
                each[-1] = {k: latest[k] if k in latest and abs(v - parts[1][k] - latest[k]) <= 0.02 * latest[k] else v for k, v in each[-1].items()}
            latest = each[-1]
            if not original:  # the line restated since without a business, and its parts in the notes not (Global Payments' 2024)
                for was, now in zip(filed[True], filed[False]):
                    if not any(_days(*k) < 340 and abs(now[k] - was[k]) > 0.05 * abs(was[k]) for k in now):
                        continue
                    alone = lambda k: any(k in part and abs(now[k] - part[k]) <= 0.02 * abs(part[k]) for part in parts)  # the name given to one of them since
                    each[-2] = {k: now[k] if k in was and k in now and abs(was[k] - v) <= 0.002 * abs(v) and not alone(k) else v for k, v in each[-2].items()}
        if field == 'revenue':  # sales with the taxes on them stand in only where the filing doesn't state them without
            net, taxed = (each[FLOW_TAGS[field].index(f'RevenueFromContractWithCustomer{x}cludingAssessedTax')] for x in ('Ex', 'In'))
            for k in net.keys() & taxed.keys():
                if taxed[k] > 1.01 * net[k]:
                    del taxed[k]
            if not original:
                parts = _parts_of_revenue(each, *(_series(facts, (tag,), False) for tag in ('CostsAndExpenses', 'OperatingIncomeLoss')),
                                          bool(_series(facts, STOCK_TAGS['currentLiabilities'], True)))
            each = _whole_revenue(each, parts)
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
    unknown = {e for tag in FLOW_TAGS[field] for e in (facts.get(tag) or {}).get('unknown') or ()}

    def told(quarters, flow):
        """The quarters without the last ones that no basis gives (see _one_basis), unless the filing states one by itself."""
        return {e: v for e, v in quarters.items() if e not in unknown or any(d == e and _days(s, d) <= 100 for s, d in flow)}

    for flow, first in zip(*versions):
        sums = _yearly_sums(flow, first, beside)
        if field in ONLY_GROW:  # twelve months below the year to date, in this tag or one before it, miss part of the line
            for (s, e), v in flow.items():
                if _days(s, e) < 340:
                    spent[e] = max(spent.get(e, v), v)
            short = {e: math.nan for e, v in sums.items() if v < 0.99 * spent.get(e, v)}
            refused |= short
            sums = {e: v for e, v in sums.items() if e not in short}
        found.append((told(_quarters(flow, years, first), flow), told(_quarters(flow, years, first, skipped=True), flow), {e: v for (s, e), v in flow.items() if e in ends and _days(s, e) >= 340}, sums))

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
    if widest:
        # A tag that covered only part of the line in the last full year covers only part of it since, unless it has the
        # whole of the year that the date is in (American Express's total revenue, first tagged in 2024).
        def whole(year, values):
            covers = lambda d: d is None or year.get(d) is not None and year[d] >= 0.8 * full[d]
            last, own = lambda e: max((d for d in full if d <= e), default=None), lambda e: min((d for d in full if e <= d and _days(e, d) < 360), default='')
            return {e: v for e, v in values.items() if not v < 0 and (covers(last(e)) or own(e) and covers(own(e)) and v <= year[own(e)] <= 100 * full.get(last(e), math.inf))}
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


def _pairs(facts, field, annual):
    """{end: [(filed, figure, the same report's figure for a year before)]} of a line by year or by quarter, oldest report
    first. A last quarter comes from the same two reports in both years, the year's and the nine months'."""
    out = {}
    for tag in FLOW_TAGS[field]:
        reports = {}
        fact = facts.get(tag) or {}
        for e in fact.get('every') or (fact.get('units') or {}).get('USD') or []:
            if (key := _span(e)) and not e.get('moved'):
                reports.setdefault(e.get('filed') or '', {})[key] = float(e['val'])
        full, months = [], {}
        for filed, values in reports.items():
            by_end = {}
            for s, e in values:
                by_end.setdefault(e[:4], []).append((s, e))
            for (s, e), v in values.items():
                days = _days(s, e)
                quarter, year = days <= 100, days >= 340
                if not (quarter and not annual or year or not annual and 240 <= days <= 300):
                    continue
                before = next((values[k] for y in (int(e[:4]) - 1, int(e[:4])) for k in by_end.get(str(y), ())
                               if 355 <= _days(k[1], e) <= 375 and abs(_days(*k) - days) <= 8), None)
                if before is None:
                    continue
                if quarter or year and annual:
                    out.setdefault(e, []).append((filed, v, before))
                elif year:
                    full.append((s, e, filed, v, before))
                else:
                    months.setdefault(s, []).append((filed, v, before))
        for s, e, filed, v, before in full:
            out.setdefault(e, []).extend((max(filed, f), v - nine, before - nine_before) for f, nine, nine_before in months.get(s, ()))
    return {e: sorted(found) for e, found in out.items()}


def _year_ago(shown, pairs):
    """{end: figure or None} where the figure shown for a year before is on another basis than the one shown for the date:
    what the report behind the latter gives for that year before, or None when no report gives both, so they don't compare.

    A report restates the year before its own and nothing older. That year's row then moves to the new basis, and the one
    it is compared with doesn't (Honeywell's third quarter of 2025, restated in 2026 without its aerospace business)."""
    apart = lambda a, b: abs(a - b) > BREAK * max(abs(a), abs(b))
    out = {}
    for end, v in shown.items():
        ago = next((u for d, u in shown.items() if 355 <= _days(d, end) <= 375), None)
        if v is None or ago is None or not pairs.get(end):
            continue
        own = [before for _, a, before in pairs[end] if abs(a - v) <= 0.002 * abs(v)]
        if own and all(apart(before, ago) for before in own):
            out[end] = own[-1]
        elif not own and any(not apart(before, ago) for _, _, before in pairs[end]) and all(apart(a, v) for _, a, _ in pairs[end]):
            out[end] = None  # the one shown for the year before was filed beside another figure for this date
    return out


def _restated(facts, values, ends, annual):
    """({end: the year before to compare with}, {end: how many changes of basis lie between it and the first date a whole
    number of years before}). Each has the revenue, the EBITDA and the net income: the figure shown when it compares."""
    shown = {k: {e: values[k].get(e) for e in ends} for k in ('revenue', 'ebit', 'netIncome')}
    pairs = {k: _pairs(facts, k, annual) for k in shown}
    moved = {k: _year_ago(shown[k], pairs[k]) for k in shown}
    if not annual:  # the last quarter of a year put on a new basis, whose year before has its months on the old one
        for k in shown:
            for end in {e for tag in FLOW_TAGS[k] for e in (facts.get(tag) or {}).get('rebased') or () if e in ends}:
                moved[k].setdefault(end, None)
    out, breaks = {}, {}
    for end in ends:
        ago = next((d for d in ends if 355 <= _days(d, end) <= 375), None)
        breaks[end] = breaks.get(ago, 0) + (end in moved['revenue'])
        if ago is None or not any(end in found for found in moved.values()):
            continue
        at = lambda k: moved[k][end] if end in moved[k] else shown[k][ago]
        ebit, da = at('ebit'), values['da'].get(ago)
        if end in moved['revenue'] and not pairs['ebit'].get(end):
            ebit = None  # nothing says which basis it is on
        out[end] = {'revenue': at('revenue'), 'ebitda': ebit + da if ebit is not None and da is not None else None, 'netIncome': at('netIncome')}
    return out, breaks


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

    A quarter's row also carries 'ttm', the twelve months ending there as the filings give them (see _twelve). 'yearAgo' is
    the year before on the basis of the row, where the row of that year has another; a None in it says that the two don't
    compare. 'scope' says the same over any number of years: rows with different ones don't compare."""
    cik = company_financials._KNOWN_CIKS.get(symbol) or company_financials._ticker_index().get(symbol.replace('.', '-'))
    if not cik:
        return []
    taxonomies = _facts(cik)
    facts = _filed(_with_extra(cik, taxonomies.get('us-gaap') or {}))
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
    # The twelve months that bridge a change of fiscal year overlap the last one on the old calendar, and both count.
    bridges = {e['end'] for k in ('operatingCash', 'netIncome', 'revenue') for tag in FLOW_TAGS[k]
               for e in ((facts.get(tag) or {}).get('units') or {}).get('USD') or [] if isinstance(e, dict) and e.get('moved')}
    bridges -= {e['end'] for k in ('operatingCash', 'netIncome', 'revenue') for tag in FLOW_TAGS[k]
                for e in ((facts.get(tag) or {}).get('units') or {}).get('USD') or [] if _span(e) and _days(*_span(e)) >= 340 and not e.get('moved')}
    # Some also file any twelve months (Amazon's cash flows, Southwest Gas): of two that overlap, the one closing at
    # the company's usual time of the year is the fiscal year.
    usual = lambda e: sum(abs((_days(e, d) + 182) % 365.25 - 182) <= 10 for d in closings)
    closing = {e: usual(e) for e in starts}
    starts = {e: s for e, s in starts.items() if e in bridges or not any(e != d and abs(_days(e, d)) < 300 and closing[d] > closing[e] for d in starts)}
    years = sorted((s, e) for e, s in starts.items())
    under_way = []
    if years and period != 'annual':
        # The fiscal year under way has no annual total yet; its quarters still count, from its own start, the day
        # after the last full year ends.
        last = date.fromisoformat(years[-1][1])
        under_way = [((last + timedelta(days=1)).isoformat(), (last + timedelta(days=371)).isoformat())]
    read = {k: _flow(facts, k, years + under_way) for k in FLOW_TAGS if k not in PARTS}
    _add_up(read, facts, years)
    _before_taxes(read, max((e['end'] for tag in facts if tag.startswith(MINORITY) for e in ((facts[tag].get('units') or {}).get('USD') or [])
                             if isinstance(e, dict) and e.get('end') and e.get('val')), default=''),
                  bool((_extra().get(str(cik)) or {}).get('plain')))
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
        ends = [e for e in _distinct([e for _, e in years], values, series('Assets')) if e not in bridges][-YEARS - 1:]
        for s, e in years:
            for k in EPS_TAGS:
                ratios[k, e] = eps[k].get((s, e))
        yearly = {}
    else:
        values = {k: quarters for k, (quarters, _, _, _) in read.items()}
        # Each quarter's place in its fiscal year, named for the year the fiscal year ends in, as the SEC filings do.
        before = _named_before(taxonomies.get('us-gaap') or {})
        named = [(fs, fe, _fiscal_name(fe, before)) for fs, fe in years]
        if under_way:
            named.append((*under_way[0], named[-1][2] + 1))
        # Earnings per share don't add up across quarters, so only a quarter's own figure counts; a fourth quarter,
        # filed only inside the annual report, takes its full year's ratio of diluted to basic.
        ratios = {(k, e): v for k in EPS_TAGS for (s, e), v in eps[k].items() if 80 <= _days(s, e) <= 100}
        yearly = {e: dilution(eps['epsBasic'].get((s, e)), eps['epsDiluted'].get((s, e))) for s, e in years}
        # Seven years of quarters: the multiples' history and five-year growth need them; the table shows the last twelve.
        ends = _distinct(set().union(*values.values()), values, series('Assets'), quarters=True)[-QUARTERS:]
    compared, breaks = _restated(facts, values, ends, period == 'annual')
    out = []
    for end in ends:
        at = lambda *tags: next((v for tag in tags if (v := series(tag).get(end)) is not None), None)
        year_end = max((e for _, e in years if e <= end), default=end)
        most = lambda kind: max((v for d, v in kind.items() if year_end <= d <= end), default=0)
        row = {'end': date.fromisoformat(end), **_lines({k: v.get(end) for k, v in values.items()}), 'scope': (read['revenue'][3].get(end), breaks[end])}
        if end in compared:
            row['yearAgo'] = compared[end]
        if period != 'annual':
            # A line left out here is one the filings don't add up for: the four quarters may. None is one nothing can.
            row['ttm'] = {k: None if math.isnan(v) else v for k, v in _lines({k: twelve.get(end) for k, (_, _, twelve, _) in read.items()}).items() if v is not None}
            if 'da' in row['ttm'] and row['ttm']['da'] is None and (ebit := row['ttm'].get('ebit')) and not math.isnan(whole_da.get(end, math.nan)):
                row['ttm']['ebitda'] = ebit + whole_da[end]
            # Around a change of fiscal year two of them hold the date: it closes a quarter in one. Otherwise the first does.
            place = lambda fs: _days(fs, end) / 91.3
            fiscal = min(((name, max(1, min(4, round(place(fs)))), abs(place(fs) - round(place(fs)))) for fs, fe, name in named if fs < end <= fe), key=lambda x: x[2] if bridges else 0, default=None)
            if fiscal:
                row['fiscalYear'], row['fiscalQuarter'] = fiscal[:2]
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


def _add_up(read, facts, years):
    """The quarters of a year on the basis of its latest total, in place, where the revenue's add up and a line's don't.

    A report restates its own quarter and months of a year before, not that year's first or last quarter (Kimberly-Clark's
    2024 without its tissue business): these are then the restated half less the second quarter, and the year less the
    restated nine months. They count when the nine months are the three quarters. A last quarter worked out here that
    still leaves the sum off the year is on neither basis, and has no figure."""
    revenue, sales, _, _ = read['revenue']
    ends = {}
    for fs, fe in years:
        mine = sorted(e for e in revenue if fs < e <= fe)
        if len(mine) == 4 and mine[-1] == fe and sales.get(fe):  # News Corp's fiscal 2024 without Foxtel: its first quarter is the half less the second
            for flow in (_series(facts, (tag,), False) for tag in FLOW_TAGS['revenue']):
                own = {e: v for (s, e), v in flow.items() if _days(s, e) <= 100}
                year, nine, half = (flow.get((fs, e)) for e in (fe, mine[2], mine[1]))
                if None in (year, nine, half, own.get(mine[1]), own.get(mine[2])) or year != sales[fe] or abs(half + own[mine[2]] - nine) > 0.001 * year:
                    continue
                whole = {mine[0]: half - own[mine[1]], mine[1]: own[mine[1]], mine[2]: own[mine[2]], mine[3]: year - nine}
                if all(abs(whole[e] - revenue[e]) <= 0.001 * year for e in mine[1:]) and 0 < whole[mine[0]] < 0.97 * revenue[mine[0]]:
                    revenue.update(whole)
                break
        if len(mine) == 4 and mine[-1] == fe and sales.get(fe) and all(revenue[e] is not None and not math.isnan(revenue[e]) for e in mine) \
                and abs(sum(revenue[e] for e in mine) - sales[fe]) <= 0.005 * abs(sales[fe]):
            ends[fs, fe] = mine
    moved_sales = {end for tag in FLOW_TAGS['revenue'] for end in (facts.get(tag) or {}).get('rebased') or ()}
    def new_before(fs):
        """Whether the year before was restated in its revenue or its profit."""
        for tag in (*FLOW_TAGS['revenue'], *FLOW_TAGS['ebit'], *FLOW_TAGS['pretax'], *FLOW_TAGS['netIncome'][:1]):
            now, was = (_series(facts, (tag,), False, original=original) for original in (False, True))
            if any(_days(*k) >= 340 and 0 <= _days(k[1], fs) <= 8 and abs(now[k] - was[k]) > 0.002 * abs(was[k]) for k in now):
                return True
        return False
    for field in ('ebit', 'pretax', 'between', 'da', 'interestExpense', 'netInterest', 'taxes'):
        quarters, full = read[field][:2]
        fresh = {}

        def restated_by(key, day):
            """Whether what was last filed for a period, or for the revenue or the profit of its last quarter, is on another
            basis than before and was so already in a report of that day."""
            for tag in {*FLOW_TAGS['pretax' if field == 'between' else field], *FLOW_TAGS['revenue'], *FLOW_TAGS['ebit'], *FLOW_TAGS['pretax']}:
                found = [e for e in ((facts.get(tag) or {}).get('units') or {}).get('USD') or []
                         if (k := _span(e)) and k[1] == key[1] and (k == key or _days(*k) <= 100)]
                for period in {_span(e) for e in found}:
                    mine = sorted((e for e in found if _span(e) == period), key=lambda e: e.get('filed') or '')
                    new = lambda e: abs(e['val'] - mine[-1]['val']) <= 0.002 * abs(mine[-1]['val'])
                    if not new(mine[0]) and any((e.get('filed') or '') <= day and new(e) for e in mine):
                        return True
            return False
        size = lambda fe: abs(full[fe]) if field != 'between' else max(abs(full[fe]), abs(read['ebit'][1].get(fe) or 0))
        filed = {tag: {} for tag in FLOW_TAGS[field]}
        flows = [(_series(facts, (tag,), False, dates=filed[tag]), _series(facts, (tag,), False, original=True), filed[tag]) for tag in FLOW_TAGS[field]]
        for (fs, fe), (first, second, third, last) in ends.items():
            if full.get(fe) is None or math.isnan(full[fe]):
                continue
            shown = [quarters.get(e) for e in (first, second, third, last)]
            if any(v is None or math.isnan(v) for v in shown) or abs(sum(shown) - full[fe]) <= 0.02 * max(size(fe), *map(abs, shown)):
                continue
            off = lambda whole: abs(sum(shown) - whole) > 0.02 * max(size(fe), *map(abs, shown))
            # The same business on two bases, and not a wrong figure put right (Parsons' 2024) or a D&A that holds one sold since.
            alike = lambda year: abs(year - full[fe]) <= max((0.25 if field == 'da' else 0.3) * max(size(fe), abs(year)), 0 if field == 'da' else 0.01 * abs(sales[fe]))
            if any(year is not None and alike(year) and not off(year) for _, first_filed, _ in flows for year in (first_filed.get((fs, fe)),)):
                continue  # all four as first filed, and only the year has been restated since (Cleveland-Cliffs' 2023)
            for flow, first_filed, dates in flows:
                own = lambda e: next((v for (s, d), v in flow.items() if d == e and _days(s, d) <= 100 and s > fs or d == e == first and s == fs), None)
                year, nine, half = flow.get((fs, fe)), flow.get((fs, third)), flow.get((fs, second))
                if field == 'da' and own(third) is None and None not in (half, nine, own(first)):  # a cash flow, stated only to date
                    own = {first: own(first), second: half - own(first), third: nine - half}.get
                if None in (year, nine, own(second), own(third)) or abs(year - full[fe]) > 0.001 * size(fe):
                    continue
                moved = lambda k: abs(flow[k] - first_filed[k]) > 0.002 * abs(first_filed[k])
                if moved((fs, fe)) and not moved((fs, third)) and alike(first_filed[fs, fe]):
                    continue  # the year on one basis and its nine months on another
                # The other way round, the year was on the new basis from the start when a later report leaves it as it was, when
                # its own restated its months or the year before (Alnylam's 2025, Tesla's 2024), or when the revenue was put on
                # one; not when only the months were (CBRE's 2025), as their depreciation shows.
                if (fs, third) in first_filed and moved((fs, third)) and not moved((fs, fe)) and dates[fs, fe] < dates[fs, third]:
                    fresh.setdefault(fs, fe in moved_sales or new_before(fs))
                    if field == 'da':
                        fresh[fs] = fe in moved_sales
                if moved((fs, third)) and not moved((fs, fe)) and dates[fs, fe] < dates[fs, third] and not fresh[fs] \
                        and not restated_by((fs, third), dates[fs, fe]) and not any(moved(k) for k in flow if _days(*k) >= 340 and 0 <= _days(k[1], fs) <= 8) \
                        and not (field == 'da' and year - nine <= 1.5 * max(own(second), own(third))):
                    continue
                opening = next((v for v in (own(first), half - own(second) if half is not None else None) if v is not None and abs(v + own(second) + own(third) - nine) <= 0.003 * size(fe)), None)
                closing = [opening, own(second), own(third), year - nine]
                if field == 'da' and opening is not None and not 0 < max(closing) <= 2.5 * min(closing):
                    continue  # the year holds an amortization that its months leave out (IDEX's 2022)
                if opening is not None:
                    quarters.update({first: opening, second: own(second), third: own(third), last: year - nine})
                    break
            else:
                if not fresh.get(fs) and any(None not in (a := first_filed.get((fs, fe)), b := first_filed.get((fs, third))) and alike(a) and abs(a - b - shown[3]) <= 0.002 * size(fe)
                                                                  for _, first_filed, _ in flows) and field != 'da':
                    continue  # the year less its nine months, both as first filed (Eastman's taxes of 2025)
                if field in ('da', 'interestExpense') and 0 < max(shown) <= 2.5 * min(shown) \
                        and (abs(sum(shown) - full[fe]) <= 0.25 * size(fe) or not any((fs, fe) in flow and abs(flow[fs, fe] - first_filed[fs, fe]) > 0.05 * abs(flow[fs, fe]) for flow, first_filed, _ in flows)):
                    continue  # the year's note counts a little more or less than the quarters' cash flows, which agree (Apple, Lowe's)
                if field == 'da' and abs(sum(shown) - full[fe]) > 0.2 * size(fe):  # the cash flows of its months hold the business sold
                    for e in (first, second, third, last):
                        del quarters[e]
                elif not any(e == last and _days(s, e) <= 100 for flow, _, _ in flows for s, e in flow):
                    del quarters[last]
    for (fs, fe), mine in ends.items():  # Global Payments' 2025: the year on the new basis, less its nine months on it too
        for tag in FLOW_TAGS['revenue']:
            flow, first_filed = (_series(facts, (tag,), False, original=original) for original in (False, True))
            year, nine = flow.get((fs, fe)), flow.get((fs, mine[2]))
            if None not in (year, nine) and year == sales[fe] == first_filed[fs, fe] and nine != first_filed[fs, mine[2]] \
                    and any(_days(*k) >= 340 and 0 <= _days(k[1], fs) <= 8 and abs(flow[k] - first_filed[k]) > 0.002 * first_filed[k] for k in flow) \
                    and abs(sum(revenue[e] for e in mine[:3]) - nine) <= 0.001 * year and abs(sum(revenue[e] for e in mine) - year) > 0.002 * year:
                revenue[fe] = year - nine
    da = read['da'][0]
    for mine in ends.values():  # a last quarter below zero: the year has left out a business its months still hold (Teleflex's 2024)
        if any((da.get(e) or 0) < 0 for e in mine):
            for e in mine:
                da.pop(e, None)


def _before_taxes(read, minority, plain=False):
    """The income before taxes where no filing tags it: the net income plus the taxes, in place; it leaves the lines it uses.

    What companies put between the two differs (their part in other companies' profit, a business sold), so the way that
    gives every income before taxes the company did state, or its home and foreign parts added up, is the one used. A
    company with none to check against needs neither line nor, with other owners in its subsidiaries, a net income of its own
    alone. And the filed "other income", alone or less the interest, has to agree, or something else stands between them
    (Amazon's part in Rivian, TTM's sold business). minority: the last date it had such
    owners. plain: sec_extra.json says that its statement has nothing between the two (Eversource)."""
    profit, apart, home, abroad = (read.pop(k) for k in ('profit', 'equityMethod', 'domestic', 'foreign'))
    pretax, own, taxes, sold = (read[k] for k in ('pretax', 'netIncome', 'taxes', 'discontinued'))
    known = lambda values, e: values.get(e) is not None and not math.isnan(values[e])
    or_none = lambda values, e: values[e] if known(values, e) else 0

    def whole(i, e):
        if known(profit[i], e):
            return profit[i][e]
        return own[i][e] if known(own[i], e) and e > minority else None

    ways = [lambda i, e: or_none(sold[i], e) + or_none(apart[i], e), lambda i, e: or_none(sold[i], e)]
    for e in home[1]:
        if known(home[1], e) and known(abroad[1], e):
            pretax[1].setdefault(e, home[1][e] + abroad[1][e])
    checks = [(i, e) for i in (0, 1) for e in pretax[i] if known(pretax[i], e) and known(taxes[i], e) and whole(i, e) is not None]
    right = lambda way: all(abs(whole(i, e) + taxes[i][e] - way(i, e) - pretax[i][e]) <= 0.005 * max(abs(pretax[i][e]), abs(or_none(read['ebit'][i], e))) for i, e in checks)
    other, spent, net, ebit = (read[k] for k in ('financialResult', 'interestExpense', 'netInterest', 'ebit'))
    if plain:
        way = ways[1]
    elif checks:
        way = next((w for w in ways if right(w)), None)
    elif any(apart[i] or any(sold[i].values()) for i in range(3)):
        # Eversource: the operating income, the "other income" and the interest say which.
        dates = [(i, e) for i in (0, 1) for e in taxes[i] if known(taxes[i], e) and whole(i, e) is not None and known(ebit[i], e) and known(other[i], e) and known(spent[i], e)]
        fits = lambda way: all(abs(whole(i, e) + taxes[i][e] - way(i, e) - ebit[i][e] - other[i][e] + abs(spent[i][e])) <= 0.01 * abs(ebit[i][e]) for i, e in dates)
        way = next((w for w in ways if len(dates) >= 4 and fits(w)), None)
    else:
        way = ways[1]
    if not way:
        return

    def agrees(i, e, value):
        if plain:
            return True
        if not known(ebit[i], e):
            return bool(checks)
        if not known(other[i], e):
            return True
        beside = (0, -abs(or_none(spent[i], e)), or_none(net[i], e))  # some file an expense with no minus sign
        return any(abs(value - ebit[i][e] - o - b) <= 0.01 * max(abs(value), abs(ebit[i][e])) for b in beside for o in (other[i][e], -other[i][e]))

    for i in range(3):
        for e in taxes[i]:
            if not known(pretax[i], e) and known(taxes[i], e) and whole(i, e) is not None:
                value = whole(i, e) + taxes[i][e] - way(i, e)
                if agrees(i, e, value):
                    pretax[i][e] = value


def _derived(read, classified, interest_in_other):
    """Fill the operating income and the financial result from the income before taxes, in place; it leaves read.

    The financial result is what stands between the operating income and the income before taxes, so that the lines add up.
    The filed "other income" is that for most companies, and leaves the interest out for the rest (Walmart, Netflix, Comcast):
    it stands in for a period without the income before taxes only when the two agree where both are known.

    A company that has stated no operating income for a year (Nike, J&J, Merck) gets its earnings before interest and taxes: the
    income before taxes plus the interest. classified: whether its balance sheet has current liabilities; one without is
    a lender's or a lessor's (Deere, banks), for whom interest is a cost of the business."""
    pretax, net, spent, other, ebit, between = (read[k] for k in ('pretax', 'netInterest', 'interestExpense', 'financialResult', 'ebit', 'between'))
    del read['pretax'], read['netInterest'], read['between']
    known = lambda values, e: values.get(e) is not None and not math.isnan(values[e])
    close = lambda a, b, size: abs(a - b) <= 0.01 * max(abs(a), abs(b), abs(size))
    last = max((e for i in (0, 1) for e in pretax[i] if known(pretax[i], e)), default=None)
    since = (date.fromisoformat(last) - timedelta(days=360)).isoformat() if last else ''
    covers = lambda flow: sum(known(flow[i], e) and known(pretax[i], e) for i in (0, 1) for e in flow[i])
    gross = covers(spent) >= covers(net)
    both = [abs(spent[i][e] + net[i][e]) <= 0.01 * abs(net[i][e]) for i in (0, 1) for e in net[i] if known(net[i], e) and known(spent[i], e)]
    alike = bool(both) and all(both)  # then one stands in for the other where it is missing
    if last and classified and not any(known(ebit[i], e) for i in (0, 1) for e in ebit[i] if e > since):
        for i in range(3):
            between[i].clear()
            ebit[i].clear()  # one meaning for the whole series, for who stopped stating it too (TJX, Eaton)
            for e in pretax[i]:
                if not known(pretax[i], e):
                    continue
                if interest_in_other:
                    interest = -other[i][e] if known(other[i], e) else None
                elif gross:  # one meaning for the whole series: the expense, or the net for who states only that
                    interest = spent[i][e] if known(spent[i], e) else -net[i][e] if alike and known(net[i], e) else None
                else:
                    interest = -net[i][e] if known(net[i], e) else spent[i][e] if alike and known(spent[i], e) else None
                if interest is not None:
                    ebit[i][e] = pretax[i][e] + interest
    whole = [close(pretax[i][e] - ebit[i][e], other[i][e], ebit[i][e]) for i in (1, 0) for e in sorted(other[i], reverse=True)
             if known(other[i], e) and known(pretax[i], e) and known(ebit[i], e)]
    for i in range(3):
        for e in {*other[i], *pretax[i], *between[i]}:
            if known(between[i], e) and known(ebit[i], e):
                other[i][e] = between[i][e]
            elif known(pretax[i], e) and known(ebit[i], e):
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
