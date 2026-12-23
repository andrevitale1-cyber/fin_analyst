import requests
import pytest
from datetime import date, timedelta

import asset_market
import sec_statements


def entry(start, end, val, form='10-Q', filed='2026-01-01'):
    return {'start': start, 'end': end, 'val': val, 'form': form, 'filed': filed}


def test_quarters_from_year_to_date_cash_flows_and_a_derived_fourth_quarter(monkeypatch):
    facts = {
        'Revenues': {'units': {'USD': [entry('2025-01-01', '2025-03-31', 100), entry('2025-04-01', '2025-06-30', 110),
                                       entry('2025-07-01', '2025-09-30', 120), entry('2025-01-01', '2025-12-31', 460, '10-K')]}},
        'NetCashProvidedByUsedInOperatingActivities': {'units': {'USD': [entry('2025-01-01', '2025-03-31', 10), entry('2025-01-01', '2025-06-30', 25),
                                                                         entry('2025-01-01', '2025-09-30', 45), entry('2025-01-01', '2025-12-31', 70, '10-K')]}},
        'PaymentsToAcquirePropertyPlantAndEquipment': {'units': {'USD': [entry('2025-01-01', '2025-12-31', 20, '10-K')]}},
        'StockholdersEquity': {'units': {'USD': [{'end': '2025-12-31', 'val': 500, 'form': '10-K', 'filed': '2026-01-01'}]}},
    }
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts, 'dei': {'EntityCommonStockSharesOutstanding': {'units': {'shares': [
        {'end': '2026-01-20', 'val': 7, 'filed': '2026-01-25'}, {'end': '2026-01-20', 'val': 3, 'filed': '2026-01-25'}]}}}})
    monkeypatch.setattr(sec_statements.company_financials, '_ticker_index', lambda: {'ABC': 1})
    quarters = sec_statements.rows('ABC', 'quarterly')
    assert [r['revenue'] for r in quarters] == [100, 110, 120, 130]
    assert [r['operatingCash'] for r in quarters] == [10, 15, 20, 25]
    years = sec_statements.rows('ABC', 'annual')
    assert years == [{**years[0], 'end': date(2025, 12, 31)}] and years[0]['revenue'] == 460 and years[0]['freeCash'] == 50 and years[0]['equity'] == 500 and years[0]['shares'] == 10


def test_a_year_with_only_its_annual_total_is_not_booked_as_a_quarter():
    flow = {('2024-01-01', '2024-12-31'): 400.0, ('2025-01-01', '2025-03-31'): 100.0, ('2025-01-01', '2025-12-31'): 460.0}
    years = [('2024-01-01', '2024-12-31'), ('2025-01-01', '2025-12-31')]
    assert sec_statements._quarters(flow, years) == {'2025-03-31': 100.0}


def test_later_tags_fill_the_periods_the_first_tag_lacks():
    facts = {'RevenueFromContractWithCustomerExcludingAssessedTax': {'units': {'USD': [entry('2025-01-01', '2025-03-31', 100)]}},
             'Revenues': {'units': {'USD': [entry('2025-01-01', '2025-03-31', 99), entry('2025-04-01', '2025-06-30', 110)]}}}
    assert sec_statements._series(facts, sec_statements.FLOW_TAGS['revenue'], False) == {
        ('2025-01-01', '2025-03-31'): 100.0, ('2025-04-01', '2025-06-30'): 110.0}


def test_debt_counts_short_term_borrowings_and_total_long_term_debt():
    assert debt(LongTermDebtCurrent=10, ShortTermBorrowings=5, LongTermDebtNoncurrent=100) == 115
    assert debt(ShortTermBorrowings=5, LongTermDebt=120) == 125
    assert debt(LongTermDebtNoncurrent=100, DebtCurrent=30, LongTermDebtCurrent=10, ShortTermBorrowings=20) == 130  # DebtCurrent holds both


def debt(owed=None, lately=None, signs=0, interest=0, bank=False, repaid=None, **lines):
    lines = {'Assets': 1000, 'Liabilities': 400, **lines}
    largest = max((v for k, v in lines.items() if sec_statements.OWED.search(k)), default=0) if owed is None else owed
    series = lambda tag: {'2025-12-31': lines[tag]} if tag in lines else {}
    return sec_statements._debt(series, '2025-12-31', '2025-12-31', (largest or None, lately if lately is not None else largest, signs), interest, bank, repaid)[0]


def test_no_debt_only_with_evidence():
    assert debt() == 0  # the balance sheet is there and nothing says money is owed
    assert debt(Assets=0) is None  # no balance sheet
    assert debt(lately=300) is None  # owed a quarter ago under a line of its own, and nothing says it was paid
    assert debt(signs=200) is None  # a fair value of debt, or money borrowed this year
    assert debt(interest=2e6) is None  # interest paid
    assert debt(interest=2e6, repaid=20e6) == 0  # that of a debt repaid in the year, which the filing now states as zero
    assert debt(interest=2e6, repaid=1e6) is None  # too much for it
    assert debt(interest=2e6, repaid=0, Assets=2e9) == 0  # the fees of an unused credit line (Palantir)
    assert debt(interest=2e6, repaid=20e6, LiabilitiesSubjectToCompromise=300) is None  # in bankruptcy, the debt is there (PG&E)


def company(monkeypatch, flows, stocks, symbol='X'):
    year = ('2025-01-01', '2025-12-31')
    facts = {tag: {'units': {'USD': [entry(*year, v, '10-K')] if not isinstance(v, list) else [entry(*x) for x in v]}} for tag, v in flows.items()}
    facts |= {tag: {'units': {'USD': [{'end': e, 'val': v, 'form': '10-Q', 'filed': e} for e, v in v.items()]}} for tag, v in stocks.items()}
    monkeypatch.setattr(sec_statements.company_financials, '_KNOWN_CIKS', {symbol: 1})
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts, 'dei': {}})
    return sec_statements.rows(symbol, 'annual')[-1]


def test_a_filed_zero_counts_only_for_the_debt_due_after_a_year(monkeypatch):
    balance = {'Assets': {'2025-12-31': 11e9}, 'Liabilities': {'2025-12-31': 6e9}}
    flows = {'NetIncomeLoss': 5e8, 'InterestExpense': 27e6}
    paid = {**balance, 'LongTermDebtNoncurrent': {'2025-03-31': 1e9, '2025-09-30': 0}}
    assert company(monkeypatch, flows, paid)['debt'] == 0
    # ServiceNow in 2022: nothing due within the year, and the notes under a tag it stopped using.
    short = {**balance, 'LongTermDebtNoncurrent': {'2024-09-30': 1484e6}, 'LongTermDebtCurrent': {'2025-12-31': 0}}
    assert company(monkeypatch, flows, short)['debt'] is None


def test_cash_and_leases_come_whole_from_the_quarters_balance(monkeypatch):
    # Cava: its short-term investments under the debt securities' own tag, its leases as two parts.
    row = company(monkeypatch, {'NetIncomeLoss': 60}, {
        'Assets': {'2025-12-31': 1500}, 'Liabilities': {'2025-12-31': 600}, 'CashAndCashEquivalentsAtCarryingValue': {'2025-12-31': 298},
        'DebtSecuritiesAvailableForSaleExcludingAccruedInterestCurrent': {'2025-12-31': 130},
        'OperatingLeaseLiabilityCurrent': {'2025-12-31': 37}, 'OperatingLeaseLiabilityNoncurrent': {'2025-12-31': 500}})
    assert row['cash'] == 428 and row['debt'] == 0 and row['debtWithLeases'] == 537


def test_part_of_the_debt_is_not_the_debt():
    assert debt(LongTermDebtCurrent=20, owed=300) is None  # only the part due within a year, beside a larger line
    assert debt(ConvertibleDebtNoncurrent=250) == 250
    assert debt(LongTermDebtNoncurrent=100, LongTermDebtCurrent=10, DebtLongtermAndShorttermCombinedAmount=300) == 300


def test_leases_stay_out_of_a_line_that_mixes_them():
    assert debt(LongTermDebtAndCapitalLeaseObligations=100, LongTermDebtAndCapitalLeaseObligationsCurrent=10, FinanceLeaseLiabilityNoncurrent=40, FinanceLeaseLiabilityCurrent=4) == 66


def test_one_line_under_two_names_counts_once():
    # IBM states its short-term debt both ways; the finance leases don't come off only one of them.
    ibm = dict(LongTermDebtAndCapitalLeaseObligations=570, LongTermDebtAndCapitalLeaseObligationsCurrent=68, ShortTermBorrowings=68, FinanceLeaseLiabilityCurrent=2)
    assert debt(**ibm) == 638


def test_a_total_smaller_than_the_convertibles_beside_it_is_not_the_debt():
    # Supermicro: the "long-term debt" is its loans alone.
    assert debt(LongTermDebt=40, ConvertibleLongTermNotesPayable=47) is None
    assert debt(LongTermDebt=50, ConvertibleLongTermNotesPayable=47) == 50


