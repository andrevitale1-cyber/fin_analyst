from datetime import date
import json

import favorite_cards


def test_newest_analysis_is_the_latest_quarter_then_the_latest_saved():
    rows = [(10, 'WEG', '2026', '2T'), (11, 'wege3', '2026', '3T'), (9, 'WEGE3', '2026', '3T'), (12, 'Petrobras', '2026', '1T'),
            (13, 'Apple Inc. (AAPL)', '2026', 'x')]
    assert favorite_cards.newest_analyses(rows, ['WEGE3', 'PETR4', 'AAPL']) == {'WEGE3': (2026, 3, 11), 'PETR4': (2026, 1, 12)}


def test_score_is_the_saved_overall_score_from_1_to_5():
    assert favorite_cards.score_of(json.dumps({'data': {'nota_geral': 4.5}})) == 4.5
    assert favorite_cards.score_of(json.dumps({'data': {'nota_geral': 0}})) is None
    assert favorite_cards.score_of(json.dumps({'data': {'nota_geral': True}})) is None
    assert favorite_cards.score_of('not json') is None and favorite_cards.score_of(None) is None


def test_brapi_calendar_gives_the_newest_published_and_the_nearest_expected_results():
    items = [
        {'tickers': ['WEGE3'], 'fiscalYear': 2026, 'fiscalPeriod': 'Q2', 'status': 'published', 'reportedDate': '2026-07-23', 'date': '2026-07-22'},
        {'tickers': ['WEGE3'], 'fiscalYear': 2026, 'fiscalPeriod': 'Q3', 'status': 'published', 'reportedDate': '2026-10-22'},
        {'tickers': ['WEGE3'], 'fiscalYear': 2026, 'fiscalPeriod': 'FY', 'status': 'scheduled', 'date': '2027-02-24', 'dateStatus': 'confirmed'},
        {'tickers': ['WEGE3'], 'fiscalYear': 2027, 'fiscalPeriod': 'Q1', 'status': 'scheduled', 'date': '2027-04-28', 'dateStatus': 'estimated'},
        {'tickers': ['TIMS3'], 'fiscalYear': 2026, 'fiscalPeriod': 'Q3', 'status': 'published', 'reportedDate': '2026-11-09'},
        {'tickers': ['PETR4'], 'fiscalYear': 2026, 'fiscalPeriod': 'Q4', 'status': 'scheduled', 'date': None},
    ]
    assert favorite_cards.brapi_dates(items, ['WEGE3', 'PETR4']) == {'WEGE3': {
        'last': {'year': 2026, 'quarter': 3, 'date': '2026-10-22'},
        'next': {'year': 2026, 'quarter': 4, 'date': '2027-02-24', 'estimated': False}}}


def test_sec_dates_estimate_the_next_release_from_last_years_calendar():
    days = [date(2025, 10, 30), date(2026, 1, 29), date(2026, 4, 30), date(2026, 7, 30), date(2026, 10, 29)]
    dates = favorite_cards.sec_dates(days, date(2026, 12, 21))
    assert dates['last'] == {'date': '2026-10-29'}
    # The release after 30 Oct 2025 came on 29 Jan 2026 (a Thursday); 52 weeks on is Thursday 28 Jan 2027.
    assert dates['next'] == {'date': '2027-01-28', 'estimated': True}
    # Without a year of history, or when the guess has already passed, there is no next date.
    assert 'next' not in favorite_cards.sec_dates(days[-2:], date(2026, 12, 21))
    assert 'next' not in favorite_cards.sec_dates(days, date(2027, 2, 1))
    assert favorite_cards.sec_dates([], date(2026, 12, 21)) == {}


def test_overview_joins_favorites_scores_and_dates(monkeypatch):
    monkeypatch.setattr(favorite_cards.asset_page, 'favorites', lambda user: {'favorites': [{'symbol': 'WEGE3', 'name': 'WEG'}, {'symbol': 'AAPL', 'name': 'Apple'}]})
    monkeypatch.setattr(favorite_cards, 'analyses', lambda user, symbols: {'WEGE3': {'year': 2026, 'quarter': 3, 'analysisId': 7, 'score': 4}})
    monkeypatch.setattr(favorite_cards, 'result_dates', lambda symbols, today: {'WEGE3': {'last': {'date': '2026-10-22'}}})
    assert favorite_cards.overview('u1', date(2026, 12, 21)) == {'favorites': [
        {'symbol': 'WEGE3', 'name': 'WEG', 'analysis': {'year': 2026, 'quarter': 3, 'analysisId': 7, 'score': 4}, 'last': {'date': '2026-10-22'}, 'next': None},
        {'symbol': 'AAPL', 'name': 'Apple', 'analysis': None, 'last': None, 'next': None}]}
    monkeypatch.setattr(favorite_cards.asset_page, 'favorites', lambda user: {'favorites': []})
    assert favorite_cards.overview('u1') == {'favorites': []}


def test_result_dates_fall_back_to_dated_releases_and_cache_per_symbol(monkeypatch):
    favorite_cards._dates.clear()
    calls = []
    monkeypatch.setattr(favorite_cards, 'b3_dates', lambda symbols, today: calls.append(symbols) or {'WEGE3': {'next': {'date': '2027-02-24'}}})
    monkeypatch.setattr(favorite_cards, 'us_dates', lambda symbol, today: {})
    monkeypatch.setattr(favorite_cards.portfolio, 'released_results', lambda symbols: [
        {'symbol': 'WEGE3', 'year': 2026, 'quarter': 3, 'date': '2026-10-22'}, {'symbol': 'AAPL', 'year': 2026, 'quarter': 4, 'date': None}])
    found = favorite_cards.result_dates(['WEGE3', 'AAPL'], date(2026, 12, 21))
    assert found == {'WEGE3': {'next': {'date': '2027-02-24'}, 'last': {'year': 2026, 'quarter': 3, 'date': '2026-10-22'}}, 'AAPL': {}}
    favorite_cards.result_dates(['WEGE3'], date(2026, 12, 21))
    assert calls == [['WEGE3']]
    favorite_cards._dates.clear()


def test_a_visit_reads_the_sec_for_a_bounded_number_of_us_favorites(monkeypatch):
    favorite_cards._dates.clear()
    looked = []
    monkeypatch.setattr(favorite_cards, 'b3_dates', lambda symbols, today: {})
    monkeypatch.setattr(favorite_cards, 'us_dates', lambda symbol, today: looked.append(symbol) or {'last': {'date': '2026-10-29'}})
    monkeypatch.setattr(favorite_cards.portfolio, 'released_results', lambda symbols: [])
    symbols = [f'US{chr(65 + i)}' for i in range(favorite_cards.US_LOOKUPS + 3)]
    found = favorite_cards.result_dates(symbols, date(2026, 12, 21))
    assert len(looked) == favorite_cards.US_LOOKUPS and len(found) == favorite_cards.US_LOOKUPS
    favorite_cards.result_dates(symbols, date(2026, 12, 21))
    assert sorted(looked[favorite_cards.US_LOOKUPS:]) == symbols[favorite_cards.US_LOOKUPS:]
    favorite_cards._dates.clear()
