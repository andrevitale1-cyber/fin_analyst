import asyncio
import re

import asset_page
import operating_kpis

SCALES = (1, 1e2, 1e3, 1e6, 1e9, 1e12)


def written(quote):
    """Every number in a sentence, read with either decimal mark: 1.234,5 and 1,234.5."""
    out = set()
    for raw in re.findall(r'\d[\d.,]*', quote):
        raw = raw.rstrip('.,')
        for thousands, decimal in (('.', ','), (',', '.')):
            try:
                out.add(float(raw.replace(thousands, '').replace(decimal, '.')))
            except ValueError:
                pass
    return out


def test_every_number_is_in_the_sentence_it_came_from():
    for symbol, company in operating_kpis.DATA.items():
        for kpi in company['kpis']:
            where = f"{symbol} {kpi['id']}"
            periods = [(p['year'], p['quarter']) for p in kpi['points']]
            assert len(periods) >= 4 and periods == sorted(set(periods)), where
            assert kpi['pt'] and kpi['en'] and kpi['chart'] in ('bar', 'line') and kpi['unit'] in ('count', 'pct', 'money', 'volume'), where
            assert (kpi['unit'] == 'money') == bool(kpi['currency']), where
            for p in kpi['points']:
                found = {n * s for n in written(p['quote']) for s in (SCALES if kpi['unit'] != 'pct' else (1,))}
                assert any(abs(abs(p['value']) - n) <= max(1e-9, n * 1e-9) for n in found), f"{where} {p}"


def test_every_share_class_shows_the_company_kpis():
    assert operating_kpis.source_symbol('ITUB4') == operating_kpis.source_symbol('ITUB3') == 'ITUB3'
    assert operating_kpis.source_symbol('GOOG') == 'GOOGL'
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


def test_route_cuts_only_the_free_plan_and_links_the_release(monkeypatch):
    monkeypatch.setattr(asset_page, 'unlimited_analyses', lambda user: False)
    monkeypatch.setattr(asset_page, 'released', lambda symbol: {(2026, 3): f'https://ri.example/{symbol}'})
    monkeypatch.setattr(asset_page, 'plan_for', lambda user: 'free')
    free = asyncio.run(asset_page.kpis('itub4', 'u'))
    assert free['limited'] and free['releaseUrl'] == 'https://ri.example/ITUB3'
    monkeypatch.setattr(asset_page, 'plan_for', lambda user: 'premium')
    assert len(asyncio.run(asset_page.kpis('ITUB4', 'u'))['kpis'][0]['points']) == 8