def test_a_banks_interest_is_its_deposits_too():
    lines = dict(LongTermDebt=100, ShortTermBorrowings=20)
    assert debt(interest=60, **lines) is None  # more interest than that debt bears: some of it is missing
    assert debt(interest=60, bank=True, **lines) == 120
    assert debt(interest=60, bank=True, LongTermDebt=100) is None  # nothing says the short-term part isn't missing
    assert debt(interest=60, bank=True, DebtLongtermAndShorttermCombinedAmount=130) == 130
    assert debt(interest=2e6, bank=True) is None  # and never zero


def flow(field, **tags):
    facts = {tag: {'units': {'USD': [entry(s, e, v) for s, e, v in spans]}} for tag, spans in tags.items()}
    return sec_statements._flow(facts, field, [('2025-01-01', '2025-12-31'), ('2026-01-01', '2026-12-31')])[2].get('2026-09-30')


def test_twelve_months_are_never_below_the_year_to_date():
    year, before, now = ('2025-01-01', '2025-12-31'), ('2025-01-01', '2025-09-30'), ('2026-01-01', '2026-09-30')
    # Devon: a full year filed below its own nine months; the next tag states it right.
    assert flow('dividends', PaymentsOfDividends=[(*year, 319), (*before, 470), (*now, 887)],
                PaymentsOfOrdinaryDividends=[(*year, 619), (*before, 470), (*now, 887)]) == 1036
    # Fortinet: this year the second tag covers only part of the purchases.
    assert flow('capex', PaymentsToAcquirePropertyPlantAndEquipment=[(*before, 322), (*now, 213)],
                PaymentsToAcquireProductiveAssets=[(*year, 365), (*before, 322), (*now, 96)]) == 365 + 213 - 322
    alone = flow('capex', PaymentsToAcquirePropertyPlantAndEquipment=[(*year, 24), (*before, 35), (*now, 29)])
    assert alone != alone  # nothing else to go by: not a number, which the four quarters don't replace
    assert flow('operatingCash', NetCashProvidedByUsedInOperatingActivities=[(*year, 24), (*before, 35), (*now, 29)]) == 18


def test_amortization_adds_to_an_other_depreciation_that_leaves_it_out():
    year, before, now = ('2025-01-01', '2025-12-31'), ('2025-01-01', '2025-09-30'), ('2026-01-01', '2026-09-30')
    amortization = [(*year, 2250), (*before, 1700), (*now, 1629)]
    # AMD states the two apart in its cash flow; only the note, once a year, has the depreciation by itself.
    assert flow('da', OtherDepreciationAndAmortization=[(*year, 800), (*before, 580), (*now, 700)],
                Depreciation=[(*year, 570)], AmortizationOfIntangibleAssets=amortization) == 3050 + 2329 - 2280
    # Cummins' line has the amortization in it.
    assert flow('da', OtherDepreciationAndAmortization=[(*year, 2830), (*before, 2300), (*now, 2400)],
                Depreciation=[(*year, 570)], AmortizationOfIntangibleAssets=amortization) == 2930


def test_a_small_restatement_of_the_depreciation_still_gives_ebitda(monkeypatch):
    # eBay: the months a year before came again without what it sold, a fifth of the D&A and 3% of the EBITDA.
    year, before, now = ('2025-01-01', '2025-12-31'), ('2025-01-01', '2025-09-30'), ('2026-01-01', '2026-09-30')
    line = lambda y, b, n: {'units': {'USD': [entry(*year, y, '10-K', '2026-02-01'), entry(*before, b, filed='2025-11-01'), entry(*now, n, filed='2026-11-01')]}}
    facts = {'NetIncomeLoss': line(2000, 1500, 1500), 'OperatingIncomeLoss': line(2400, 1800, 1900), 'DepreciationDepletionAndAmortization': line(420, 330, 330)}
    facts['DepreciationDepletionAndAmortization']['units']['USD'].append(entry(*before, 250, filed='2026-11-01'))
    facts['NetIncomeLoss']['units']['USD'].append(entry('2026-07-01', '2026-09-30', 500, filed='2026-11-01'))
    monkeypatch.setattr(sec_statements.company_financials, '_KNOWN_CIKS', {'X': 1})
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts, 'dei': {}})
    last = sec_statements.rows('X', 'quarterly')[-1]['ttm']
    assert last['da'] is None and last['ebitda'] == 2500 + 420


def test_an_average_count_is_on_the_basis_of_the_day_it_was_filed(monkeypatch):
    # Alphabet files its counts by class. Its 2021 average was stated again after the 2022 split.
    old, new = entry('2021-01-01', '2021-12-31', 1), entry('2021-01-01', '2021-12-31', 20)
    old['filed'], new['filed'] = '2022-02-01', '2023-02-02'
    income = {'units': {'USD': [entry('2021-01-01', '2021-12-31', 40, '10-K')]}}
    facts = {'NetIncomeLoss': income, 'WeightedAverageNumberOfSharesOutstandingBasic': {'units': {'shares': [old, new]}}}
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts, 'dei': {}})
    monkeypatch.setattr(sec_statements.company_financials, '_ticker_index', lambda: {'GOOGL': 1})
    row, = sec_statements.rows('GOOGL', 'annual')
    assert row['shares'] == 20 and row['counted'] == date(2023, 2, 2)


def test_a_balance_sheet_count_is_on_the_basis_of_the_day_it_was_last_filed(monkeypatch):
    # Alphabet's count at the end of 2021 came again, twenty times larger, in the reports after the 2022 split.
    facts = {'us-gaap': {'NetIncomeLoss': {'units': {'USD': [entry('2021-01-01', '2021-12-31', 100, '10-K', '2022-02-02')]}},
                         'CommonStockSharesOutstanding': {'units': {'shares': [
                             {'end': '2021-12-31', 'val': 1, 'form': '10-K', 'filed': '2022-02-02'},
                             {'end': '2021-12-31', 'val': 20, 'form': '10-Q', 'filed': '2022-07-27'}]}}}}
    monkeypatch.setattr(sec_statements.company_financials, '_KNOWN_CIKS', {'X': 1})
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: facts)
    [row] = sec_statements.rows('X', 'annual')
    assert row['shares'] == 20 and row['counted'] == date(2022, 7, 27)


def test_twelve_months_across_a_sold_business_are_not_a_number():
    original = {('2025-01-01', '2025-12-31'): 400.0, ('2025-01-01', '2025-03-31'): 100.0, ('2026-01-01', '2026-03-31'): 80.0}
    assert sec_statements._twelve(original, original, '2026-03-31') == 380
    restated = {**original, ('2025-01-01', '2025-03-31'): 60.0}  # the quarter a year before, without what was sold
    assert sec_statements._twelve(restated, original, '2026-03-31') != sec_statements._twelve(restated, original, '2026-03-31')


def test_cash_flows_filed_for_any_twelve_months_are_no_fiscal_years(monkeypatch):
    # Amazon files its cash flows for the twelve months to each quarter's end.
    facts = {'Revenues': {'units': {'USD': [entry('2024-01-01', '2024-12-31', 90, '10-K'), entry('2025-01-01', '2025-12-31', 100, '10-K')]}},
             'NetCashProvidedByUsedInOperatingActivities': {'units': {'USD': [entry('2024-01-01', '2024-12-31', 9, '10-K'), entry('2025-01-01', '2025-12-31', 10, '10-K'),
                                                                              entry('2024-10-01', '2025-09-30', 8), entry('2025-04-01', '2026-03-31', 11)]}}}
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts, 'dei': {}})
    monkeypatch.setattr(sec_statements.company_financials, '_ticker_index', lambda: {'AMZN': 1})
    assert [r['end'].isoformat() for r in sec_statements.rows('AMZN', 'annual')] == ['2024-12-31', '2025-12-31']


def test_microsofts_depreciation_line_gives_ebitda():
    facts = {'DepreciationAmortizationAndOther': {'units': {'USD': [entry('2025-07-01', '2026-06-30', 34000, '10-K')]}}}
    assert sec_statements._series(facts, sec_statements.FLOW_TAGS['da'], False) == {('2025-07-01', '2026-06-30'): 34000.0}


