import asyncio
import itertools
import re

import asset_page
import operating_kpis

SCALES = (1, 1e2, 1e3, 1e6, 1e9, 1e12)
FLAT = re.compile(r'(?<!\S)\(?[-–—]{1,2}\)?(?=\s*%|\s*\||\s|$)|\b(flat|unchanged|stable|neutral|even|in line|none|zero)\b', re.I)  # how a release writes no change


def written(quote):
    """Every number in a sentence, read with either decimal mark: 1.234,5 and 1,234.5."""
    out = set()
    for raw in re.findall(r'\d[\d.,]*|(?<![\d.])\.\d+', quote):
        raw = raw.rstrip('.,')
        for thousands, decimal in (('.', ','), (',', '.')):
            try:
                out.add(float(raw.replace(thousands, '').replace(decimal, '.')))
            except ValueError:
                pass
    return out


def stated(value, quote, unit):
    """Whether the sentence carries the number: in thousands or millions for an amount, in basis points for a rate."""
    scales = SCALES if unit in ('money', 'count') else (*SCALES, 1e-3, 1e-6) if unit == 'volume' else (1, .01) if re.search(r'basis points|bps', quote, re.I) else (1,)
    found = {n * s for n in written(quote) for s in scales}
    return any(abs(abs(value) - n) <= max(1e-9, n * 1e-9) for n in found) or value == 0 and bool(FLAT.search(quote))


def test_every_number_is_in_the_sentence_it_came_from():
    for symbol, company in operating_kpis.DATA.items():
        for kpi in company['kpis']:
            where = f"{symbol} {kpi['id']}"
            periods = [(p['year'], p['quarter']) for p in kpi['points']]
            assert len(periods) >= 4 and periods == sorted(set(periods)), where
            assert kpi['pt'] and kpi['en'] and kpi['chart'] in ('bar', 'line') and kpi['unit'] in ('count', 'pct', 'money', 'volume'), where
            assert (kpi['unit'] == 'money') == bool(kpi['currency']), where
            for p in kpi['points']:
                assert p['quote'] and re.fullmatch(r'\d{4}Q[1-4]', p['release']), f"{where} {p}"
                assert 'yoy' not in p or abs(p['yoy']) in written(p['yoyQuote']), f"{where} {p}"
                assert all(p[k].startswith('https://') for k in ('url', 'url2', 'yoyUrl', 'yoyUrl2') if k in p), f"{where} {p}"
                if p.get('source') == 'call':  # said by the company's executives: two transcripts carry the sentence
                    assert p['url'] != p['url2'], f"{where} {p}"
                assert stated(p['value'], p['quote'], kpi['unit']), f"{where} {p}"


def quarter(p):
    return p['year'] * 4 + p['quarter'] - 1


def test_no_quarter_is_empty_and_no_yoy_is_missing_without_a_reason():
    """New numbers that leave a hole, or that forget the year before, fail here. A quarter the company never published
    goes under "missing", with the reason and the documents that were read."""
    for symbol, company in operating_kpis.DATA.items():
        for kpi in company['kpis']:
            missing = {int(q[:4]) * 4 + int(q[5]) - 1: why for q, why in kpi.get('missing', {}).items()}
            points = {quarter(p): p for p in kpi['points']}
            assert all(why['pt'] and why['en'] and why['looked'] for why in missing.values()), f"{symbol} {kpi['id']}"
            assert not missing.keys() & points.keys(), f"{symbol} {kpi['id']}"
            slots = list(range(min(points), max(points) + 1))
            compared = [q in points and ('yoy' in points[q] or not kpi.get('rounded') and q - 4 in points) for q in slots]
            # As on the chart: the quarters before the first one with a year to compare with are only what it compares with.
            start = compared.index(True) if True in compared and len(slots) - compared.index(True) >= 4 else 0
            for q, has in list(zip(slots, compared))[start:]:
                where = f"{symbol} {kpi['id']} {q // 4}Q{q % 4 + 1}"
                assert q in points or q in missing, f'{where} is empty: find the number, or say under "missing" why there is none'
                # A series can't be taken further back than a quarter that is missing.
                assert has or q not in points or any(m >= q - 4 for m in missing), f'{where} has no YoY: add the same quarter of the year before'


