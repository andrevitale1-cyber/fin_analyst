import requests
import pytest
from datetime import date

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
    assert sec_statements._debt(10, 5, 100, None) == 115
    assert sec_statements._debt(None, 5, None, 120) == 125
    assert sec_statements._debt(None, None, None, None) is None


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