def test_depreciation_and_amortization_notes_give_ebitda_when_the_cash_flow_line_is_custom(monkeypatch):
    # Microsoft files its cash flow D&A under its own tag; the notes carry depreciation and intangibles amortization.
    facts = {'Revenues': {'units': {'USD': [entry('2025-07-01', '2026-06-30', 300, '10-K')]}},
             'OperatingIncomeLoss': {'units': {'USD': [entry('2025-07-01', '2026-06-30', 150, '10-K')]}},
             'Depreciation': {'units': {'USD': [entry('2025-07-01', '2026-06-30', 34, '10-K')]}},
             'AmortizationOfIntangibleAssets': {'units': {'USD': [entry('2025-07-01', '2026-06-30', 5, '10-K')]}},
             'ShareBasedCompensation': {'units': {'USD': [entry('2025-07-01', '2026-06-30', 12, '10-K')]}}}
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts, 'dei': {}})
    monkeypatch.setattr(sec_statements.company_financials, '_ticker_index', lambda: {'MSFT': 1})
    row = sec_statements.rows('MSFT', 'annual')[0]
    assert row['da'] == 39 and row['ebitda'] == 189 and row['sbc'] == 12
    assert 'depreciation' not in row and 'amortization' not in row


def test_nvidias_productive_assets_line_gives_free_cash_flow(monkeypatch):
    # Nvidia stopped using the PP&E purchases tag in 2020; its later capex sits under productive assets.
    facts = {'Revenues': {'units': {'USD': [entry('2025-01-27', '2026-01-25', 500, '10-K')]}},
             'NetCashProvidedByUsedInOperatingActivities': {'units': {'USD': [entry('2025-01-27', '2026-01-25', 100, '10-K')]}},
             'PaymentsToAcquirePropertyPlantAndEquipment': {'units': {'USD': [entry('2011-01-31', '2012-01-29', 1, '10-K')]}},
             'PaymentsToAcquireProductiveAssets': {'units': {'USD': [entry('2025-01-27', '2026-01-25', 6, '10-K')]}}}
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts, 'dei': {}})
    monkeypatch.setattr(sec_statements.company_financials, '_ticker_index', lambda: {'NVDA': 1})
    years = sec_statements.rows('NVDA', 'annual')
    assert years[-1]['capex'] == 6 and years[-1]['freeCash'] == 94


def test_the_fiscal_year_under_way_keeps_its_quarters(monkeypatch):
    # Nvidia's year to January 2027 has no 10-K yet: its quarters still make the last twelve months.
    facts = {
        'NetIncomeLoss': {'units': {'USD': [
            entry('2025-01-27', '2025-04-27', 18), entry('2025-01-27', '2025-07-27', 45), entry('2025-01-27', '2025-10-26', 77),
            entry('2025-01-27', '2026-01-25', 120, '10-K'),
            entry('2026-01-26', '2026-04-26', 58), entry('2026-04-27', '2026-07-26', 60), entry('2026-07-27', '2026-10-25', 66)]}},
        'EarningsPerShareBasic': {'units': {'USD/shares': [entry('2026-07-27', '2026-10-25', 2.72)]}},
        'EarningsPerShareDiluted': {'units': {'USD/shares': [entry('2026-07-27', '2026-10-25', 2.70)]}},
    }
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts, 'dei': {}})
    monkeypatch.setattr(sec_statements.company_financials, '_ticker_index', lambda: {'NVDA': 1})
    quarters = sec_statements.rows('NVDA', 'quarterly')
    assert [(r['end'].isoformat(), r['netIncome']) for r in quarters][-4:] == [
        ('2026-01-25', 43), ('2026-04-26', 58), ('2026-07-26', 60), ('2026-10-25', 66)]
    assert quarters[-1]['dilution'] == pytest.approx(2.70 / 2.72) and quarters[-2]['dilution'] == 1.0
    # Fiscal quarters as Nvidia names them: the year to January 2027 is fiscal 2027.
    assert [(r['fiscalYear'], r['fiscalQuarter']) for r in quarters][-4:] == [(2026, 4), (2027, 1), (2027, 2), (2027, 3)]


def test_a_fourth_quarter_takes_its_years_dilution(monkeypatch):
    # Earnings per share don't add up, so the fourth quarter is never the year's figure less the first three.
    facts = {
        'NetIncomeLoss': {'units': {'USD': [
            entry('2025-01-27', '2025-04-27', 18), entry('2025-04-28', '2025-07-27', 27), entry('2025-07-28', '2025-10-26', 32),
            entry('2025-01-27', '2026-01-25', 120, '10-K')]}},
        'EarningsPerShareBasic': {'units': {'USD/shares': [
            entry('2025-07-28', '2025-10-26', 1.31), entry('2025-01-27', '2026-01-25', 4.93, '10-K')]}},
        'EarningsPerShareDiluted': {'units': {'USD/shares': [
            entry('2025-07-28', '2025-10-26', 1.30), entry('2025-01-27', '2026-01-25', 4.90, '10-K')]}},
    }
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts, 'dei': {}})
    monkeypatch.setattr(sec_statements.company_financials, '_ticker_index', lambda: {'NVDA': 1})
    quarters = sec_statements.rows('NVDA', 'quarterly')
    assert quarters[-1]['end'].isoformat() == '2026-01-25' and quarters[-1]['netIncome'] == 43
    assert quarters[-1]['dilution'] == pytest.approx(4.90 / 4.93)
    assert quarters[-2]['dilution'] == pytest.approx(1.30 / 1.31) and quarters[0]['dilution'] == 1.0


def test_an_earnings_8k_shows_the_next_quarter_before_its_10q(monkeypatch):
    # Micron's fiscal 2026 10-K came in October; the 8-K for fiscal Q1 2027 came on December 17, weeks before its 10-Q.
    cover = lambda fy, fp, form, filed: {'fy': fy, 'fp': fp, 'form': form, 'filed': filed, 'val': 1, 'end': filed}
    dei = {'EntityCommonStockSharesOutstanding': {'units': {'shares': [
        cover(2026, 'Q3', '10-Q', '2026-06-27'), cover(2026, 'FY', '10-K', '2026-10-03')]}}}
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': {}, 'dei': dei})
    monkeypatch.setattr(sec_statements.company_financials, '_ticker_index', lambda: {'MU': 723125})
    filings = [('8-K', '2.02,9.01', '2026-09-24'), ('10-K', '', '2026-10-03'), ('8-K', '5.07', '2026-11-20')]
    monkeypatch.setattr(sec_statements, '_recent_filings', lambda cik: filings)
    assert sec_statements.latest_reported('MU') == (2026, 4)
    filings.append(('8-K', '2.02,9.01', '2026-12-17'))
    assert sec_statements.latest_reported('MU') == (2027, 1)
    monkeypatch.setattr(sec_statements, '_recent_filings', lambda cik: (_ for _ in ()).throw(requests.RequestException('down')))
    assert sec_statements.latest_reported('MU') == (2026, 4)  # without the filings list, the last 10-K still counts


def test_a_year_that_runs_into_january_takes_the_year_before():
    assert sec_statements._fiscal_name('2026-01-03') == 2025 and sec_statements._fiscal_name('2026-01-25') == 2026
    assert sec_statements._fiscal_name('2026-09-03') == 2026


def test_a_company_that_files_its_counts_by_class_takes_its_weighted_shares(monkeypatch):
    # Meta files its share counts by class, which companyfacts leaves out; its weighted shares still give diluted EPS.
    facts = {
        'Revenues': {'units': {'USD': [entry('2025-01-01', '2025-03-31', 400), entry('2025-04-01', '2025-06-30', 450),
                                       entry('2025-07-01', '2025-09-30', 500), entry('2025-01-01', '2025-12-31', 2000, '10-K')]}},
        'NetIncomeLoss': {'units': {'USD': [entry('2025-01-01', '2025-03-31', 100), entry('2025-04-01', '2025-06-30', 110),
                                            entry('2025-07-01', '2025-09-30', 120), entry('2025-01-01', '2025-12-31', 460, '10-K')]}},
        'EarningsPerShareBasic': {'units': {'USD/shares': [entry('2025-01-01', '2025-12-31', 46, '10-K')]}},
        'EarningsPerShareDiluted': {'units': {'USD/shares': [entry('2025-01-01', '2025-12-31', 23, '10-K')]}},
        'WeightedAverageNumberOfSharesOutstandingBasic': {'units': {'shares': [
            entry('2025-01-01', '2025-03-31', 10), entry('2025-01-01', '2025-06-30', 11), entry('2025-04-01', '2025-06-30', 12),
            entry('2025-07-01', '2025-09-30', 10), entry('2025-01-01', '2025-12-31', 10, '10-K')]}},
    }
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts, 'dei': {}})
    monkeypatch.setattr(sec_statements.company_financials, '_ticker_index', lambda: {'META': 1})
    year = sec_statements.rows('META', 'annual')[-1]
    assert year['shares'] == 10 and asset_market._table_row(year, year, None)['eps'] == pytest.approx(23)
    assert [r['shares'] for r in sec_statements.rows('META', 'quarterly')] == [10, 12, 10, 10]  # the quarter's own, not the half year