def test_no_kpi_repeats_what_the_others_show():
    """Every card already draws its YoY, so the growth of an amount shown, or the plain sum of two, tells nothing new."""
    for symbol, company in operating_kpis.DATA.items():
        amounts = {k['id']: {quarter(p): p['value'] for p in k['points']} for k in company['kpis'] if k['unit'] != 'pct'}
        rates = {k['id']: {quarter(p): p['value'] for p in k['points']} for k in company['kpis'] if k['unit'] == 'pct'}
        for name, amount in amounts.items():
            growth = {q: (v / amount[q - 4] - 1) * 100 for q, v in amount.items() if amount.get(q - 4)}
            for rate, values in rates.items():
                if rate == 'sameStoreSales' and name in ('stores', 'salesPerStore'):
                    continue  # asked for together: they part when the company opens stores
                gaps = [abs(growth[q] - values[q]) for q in growth.keys() & values.keys()]
                assert len(gaps) < 3 or max(gaps) > 1.5, f'{symbol} {rate} is the YoY of {name}'
            for a, b in itertools.combinations([k for k in amounts if k != name], 2):
                both = amount.keys() & amounts[a].keys() & amounts[b].keys()
                assert len(both) < 4 or any(abs(amounts[a][q] + amounts[b][q] - amount[q]) > abs(amount[q]) * .005 for q in both), f'{symbol} {name} = {a} + {b}'


def test_every_share_class_shows_the_company_kpis():
    assert operating_kpis.source_symbol('ITUB4') == operating_kpis.source_symbol('ITUB3') == 'ITUB3'
    assert operating_kpis.source_symbol('GOOG') == 'GOOGL'
    assert operating_kpis.source_symbol('FOX') == 'FOXA' and operating_kpis.source_symbol('NWS') == 'NWSA'
    assert {operating_kpis.source_symbol(s) for s in ('BRK.B', 'BRK-B', 'BRK.A', 'BRK-A')} == {'BRK.B'}
    assert operating_kpis.source_symbol('RBRK') == 'RBRK' and operating_kpis.source_symbol('XXXX3') is None
    assert operating_kpis.series('XXXX3', True) == {'kpis': [], 'limited': None}


def test_free_plan_sees_the_same_newest_quarters_in_every_kpi(monkeypatch):
    point = lambda q: {'year': 2026, 'quarter': q, 'value': q, 'quote': str(q), 'release': f'2026Q{q}'}
    kpi = lambda name, quarters: {'id': name, 'points': [point(q) for q in quarters]}
    # The second one stopped in the first quarter, which the free plan doesn't show, so it stays out.
    monkeypatch.setitem(operating_kpis.DATA, 'TEST', {'kpis': [kpi('stores', (1, 2, 3, 4)), kpi('old', (1,))]})
    free = operating_kpis.series('TEST', False)
    assert [(k['id'], [p['quarter'] for p in k['points']]) for k in free['kpis']] == [('stores', [2, 3, 4])]
    assert free['limited'] == {'shown': 3, 'total': 4} and 'quote' not in str(free)
    full = operating_kpis.series('TEST', True)
    assert len(full['kpis']) == 2 and full['limited'] is None


def test_the_growth_a_company_states_goes_to_premium_only(monkeypatch):
    points = [{'year': 2026, 'quarter': q, 'value': 2.5e9, 'yoy': 20 + q, 'yoyQuote': '', 'quote': '', 'release': ''} for q in (1, 2, 3, 4)]
    monkeypatch.setitem(operating_kpis.DATA, 'TEST', {'kpis': [{'id': 'arr', 'rounded': True, 'points': points}]})
    assert operating_kpis.series('TEST', True)['kpis'][0]['points'][0] == {'year': 2026, 'quarter': 1, 'value': 2.5e9, 'yoy': 21}
    assert 'yoy' not in operating_kpis.series('TEST', False)['kpis'][0]['points'][0]


def test_route_cuts_only_the_free_plan_and_links_the_release(monkeypatch):
    monkeypatch.setattr(asset_page, 'unlimited_analyses', lambda user: False)
    monkeypatch.setattr(asset_page, 'released', lambda symbol: {(2026, 3): f'https://ri.example/{symbol}'})
    monkeypatch.setattr(asset_page, 'plan_for', lambda user: 'free')
    free = asyncio.run(asset_page.kpis('itub4', 'u'))
    assert free['limited'] and free['releaseUrl'] == 'https://ri.example/ITUB3'
    monkeypatch.setattr(asset_page, 'plan_for', lambda user: 'premium')
    assert len(asyncio.run(asset_page.kpis('ITUB4', 'u'))['kpis'][0]['points']) == len(operating_kpis.DATA['ITUB3']['kpis'][0]['points']) > 8
