"""Operating KPIs by quarter (stores, ARR, occupancy...), each number copied from a company's official release.

data/operating_kpis.json keeps the sentence every number came from, so it can be checked again."""
import json
import re
from pathlib import Path

from company_match import CLASSES
from portfolio import B3

DATA = json.loads((Path(__file__).parent / 'data' / 'operating_kpis.json').read_text(encoding='utf-8'))
_BY_ROOT = {symbol[:4]: symbol for symbol in DATA if B3.fullmatch(symbol)}
FREE_QUARTERS = 3
FIELDS = ('id', 'pt', 'en', 'unit', 'currency', 'unitLabel', 'chart', 'goodUp', 'rounded', 'notePt', 'noteEn')
# A quarter the company never put a number on has none; yoy is the change over a year as the release states it.
POINT = ('year', 'quarter', 'value')


def source_symbol(symbol):
    """The ticker the company's KPIs are kept under: every class of share shows the same ones (ITUB3 and ITUB4)."""
    if B3.fullmatch(symbol):
        return _BY_ROOT.get(symbol[:4])
    plain = re.sub('[.-]', '', symbol)  # "BRK.B" and "BRK-B" are one ticker
    return next((s for s in DATA if s.replace('.', '') in (plain, CLASSES.get(plain))), None)


def series(symbol, premium):
    """{'kpis', 'limited'}: the free plan sees the company's newest quarters, the same ones for every KPI."""
    found = (DATA.get(source_symbol(symbol)) or {}).get('kpis') or []
    quarters = sorted({(p['year'], p['quarter']) for kpi in found for p in kpi['points']})
    held = not premium and len(quarters) > FREE_QUARTERS
    shown = set(quarters[-FREE_QUARTERS:] if held else quarters)
    kpis = []
    for kpi in found:
        points = [{k: p[k] for k in (*POINT, *(() if held else ('yoy',))) if k in p} for p in kpi['points'] if (p['year'], p['quarter']) in shown]
        if points:
            kpis.append({**{k: kpi.get(k) for k in FIELDS}, 'points': points})
    return {'kpis': kpis, 'limited': {'shown': FREE_QUARTERS, 'total': len(quarters)} if held else None}


def document(symbol, quarter):
    """Where a quarter's numbers were read, for one whose release isn't kept yet."""
    points = [p for kpi in (DATA.get(source_symbol(symbol)) or {}).get('kpis') or [] for p in kpi['points']]
    return next((p['url'] for p in points if (p['year'], p['quarter']) == quarter and p.get('url') and p.get('source') != 'call'), None)