def revenue(**tags):
    names = {'net': 'RevenueFromContractWithCustomerExcludingAssessedTax', 'taxed': 'RevenueFromContractWithCustomerIncludingAssessedTax',
             'total': 'Revenues', 'bank': 'RevenuesNetOfInterestExpense'}
    facts = {names[k]: {'units': {'USD': [entry(f'{y}-01-01', f'{y}-12-31', v, '10-K') for y, v in years.items()]}} for k, years in tags.items()}
    years = [(f'{y}-01-01', f'{y}-12-31') for y in sorted({y for t in tags.values() for y in t})]
    _, full, _, scope = sec_statements._flow(facts, 'revenue', years)
    return {int(e[:4]): (v, scope[e]) for e, v in full.items()}


def test_revenue_keeps_its_meaning_over_the_years():
    # Mastercard: fees before rebates were larger, but the revenue it states today is after them.
    found = revenue(net={2020: 236, 2021: 298}, total={2020: 153, 2021: 189, 2026: 363})
    assert [found[y][0] for y in (2020, 2021, 2026)] == [153, 189, 363] and found[2021][1] == found[2026][1]
    # American Express: the whole revenue only since 2024, the fees alone before; the two don't compare.
    found = revenue(net={2021: 277, 2025: 413}, bank={2025: 722})
    assert found[2021][0] == 277 and found[2025][0] == 722 and found[2021][1] != found[2025][1]
    # Brown-Forman: sales with the excise on them are not the revenue when the filing also states them without.
    assert [v for v, _ in revenue(net={2024: 42, 2025: 40}, taxed={2024: 53, 2025: 51}).values()] == [42, 40]


def test_growth_needs_both_ends_on_one_scope():
    rows = [{'end': date(y, 12, 31), 'revenue': v, 'scope': s, 'equity': 1.0} for y, v, s in ((2021, 100.0, 0), (2026, 200.0, 1))]
    assert asset_market.metrics_at(rows, 1, None, None, None, annual=True)['cagrRevenue5y'] is None
    rows[0]['scope'] = 1
    assert round(asset_market.metrics_at(rows, 1, None, None, None, annual=True)['cagrRevenue5y'], 2) == 14.87


def test_a_report_missing_from_the_secs_file_leaves_no_hole():
    # United Rentals: no report for June of 2026, but September's states the nine months and its own quarter.
    year = [('2026-01-01', '2027-01-06')]
    flow = {('2026-01-01', '2026-03-31'): 531.0, ('2026-01-01', '2026-09-30'): 2204.0, ('2026-07-01', '2026-09-30'): 920.0}
    assert sec_statements._quarters(flow, year, skipped=True) == {'2026-03-31': 531.0, '2026-06-30': 753.0, '2026-09-30': 920.0}
    # Molson Coors: March's is the missing one.
    flow = {('2026-01-01', '2026-06-30'): 372.0, ('2026-04-01', '2026-06-30'): 222.0}
    assert sec_statements._quarters(flow, year, skipped=True) == {'2026-03-31': 150.0, '2026-06-30': 222.0}
    # Two in a row can't be told apart: neither gets a number (Idacorp).
    flow = {('2026-01-01', '2026-09-30'): 331.0, ('2026-07-01', '2026-09-30'): 160.0}
    assert sec_statements._quarters(flow, year, skipped=True) == {'2026-09-30': 160.0}


def test_the_quarter_before_a_company_went_public_comes_from_its_year():
    # Waystar: the first quarter of 2023 was never filed, the nine months and the year were.
    flow = {('2023-01-01', '2023-09-30'): -37.0, ('2023-07-01', '2023-09-30'): -15.0, ('2023-01-01', '2023-12-31'): -51.0}
    years = [('2023-01-01', '2023-12-31')]
    assert sec_statements._quarters(flow, years, skipped=True)['2023-12-31'] == -14
    assert '2023-12-31' not in sec_statements._quarters({('2023-01-01', '2023-12-31'): -51.0}, years, skipped=True)


def test_a_filed_figure_wins_over_one_worked_out_around_a_hole():
    facts = {'NetIncomeLoss': {'units': {'USD': [entry('2025-01-01', '2025-06-30', 30), entry('2025-04-01', '2025-06-30', 20)]}},
             'ProfitLoss': {'units': {'USD': [entry('2025-01-01', '2025-03-31', 11)]}}}
    quarters = lambda: sec_statements._flow(facts, 'netIncome', [('2025-01-01', '2025-12-31')])[0]
    assert quarters() == {'2025-03-31': 11, '2025-06-30': 20}
    del facts['ProfitLoss']
    assert quarters() == {'2025-03-31': 10, '2025-06-30': 20}


def test_each_period_shows_once():
    lines = {'revenue': {'2025-06-28': 771.0, '2025-06-30': 771.3, '2025-09-27': 800.0}, 'ebit': {'2025-06-28': None, '2025-06-30': 90.0}}
    # Waters: a segment note dated June 30 for the quarter that closed on June 28.
    assert sec_statements._distinct(['2025-06-28', '2025-06-30', '2025-09-27'], lines, {'2025-06-28'}, quarters=True) == ['2025-06-28', '2025-09-27']
    assert lines['ebit']['2025-06-28'] == 90
    # Two figures that contradict each other never mix.
    lines = {'revenue': {'2020-06-28': 0.0, '2020-06-30': 2731.0}, 'netIncome': {'2020-06-28': -0.9}}
    assert sec_statements._distinct(['2020-06-28', '2020-06-30'], lines, {'2020-06-28'}) == ['2020-06-30']
    assert lines['netIncome'] == {'2020-06-28': -0.9}


def test_a_moved_fiscal_year_does_not_double_the_quarters():
    ends = ['2025-02-28', '2025-05-31', '2025-08-31', '2025-09-30', '2025-11-30', '2026-02-28', '2026-05-31', '2026-09-30']
    lines = {'revenue': {e: 1.0 for e in ends}}
    # FedEx: September of 2025, restated beside its old quarters, is what September of 2026 compares with.
    assert sec_statements._distinct(ends, lines, set(), quarters=True) == [e for e in ends if e != '2025-08-31']


def test_another_life_of_the_company_stays_out():
    ends = ['2015-09-30', '2015-12-31', '2024-03-31', '2024-06-30']
    assert sec_statements._distinct(ends, {'revenue': {}}, set(), quarters=True) == ['2024-03-31', '2024-06-30']


def test_the_first_of_ten_years_has_one_to_compare_with(monkeypatch):
    years = [(f'{y}-01-01', f'{y}-12-31', y, '40-F' if y < 2020 else '10-K') for y in range(2010, 2026)]
    company(monkeypatch, {'Revenues': years, 'NetIncomeLoss': years}, {})
    assert [r['end'].year for r in sec_statements.rows('X', 'annual')] == list(range(2015, 2026))


PRETAX = 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest'
YEAR = ('2025-01-01', '2025-12-31')


def filer(monkeypatch, cik=1, extra=None, classified=True, periods=(YEAR,), **lines):
    """The annual rows of a company with those lines, {tag: value} or {tag: [value of each period]}."""
    units = lambda v: {'units': {'USD': [entry(s, e, x, '10-K') for (s, e), x in zip(periods, v if isinstance(v, list) else [v]) if x is not None]}}
    facts = {tag: units(v) for tag, v in {'Revenues': [1000] * len(periods), 'NetIncomeLoss': [100] * len(periods), **lines}.items()}
    if classified:
        facts['LiabilitiesCurrent'] = {'units': {'USD': [{'end': periods[-1][1], 'val': 50, 'form': '10-K', 'filed': '2026-01-01'}]}}
    monkeypatch.setattr(sec_statements, '_facts', lambda _: {'us-gaap': facts})
    monkeypatch.setattr(sec_statements, '_extra', lambda: extra or {})
    monkeypatch.setattr(sec_statements.company_financials, '_ticker_index', lambda: {'ABC': cik})
    return sec_statements.rows('ABC', 'annual')


def test_financial_result_is_what_stands_between_the_operating_income_and_the_income_before_taxes(monkeypatch):
    # Broadcom files no such line; Walmart's "other income" leaves the interest out.
    assert filer(monkeypatch, OperatingIncomeLoss=200, **{PRETAX: 130})[0]['financialResult'] == -70
    assert filer(monkeypatch, OperatingIncomeLoss=200, NonoperatingIncomeExpense=10, **{PRETAX: 130})[0]['financialResult'] == -70
    # Without the income before taxes the filed line stands in, unless it is known to be only a part.
    assert filer(monkeypatch, OperatingIncomeLoss=200, NonoperatingIncomeExpense=-70)[0]['financialResult'] == -70
    two = (('2024-01-01', '2024-12-31'), YEAR)
    rows = filer(monkeypatch, periods=two, OperatingIncomeLoss=[190, 200], NonoperatingIncomeExpense=[9, 10], **{PRETAX: [None, 130]})
    assert [r['financialResult'] for r in rows] == [None, -70]


def test_a_company_without_operating_income_gets_its_earnings_before_interest_and_taxes(monkeypatch):
    row = filer(monkeypatch, InterestExpense=30, DepreciationDepletionAndAmortization=40, **{PRETAX: 130})[0]
    assert (row['ebit'], row['ebitda'], row['financialResult']) == (160, 200, -30)
    row = filer(monkeypatch, InterestIncomeExpenseNonoperatingNet=5, **{PRETAX: 130})[0]  # Nike: net interest income
    assert (row['ebit'], row['financialResult']) == (125, 5)
    assert filer(monkeypatch, InterestExpense=30, classified=False, **{PRETAX: 130})[0]['ebit'] is None  # a lender
    # Lilly's "other income" holds the interest: 26,302 in its own release for 2025.
    row = filer(monkeypatch, cik=59478, InterestExpenseNonoperating=895, NonoperatingIncomeExpense=-571, **{PRETAX: 25731})[0]
    assert (row['ebit'], row['financialResult']) == (26302, -571)
    # One that stopped stating it (TJX, Eaton) gets one meaning for every year, so they compare.
    three = (('2023-01-01', '2023-12-31'), ('2024-01-01', '2024-12-31'), YEAR)
    lines = {'InterestExpense': [30, 30, 30], PRETAX: [140, 150, 130]}
    assert [r['ebit'] for r in filer(monkeypatch, periods=three, OperatingIncomeLoss=[190, None, None], **lines)] == [170, 180, 160]
    assert [r['ebit'] for r in filer(monkeypatch, periods=three, OperatingIncomeLoss=[190, 195, None], **lines)] == [170, 180, 160]


def test_the_income_before_taxes_is_the_net_income_plus_the_taxes_where_no_filing_tags_it(monkeypatch):
    two = (('2024-01-01', '2024-12-31'), YEAR)
    result = lambda **lines: [r['financialResult'] for r in filer(monkeypatch, periods=two, OperatingIncomeLoss=[200, 200], IncomeTaxExpenseBenefit=[30, 30], **lines)]
    assert result(NetIncomeLoss=[90, 100]) == [-80, -70]  # PayPal, with nothing in between
    assert result(NetIncomeLoss=[90, 100], NonoperatingIncomeExpense=[5, -40]) == [5, -40]  # something is in between: the filed line stays
    assert result(NetIncomeLoss=[90, 100], NonoperatingIncomeExpense=[-20, 60], InterestExpense=[60, 10]) == [-80, -70]  # McDonald's: less the interest, or an expense with no minus
    # Its part in other companies' profit comes after the taxes for some and before for others: only a year that shows which settles it.
    assert result(NetIncomeLoss=[90, 100], IncomeLossFromEquityMethodInvestments=[7, 8]) == [None, None]
    assert result(NetIncomeLoss=[90, 100], IncomeLossFromEquityMethodInvestments=[7, 8], **{PRETAX: [120, None]}) == [-80, -70]
    assert result(NetIncomeLoss=[90, 100], IncomeLossFromEquityMethodInvestments=[7, 8], **{PRETAX: [113, None]}) == [-87, -78]
    home, abroad = 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic', 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesForeign'
    assert result(NetIncomeLoss=[90, 100], IncomeLossFromEquityMethodInvestments=[7, 8], **{home: [50, None], abroad: [70, None]}) == [-80, -70]
    # The net income of a company with other owners in its subsidiaries is not the whole one.
    assert result(NetIncomeLoss=[90, 100], NetIncomeLossAttributableToNoncontrollingInterest=[4, 5]) == [None, None]
    assert result(NetIncomeLoss=[90, 100], ProfitLoss=[94, 105], NetIncomeLossAttributableToNoncontrollingInterest=[4, 5]) == [-76, -65]


def test_da_without_the_amortization_takes_it(monkeypatch):
    da = lambda **lines: filer(monkeypatch, OperatingIncomeLoss=200, **lines)[0]['da']
    assert da(DepreciationAndAmortization=108, AmortizationOfIntangibleAssets=223) == 331  # CME
    assert da(DepreciationDepletionAndAmortization=369, Depreciation=369, AmortizationOfIntangibleAssets=300) == 669  # Marsh
    assert da(DepreciationDepletionAndAmortization=331, Depreciation=139, AmortizationOfIntangibleAssets=192) == 331  # it holds both
    assert da(DepreciationAndAmortization=160, Depreciation=91, AmortizationOfIntangibleAssets=182) == 273  # a part of each: not added again


def test_a_name_often_given_to_a_part_of_the_da_counts_only_when_nothing_contradicts_it(monkeypatch):
    tag = 'CostOfGoodsAndServicesSoldDepreciationAndAmortization'
    assert filer(monkeypatch, OperatingIncomeLoss=200, **{tag: 135})[0]['da'] == 135  # MPLX
    assert filer(monkeypatch, OperatingIncomeLoss=200, DepreciationDepletionAndAmortization=85, **{tag: 135})[0]['da'] == 85


def test_published_figures_fill_the_periods_the_sec_file_lacks(monkeypatch):
    two = (('2024-01-01', '2024-12-31'), YEAR)
    extra = {'1': {'name': 'ABC', 'AmortizationOfIntangibleAssets': [entry(*two[0], 60, '10-K'), entry(*YEAR, 999, '10-K')]}}
    rows = filer(monkeypatch, extra=extra, periods=two, OperatingIncomeLoss=[190, 200], Depreciation=[20, 25], AmortizationOfIntangibleAssets=[None, 70])
    assert [r['da'] for r in rows] == [80, 95]  # the SEC's own 70 stands
    alone = {'1': {'only': {'da': 'DepreciationAmortizationAndOther'}, 'DepreciationAmortizationAndOther': [entry(*YEAR, 250, '10-K')]}}
    rows = filer(monkeypatch, extra=alone, periods=two, OperatingIncomeLoss=[190, 200], DepreciationDepletionAndAmortization=[70, 70])
    assert [r['da'] for r in rows] == [None, 250]  # the part of the line isn't shown as the line


def quarters_of(monkeypatch, extra=None, **lines):
    """2025 by quarter from the filings of its months, and what the filings of 2026 say again of them ('later')."""
    ends = ('03-31', '06-30', '09-30', '12-31')
    facts = {}
    for tag, (first, later) in lines.items():
        entries = []
        for filed, spans in (('2025', first), ('2026', later)):
            for (start, end), val in spans.items():
                close = f'2025-{ends[end - 1]}'
                begin = '2025-01-01' if start == 1 else str(date.fromisoformat(f'2025-{ends[start - 2]}') + timedelta(days=1))
                entries.append({'start': begin, 'end': close, 'val': val, 'form': '10-K' if (start, end) == (1, 4) else '10-Q',
                                'filed': '2026-02-10' if (start, end) == (1, 4) and filed == '2025' else f'{filed}-{int(close[5:7]) % 12 + 1:02d}-20' if (start, end) != (1, 4) else '2027-02-10'})
        facts[tag] = {'units': {'USD': entries}}
    facts['NetCashProvidedByUsedInOperatingActivities'] = {'units': {'USD': [{'start': '2025-01-01', 'end': '2025-12-31', 'val': 1, 'form': '10-K', 'filed': '2026-02-10'}]}}
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts})
    monkeypatch.setattr(sec_statements, '_extra', lambda: extra or {})
    monkeypatch.setitem(sec_statements.company_financials._KNOWN_CIKS, 'ABC', 1)
    return {r['end'].isoformat()[5:7]: r for r in sec_statements.rows('ABC', 'quarterly')}


def test_the_first_and_last_quarters_follow_a_year_restated_without_a_business(monkeypatch):
    # Kimberly-Clark's 2024: the filings of a year later restate the second quarter, the half, the nine months and the year.
    said = lambda *q: {(1, 1): q[0], (2, 2): q[1], (3, 3): q[2], (1, 2): q[0] + q[1], (1, 3): sum(q[:3]), (1, 4): sum(q)}
    again = lambda *q: {k: v for k, v in said(*q).items() if k != (1, 1)}
    sales = said(100, 100, 100, 100), {}
    rows = quarters_of(monkeypatch, Revenues=sales, OperatingIncomeLoss=(said(853, 655, 1154, 548), again(715, 539, 1026, 420)))
    assert [rows[m]['ebit'] for m in ('03', '06', '09', '12')] == [715, 539, 1026, 420]


def test_the_financial_result_takes_both_lines_from_one_report(monkeypatch):
    # Dell's fiscal 2025: a later report restates the operating income and not the income before taxes of the months.
    said = lambda *q: {(1, 1): q[0], (2, 2): q[1], (3, 3): q[2], (1, 2): q[0] + q[1], (1, 3): sum(q[:3]), (1, 4): sum(q)}
    rows = quarters_of(monkeypatch, Revenues=(said(100, 100, 100, 100), {}), OperatingIncomeLoss=(said(50, 60, 70, 80), {(2, 2): 40}), **{PRETAX: (said(40, 50, 60, 70), {})})
    assert [rows[m]['financialResult'] for m in ('03', '06', '09', '12')] == [-10, -10, -10, -10]


def said(*q):
    return {(1, 1): q[0], (2, 2): q[1], (3, 3): q[2], (1, 2): q[0] + q[1], (1, 3): sum(q[:3]), (1, 4): sum(q)}


def test_a_year_restated_alone_leaves_its_quarters_as_filed(monkeypatch):
    # Cleveland-Cliffs' 2023: the next annual report changes the year, and no report its nine months.
    rows = quarters_of(monkeypatch, Revenues=(said(5295, 5984, 5605, 5112), {}), OperatingIncomeLoss=(said(2, 503, 272, -100), {(1, 4): 659}))
    assert [rows[m]['ebit'] for m in ('03', '06', '09', '12')] == [2, 503, 272, -100]


def test_nine_months_restated_after_the_year_are_not_taken_off_it(monkeypatch):
    # CBRE's 2025: the reports of 2026 state less depreciation for its months, and nothing says that the year has less too.
    da = said(180, 182, 178, 189), {(1, 1): 142, (2, 2): 145, (3, 3): 145, (1, 2): 287, (1, 3): 432}
    rows = quarters_of(monkeypatch, Revenues=(said(100, 100, 100, 100), {}), OperatingIncomeLoss=(said(9, 9, 9, 9), {}), DepreciationAndAmortization=da)
    assert rows['12']['da'] == 189


def test_an_amortization_that_gives_back_is_taken_off(monkeypatch):
    # Eversource's June of 2024: 354.6 of depreciation less 114.1 of regulatory costs put off, in a year that amortizes some.
    rows = quarters_of(monkeypatch, Revenues=(said(100, 100, 100, 100), {}), OperatingIncomeLoss=(said(9, 9, 9, 9), {}), Depreciation=(said(340, 355, 360, 365), {}),
                       AdjustmentForAmortization=(said(-2, -114, 150, 90), {}))
    assert [rows[m]['da'] for m in ('03', '06', '09', '12')] == [338, 241, 510, 455]


def test_the_cash_flows_line_counts_over_the_notes_in_round_figures(monkeypatch):
    # Qualcomm's 2025: 1,602 in the cash flow, and 1.3 billion of depreciation plus 321 of amortization in the notes.
    sums = said(400, 401, 430, 371)
    line = {k: v for k, v in sums.items() if k[0] == 1}
    rows = quarters_of(monkeypatch, Revenues=(said(100, 100, 100, 100), {}), OperatingIncomeLoss=(said(9, 9, 9, 9), {}), DepreciationDepletionAndAmortization=(line, {}),
                       Depreciation=({(1, 4): 1300}, {}), AmortizationOfIntangibleAssets=({(1, 4): 321}, {}))
    assert [rows[m]['da'] for m in ('03', '06', '09', '12')] == [400, 401, 430, 371]


def test_a_line_above_the_notes_in_another_year_is_not_the_same_line():
    year = lambda n: (f'{n}-01-01', f'{n}-12-31')
    parts, regulated = {year(2023): 1281, year(2024): 1302}, {year(2023): 1199, year(2024): 1664}
    assert sec_statements._as_in_cash_flow(parts, [regulated]) == parts  # FirstEnergy
    assert sec_statements._as_in_cash_flow(parts, [{year(2023): 1199, year(2024): 1290}]) == {year(2023): 1199, year(2024): 1290}


def test_a_figure_set_by_hand_comes_last_and_an_empty_one_leaves_the_line_empty(monkeypatch):
    fixed = [{'line': 'ebit', 'start': '2025-10-01', 'end': '2025-12-31', 'val': 7}, {'line': 'da', 'start': '2025-07-01', 'end': '2025-09-30', 'val': None}]
    rows = quarters_of(monkeypatch, {'1': {'name': 'ABC', 'set': fixed}}, Revenues=(said(100, 100, 100, 100), {}), OperatingIncomeLoss=(said(9, 9, 9, 9), {}),
                       DepreciationAndAmortization=(said(3, 3, 3, 3), {}))
    assert (rows['12']['ebit'], rows['12']['ebitda']) == (7, 10) and rows['09']['da'] is rows['09']['ebitda'] is None and rows['06']['ebitda'] == 12


def test_a_financial_result_that_the_year_is_not_the_sum_of_is_left_out():
    # Packaging Corporation's June of 2023, whose taxes are filed with the sign turned: -147 for a quarter of -17.
    ends, year = ('2023-03-31', '2023-06-30', '2023-09-30', '2023-12-31'), ('2023-01-01', '2023-12-31')

    def left(*result, net=(190, 203, 183, 189)):
        line = lambda quarters, full: (dict(zip(ends, quarters)), {ends[3]: full})
        read = {'revenue': line((1977, 1952, 1936, 1938), 7802), 'netIncome': line(net, 765), 'financialResult': line(result, -61)}
        sec_statements._adds_up(read, [year])
        return list(read['financialResult'][0].values())
    assert left(-17, -147, -14, -13) == []
    assert left(-17, -17, -14, -13) == [-17, -17, -14, -13]
    assert left(-17, -147, -14, -13, net=(190, 333, 183, 189)) == [-17, -147, -14, -13]  # the whole quarter is on another basis


def test_a_pretax_tag_in_another_currency_alone_does_not_stop_the_page(monkeypatch):
    facts = {'Revenues': {'units': {'USD': [entry(*YEAR, 100, '10-K')]}}, 'OperatingIncomeLoss': {'units': {'USD': [entry(*YEAR, 10, '10-K')]}},
             'NetCashProvidedByUsedInOperatingActivities': {'units': {'USD': [entry(*YEAR, 1, '10-K')]}}, PRETAX: {'units': {'CNY': [entry(*YEAR, 70, '10-K')]}}}
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts})
    monkeypatch.setitem(sec_statements.company_financials._KNOWN_CIKS, 'ABC', 1)
    assert sec_statements.rows('ABC', 'annual')[0]['ebit'] == 10


def test_a_line_split_in_two_since_keeps_its_first_quarter_whole():
    # Home Depot's fiscal 2023: the reports of 2024 take the amortization out of the half and the nine months, and say nothing of the first quarter.
    q1, half, nine, whole = (('2023-01-30', e) for e in ('2023-04-30', '2023-07-30', '2023-10-29', '2024-01-28'))
    first = {q1: 793, half: 1588, nine: 2415, whole: 3247}
    latest = {q1: 793, half: 1500, nine: 2279, whole: 3061}
    apart = {half: 88, nine: 136, whole: 186, ('2024-01-29', '2025-02-02'): 420}
    for flow in (first, latest):
        flow['2024-01-29', '2025-02-02'] = 3341
    tag = sec_statements.FLOW_TAGS['da'].index('DepreciationDepletionAndAmortization')
    each = lambda flow: [flow if i == tag else {} for i in range(len(sec_statements.FLOW_TAGS['da']))]
    for flow in (first, latest):
        assert sec_statements._whole_da(each(flow), {whole: 3020, ('2024-01-29', '2025-02-02'): 3300}, apart, each(first), each(latest))[tag] == {**first, ('2024-01-29', '2025-02-02'): 3761}


def test_a_quarter_filed_with_the_figure_of_the_half_is_not_one():
    # SAIC's July of 2024: the amortization of six months, also as that of three. News Corp's two quarters of 114 million are both right.
    at = lambda s, e, v, filed: entry(s, e, v * 1e6, filed=filed)
    spans = lambda entries: {(e['start'], e['end'], e['val'] / 1e6) for e in sec_statements._well_dated(entries)}
    saic = [at('2024-02-03', '2024-05-03', 29, '2024-06-03'), at('2024-02-03', '2024-08-02', 58, '2024-09-05'), at('2024-05-04', '2024-08-02', 58, '2024-09-05')]
    assert ('2024-05-04', '2024-08-02', 58) not in spans(saic) and len(spans(saic)) == 2
    news = [at('2024-01-01', '2024-03-31', 192, '2024-05-09'), at('2024-01-01', '2024-03-31', 114, '2025-05-09'), at('2025-01-01', '2025-03-31', 114, '2025-05-09')]
    assert ('2024-01-01', '2024-03-31', 114) in spans(news)


def test_one_tag_a_thousand_times_off_the_other_gives_way():
    year = lambda y: (f'{y}-01-01', f'{y}-12-31')
    tags = {'Revenues': [entry(*year(2025), 4_033_000), entry(*year(2024), 3_961_000_000)],
            'RevenueFromContractWithCustomerExcludingAssessedTax': [entry(*year(2025), 4_033_000_000)]}
    kept = sec_statements._one_scale(tags)
    assert [e['val'] for entries in kept.values() for e in entries] == [3_961_000_000, 4_033_000_000]


def test_an_amortization_stated_in_two_lines_is_added_up(monkeypatch):
    # Texas Instruments: that of software apart; a report that puts it under the other name isn't added to itself.
    two = (('2024-01-01', '2024-12-31'), YEAR)
    extra = {'1': {'name': 'ABC', 'with': {'AmortizationOfIntangibleAssets': 'CapitalizedComputerSoftwareAmortization1'}}}
    rows = filer(monkeypatch, extra=extra, periods=two, OperatingIncomeLoss=[190, 200], Depreciation=[100, 110], AmortizationOfIntangibleAssets=[142, 81],
                 CapitalizedComputerSoftwareAmortization1=[60, 81])
    assert [r['da'] for r in rows] == [302, 191]


def test_the_published_figures_file_is_sound():
    seen = 0
    for cik, company in sec_statements._extra().items():
        assert cik.isdigit() and company['name']
        assert set(company.get('only') or {}) <= set(sec_statements.FLOW_TAGS)
        for tag, entries in company.items():
            if tag in ('name', 'only', 'with', 'plain'):
                continue
            if tag == 'set':
                assert len({(e['line'], e['start'], e['end']) for e in entries}) == len(entries)
                for e in entries:
                    days = sec_statements._days(e['start'], e['end'])
                    assert e['line'] in ('revenue', 'ebit', 'da', 'financialResult', 'taxes') and (80 <= days <= 100 or 340 <= days <= 380)
                    assert e['why'] if e['val'] is None else isinstance(e['val'], int) and e['quote'] and e['url'].startswith('https://')
                continue
            assert any(tag in tags for tags in sec_statements.FLOW_TAGS.values()), tag
            assert len({(e['start'], e['end']) for e in entries}) == len(entries)
            for e in entries:
                seen += 1
                days = sec_statements._days(e['start'], e['end'])
                assert e['form'] in sec_statements.FORMS and (days >= 340) == (e['form'] == '10-K') and 80 <= days <= 380
                assert isinstance(e['val'], int) and e['quote'] and e['url'].startswith('https://')
    assert seen


def test_broadcoms_year_is_the_sum_of_its_quarters():
    amortization = {(e['start'], e['end']): e['val'] / 1e6 for e in sec_statements._extra()['1730168']['AmortizationOfIntangibleAssets']}
    assert amortization['2023-10-30', '2024-08-04'] + 1602 + 813 == 9267  # the last quarter in the release, the year at the SEC
    assert amortization['2022-10-31', '2023-07-30'] + 438 + 348 == 3247


def test_a_line_relabelled_after_its_first_filing_still_gives_the_last_quarter():
    # AMD filed its nine months of 2024 as 2,309 and a year later as 499, beside the amortization.
    old, new = '2024-10-30', '2025-11-05'
    nine, year = ('2023-12-31', '2024-09-28'), ('2023-12-31', '2024-12-28')
    usd = lambda *entries: {'units': {'USD': list(entries)}}
    facts = {sec_statements.OTHER_DA: usd(entry(*nine, 2309, filed=old), entry(*nine, 499, filed=new), entry(*year, 671, '10-K', new)),
             'Depreciation': usd(entry(*year, 454, '10-K', new)),
             'AmortizationOfIntangibleAssets': usd(entry(*nine, 1810, filed=old), entry('2023-12-31', '2024-06-29', 1225), entry('2023-12-31', '2024-03-30', 622), entry(*year, 2400, '10-K', new)),
             'AdjustmentForAmortization': usd(entry(*year, 2393, '10-K', new))}
    facts[sec_statements.OTHER_DA]['units']['USD'] += [entry('2023-12-31', '2024-03-30', 162), entry('2023-12-31', '2024-06-29', 328)]
    assert sec_statements._flow(facts, 'da', [year])[0] == {'2024-03-30': 784, '2024-06-29': 769, '2024-09-28': 756, '2024-12-28': 755}


def filed(monkeypatch, tags, period='quarterly'):
    """The rows of a company whose filings hold these entries, (start, end, value, form, filed[, fiscal year]) by tag."""
    keys = ('start', 'end', 'val', 'form', 'filed', 'fy')
    facts = {tag: {'units': {'USD': [dict(zip(keys, e)) for e in entries]}} for tag, entries in tags.items()}
    monkeypatch.setattr(sec_statements.company_financials, '_KNOWN_CIKS', {'X': 1})
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts, 'dei': {}})
    return {r['end'].isoformat(): r for r in sec_statements.rows('X', period)}


YEAR_ENDS = ('03-31', '06-30', '09-30', '12-31')


def year(y, quarters, filed_in=None, whole=None):
    """A year's three quarters and nine months from its 10-Qs, and its total from the 10-K; filed_in: a later report's year."""
    starts, shift = ('01-01', '04-01', '07-01'), (filed_in or y) - y
    out = [(f'{y}-{s}', f'{y}-{e}', v, '10-Q', f'{y + shift}-{e[:2]}-31'.replace('-06-31', '-07-31').replace('-09-31', '-10-31').replace('-03-31', '-04-30'))
           for s, e, v in zip(starts, YEAR_ENDS, quarters)]
    out.append((f'{y}-01-01', f'{y}-09-30', sum(quarters[:3]), '10-Q', f'{y + shift}-10-31'))
    if len(quarters) > 3 or whole:
        out.append((f'{y}-01-01', f'{y}-12-31', whole or sum(quarters), '10-K', f'{y + shift + 1}-02-15'))
    return out


def test_a_banks_revenue_is_its_net_interest_and_noninterest_income(monkeypatch):
    # Huntington tags no total, only the fees from contracts with customers; M&T and Zions do the same.
    bank = {'InterestIncomeExpenseNet': year(2025, (200, 210, 220, 230)), 'NoninterestIncome': year(2025, (50, 50, 50, 50)),
            'RevenueFromContractWithCustomerExcludingAssessedTax': year(2024, (39, 39, 39, 39)) + year(2025, (40, 40, 40, 40))}
    assert [filed(monkeypatch, bank)[f'2025-{e}']['revenue'] for e in YEAR_ENDS] == [250, 260, 270, 280]
    years = filed(monkeypatch, bank, 'annual')
    assert years['2025-12-31']['revenue'] == 1060 and years.get('2024-12-31', {}).get('revenue') is None  # the fees alone aren't the revenue
    # The total comes from the bank's own line where it has one, even if it leaves something out of the sum.
    own = filed(monkeypatch, {**bank, 'RevenuesNetOfInterestExpense': year(2025, (245, 255, 265, 275))})
    assert [own[f'2025-{e}']['revenue'] for e in YEAR_ENDS] == [245, 255, 265, 275]


def test_a_total_first_tagged_this_year_counts_for_all_its_quarters(monkeypatch):
    # American Express tags its total revenue since 2024: the quarters of that year showed the fees until it closed.
    rows = filed(monkeypatch, {'RevenuesNetOfInterestExpense': year(2024, (150, 160, 165, 170)),
                               'RevenueFromContractWithCustomerExcludingAssessedTax': year(2023, (80, 80, 80, 80)) + year(2024, (90, 95, 97, 99))})
    assert [rows[f'2024-{e}']['revenue'] for e in YEAR_ENDS] == [150, 160, 165, 170]


def test_the_revenue_is_the_line_that_closes_with_the_costs(monkeypatch):
    # Williams's contracts come before eliminations (3,491 beside 2,923); Hasbro's "Revenues" does.
    gross, net = year(2025, (3400, 3400, 3491, 3843)), year(2025, (2900, 2900, 2923, 3198))
    costs = {'CostsAndExpenses': year(2025, (1900, 1900, 1900, 2000)), 'OperatingIncomeLoss': year(2025, (1000, 1000, 1023, 1198))}
    contracts, total = 'RevenueFromContractWithCustomerExcludingAssessedTax', 'Revenues'
    for wide, right in ((contracts, total), (total, contracts)):
        assert [filed(monkeypatch, {wide: gross, right: net, **costs})[f'2025-{e}']['revenue'] for e in YEAR_ENDS] == [2900, 2900, 2923, 3198]
    # Without them the larger counts, as when "Revenues" is a part of the contracts (BlackRock, NetApp)...
    assert filed(monkeypatch, {contracts: gross, total: net})['2025-09-30']['revenue'] == 3491
    # ...unless "Revenues" is now above and now below, moved by derivatives, in a company with a classified balance sheet.
    swing = {contracts: year(2024, (100, 100, 100, 100)) + year(2025, (100, 100, 100, 100)), total: year(2024, (110, 90, 110, 90)) + year(2025, (110, 90, 110, 90))}
    assert filed(monkeypatch, swing)['2025-06-30']['revenue'] == 100
    facts = {tag: {'units': {'USD': [dict(zip(('start', 'end', 'val', 'form', 'filed'), e)) for e in entries]}} for tag, entries in swing.items()}
    facts['LiabilitiesCurrent'] = {'units': {'USD': [{'end': '2025-12-31', 'val': 9, 'form': '10-K', 'filed': '2026-02-15'}]}}
    monkeypatch.setattr(sec_statements, '_facts', lambda cik: {'us-gaap': facts, 'dei': {}})
    assert [r['revenue'] for r in sec_statements.rows('X', 'quarterly')][-4:] == [110, 90, 110, 90]


def test_a_year_filed_as_its_last_quarter_is_not_one(monkeypatch):
    # NiSource, Tractor Supply: the year's figure also dated October to December.
    twice = year(2025, (100, 110, 120), whole=460) + [('2025-10-01', '2025-12-31', 460, '10-K', '2026-02-15')]
    assert filed(monkeypatch, {'Revenues': twice})['2025-12-31']['revenue'] == 130
    # L3Harris did it in both years of its 10-K, and gave 2025 no other date: the report dates 2024 wrong, so 2025 too.
    both = year(2024, (90, 90, 90, 90)) + [('2024-10-01', '2024-12-31', 360, '10-K', '2026-02-15')] + year(2025, (100, 110, 120)) \
        + [('2025-10-01', '2025-12-31', 460, '10-K', '2026-02-15')]
    assert [filed(monkeypatch, {'Revenues': both})[f'{y}-12-31']['revenue'] for y in (2024, 2025)] == [90, 130]
    assert filed(monkeypatch, {'Revenues': both}, 'annual')['2025-12-31']['revenue'] == 460
    # A company that sold next to nothing until October did make its year in that quarter.
    late = year(2025, (0, 0, 1), whole=460) + [('2025-10-01', '2025-12-31', 459, '10-K', '2026-02-15')]
    assert filed(monkeypatch, {'Revenues': late})['2025-12-31']['revenue'] == 459


def test_a_figure_repeated_under_the_wrong_dates_does_not_replace_the_right_one(monkeypatch):
    # Comfort Systems' 10-Q of 2026 gave the first quarter of 2025 also as all of 2025; H&R Block's, one quarter as another.
    wrong = year(2025, (100, 110, 120, 130)) + [('2025-01-01', '2025-03-31', 100, '10-Q', '2026-04-30'), ('2025-01-01', '2025-12-31', 100, '10-Q', '2026-04-30'),
                                                ('2026-01-01', '2026-03-31', 140, '10-Q', '2026-04-30')]
    assert filed(monkeypatch, {'Revenues': wrong}, 'annual')['2025-12-31']['revenue'] == 460
    loss = year(2025, (700, 50, -160, 10)) + [('2025-01-01', '2025-03-31', -160, '10-Q', '2026-10-31'), ('2025-07-01', '2025-09-30', -160, '10-Q', '2026-10-31')]
    assert filed(monkeypatch, {'NetIncomeLoss': loss})['2025-03-31']['netIncome'] == 700


def test_the_last_quarter_takes_its_year_and_nine_months_on_one_basis(monkeypatch):
    # Occidental: the 10-K of 2025 leaves the chemicals out, and restates 2024; the 10-Q of September still had them.
    old = year(2024, (100, 100, 100, 100)) + [(s.replace('2024', '2024'), e, v, '10-Q', '2025-10-31') for s, e, v, *_ in year(2024, (100, 100, 100))[2:]]
    now = year(2025, (100, 100, 100)) + [('2025-01-01', '2025-12-31', 330, '10-K', '2026-02-15'), ('2024-01-01', '2024-12-31', 320, '10-K', '2026-02-15')]
    assert filed(monkeypatch, {'Revenues': old + now}).get('2025-12-31', {}).get('revenue') is None  # 30 would be neither
    later = year(2025, (80, 82, 84), filed_in=2026)
    rows = filed(monkeypatch, {'Revenues': old + now + later})
    assert rows['2025-12-31']['revenue'] == 84 and rows['2025-12-31']['ttm']['revenue'] == 330
    assert rows['2025-12-31']['yearAgo']['revenue'] is None  # the last quarter of 2024 still has them


def test_a_change_of_basis_says_what_the_year_before_compares_with(monkeypatch):
    # Becton Dickinson: the years are restated in the next 10-K, so the last quarter has a year before on its own basis.
    first = year(2024, (100, 100, 100, 100)) + year(2025, (100, 100, 100, 100)) + year(2024, (100, 100, 100, 100), filed_in=2025)
    next_year = year(2026, (85, 86, 87, 88)) + year(2025, (80, 81, 82, 83), filed_in=2026)
    rows = filed(monkeypatch, {'Revenues': first + next_year, 'NetIncomeLoss': year(2024, (9, 9, 9, 9)) + year(2025, (9, 9, 9, 9)) + year(2026, (9, 9, 9, 9))})
    assert rows['2026-12-31']['yearAgo'] == {'revenue': 83, 'ebitda': None, 'netIncome': 9}
    # The quarter that was restated has nothing to compare with: no report gives its year before on that basis.
    assert rows['2025-09-30']['revenue'] == 82 and rows['2025-09-30']['yearAgo']['revenue'] is None
    assert 'yearAgo' not in rows['2026-09-30']
    assert rows['2026-09-30']['scope'] != rows['2024-09-30']['scope'] and rows['2025-09-30']['scope'] == rows['2026-09-30']['scope']
    table = asset_market._year_ago(rows['2025-09-30']['yearAgo'])
    assert table['revenue'] is None and table['netMargin'] is None and table['netIncome'] == 9


def test_the_part_of_the_common_shares_stands_in_for_a_net_income_not_tagged(monkeypatch):
    common = 'NetIncomeLossAvailableToCommonStockholdersBasic'
    assert filed(monkeypatch, {common: year(2025, (10, 11, 12, 13))})['2025-12-31']['netIncome'] == 13  # Booking, Viatris
    # With preferred dividends between the two, it doesn't fill the periods the net income lacks.
    apart = filed(monkeypatch, {common: year(2025, (10, 11, 12, 13)), 'NetIncomeLoss': year(2025, (15, 16, 17, 18))[1:]})
    assert apart['2025-06-30']['netIncome'] == 16 and apart.get('2025-03-31', {}).get('netIncome') is None


def test_a_change_of_fiscal_year_leaves_no_quarter_out(monkeypatch):
    # Ferguson moved from July to December: its 10-KT has five months, and the same five a year before.
    entries = [('2024-08-01', '2025-07-31', 1000, '10-KT', '2026-02-27'), ('2024-08-01', '2024-12-31', 400, '10-KT', '2026-02-27'),
               ('2025-08-01', '2025-12-31', 440, '10-KT', '2026-02-27'), ('2025-05-01', '2025-07-31', 270, '10-Q', '2025-09-01'),
               ('2025-01-01', '2025-03-31', 240, '10-Q', '2026-05-05'), ('2025-04-01', '2025-06-30', 260, '10-Q', '2026-08-05'),
               ('2025-07-01', '2025-09-30', 265, '10-Q', '2026-11-05'), ('2025-01-01', '2025-09-30', 765, '10-Q', '2026-11-05'),
               ('2026-01-01', '2026-03-31', 250, '10-Q', '2026-05-05'), ('2024-08-01', '2025-07-31', 1000, '10-K', '2025-09-25')]
    rows = filed(monkeypatch, {'Revenues': entries})
    assert rows['2025-12-31']['revenue'] == 1000 + 440 - 400 - 765
    assert [(rows[e]['fiscalYear'], rows[e]['fiscalQuarter']) for e in ('2025-09-30', '2025-12-31', '2026-03-31')] == [(2025, 3), (2025, 4), (2026, 1)]
    assert list(filed(monkeypatch, {'Revenues': entries}, 'annual')) == ['2025-07-31']  # no company year closed in December


@pytest.mark.parametrize('years, name', [((2023, 2024, 2025), 2025), ((2024, 2025, 2026), 2026), ((2024, 2024, 2025), 2026)])
def test_a_year_ending_in_january_has_the_companys_own_name(monkeypatch, years, name):
    # Home Depot's fiscal 2025 ended in February of 2026, Nvidia's fiscal 2026 in January of it; a few wrong reports prove nothing.
    entries = [(f'{y - 1}-02-01', f'{y}-01-31', 400, '10-K', f'{y}-03-20', fy) for y, fy in zip((2024, 2025, 2026), years)]
    entries += [('2025-11-01', '2026-01-31', 100, '10-K', '2026-03-20', years[-1])]
    entries += [(f'{y}-02-01', f'{y}-04-30', 100, '10-Q', f'{y}-05-20', y + (name == 2026)) for y in (2023, 2024, 2025)]
    row = filed(monkeypatch, {'NetIncomeLoss': entries})['2026-01-31']
    assert (row['fiscalYear'], row['fiscalQuarter']) == (name, 4)
