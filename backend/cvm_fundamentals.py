"""Quarterly statements and share counts from CVM open data (ITR and DFP), for B3 issuers whose statements
brapi's plan does not serve. Reading the yearly archives takes a while, so the work runs in the background and
callers see None until it is done."""
import csv
from datetime import date
import io
import logging
import re
import threading
import time
import unicodedata
import zipfile

import requests

logger = logging.getLogger('uvicorn.error')
_lock = threading.Lock()
_work = threading.Semaphore(1)  # one issuer at a time: each read walks several large CSVs
_cache, _running = {}, set()
READY_SECONDS, MISS_SECONDS = 12 * 3600, 1800


def _plain(text):
    return unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().upper().strip()


def _number(row):
    try:
        value = float(row['VL_CONTA'])
    except (KeyError, TypeError, ValueError):
        return None
    return value * (1000 if row.get('ESCALA_MOEDA') == 'MIL' else 1)


def _level(code):
    return code.count('.')


def _field(statement, code, desc):
    """Which line of the page a CVM account feeds, by its code and its standard description."""
    level = _level(code)
    if statement == 'DRE':
        if code == '3.01':
            return 'revenue'
        if code == '3.03' and 'RESULTADO BRUTO' in desc:
            return 'grossProfit'
        if level == 1 and 'ANTES DO RESULTADO FINANCEIRO' in desc:
            return 'ebit'
        if level == 1 and desc.startswith('LUCRO') and 'PERIODO' in desc:
            return 'netTotal'
        if level == 2 and 'CONTROLADORA' in desc and code.startswith(('3.11.', '3.09.', '3.10.', '3.13.', '3.15.')) and 'NAO' not in desc:
            return 'netParent'
        if code.startswith('3.99.01.') and level == 3:
            return 'eps'
    elif statement == 'BPA':
        if code == '1':
            return 'assets'
        if code == '1.01' and 'CIRCULANTE' in desc:
            return 'currentAssets'
        if code == '1.01.01' and 'CAIXA' in desc:
            return 'cash'
    elif statement == 'BPP':
        if level == 1 and 'PATRIMONIO LIQUIDO' in desc:
            return 'equityTotal'
        if level == 2 and 'NAO CONTROLADORES' in desc and code.startswith('2.0'):
            return 'minority'
        if code == '2.01' and 'CIRCULANTE' in desc:
            return 'currentLiabilities'
        if level == 2 and code.startswith(('2.01.', '2.02.')) and 'EMPRESTIMOS E FINANCIAMENTOS' in desc:
            return 'debt'
    elif statement == 'DFC_MI':
        if level == 3 and code.startswith('6.01.01.') and ('DEPRECIA' in desc or 'AMORTIZA' in desc) and 'AMORTIZACAO DE' not in desc:
            return 'da'
    return None


FLOWS = ('revenue', 'grossProfit', 'ebit', 'netTotal', 'netParent', 'da')
SUMMED = ('debt', 'da')


def _rows(zipped, name):
    if name not in zipped.namelist() or zipped.getinfo(name).file_size > 600_000_000:
        return
    with zipped.open(name) as stream:
        yield from csv.DictReader(io.TextIOWrapper(stream, encoding='utf-8-sig', errors='replace'), delimiter=';')


def _ours(row, digits, code):
    if digits and re.sub(r'\D', '', row.get('CNPJ_CIA') or '') == digits:
        return True
    raw = (row.get('CD_CVM') or '').strip()
    return bool(code and raw.isdigit() and int(raw) == code)


def _read(zipped, kind, year, digits, code, ytd, stocks, shares):
    prefix = f'{kind}_cia_aberta'
    filings = {}
    for row in _rows(zipped, f'{prefix}_{year}.csv'):
        if _ours(row, digits, code):
            version = int(row.get('VERSAO') or 0)
            filings[row.get('DT_REFER', '')] = max(version, filings.get(row.get('DT_REFER', ''), 0))
    if not filings:
        return
    for statement in ('DRE', 'BPA', 'BPP', 'DFC_MI'):
        for scope in ('con', 'ind'):  # holdings may file only individual statements
            seen = False
            for row in _rows(zipped, f'{prefix}_{statement}_{scope}_{year}.csv'):
                ref, end = row.get('DT_REFER', ''), row.get('DT_FIM_EXERC', '')
                if not _ours(row, digits, code) or filings.get(ref) != int(row.get('VERSAO') or 0) or end != ref:
                    continue  # comparatives from other periods come from those periods' own filings
                seen = True
                if statement in ('DRE', 'DFC_MI') and row.get('DT_INI_EXERC', '') != end[:4] + '-01-01':
                    continue  # flows are read year to date and turned into quarters below
                field = _field(statement, row.get('CD_CONTA', ''), _plain(row.get('DS_CONTA')))
                value = _number(row) if field != 'eps' else _eps(row)
                if not field or value is None:
                    continue
                bucket = (ytd if statement in ('DRE', 'DFC_MI') else stocks).setdefault(end, {})
                if field in SUMMED:
                    bucket[field] = bucket.get(field, 0) + value
                elif field == 'eps':
                    bucket.setdefault('eps', value)  # the first class listed (ON) when both are
                else:
                    bucket[field] = value
            if seen:
                break
    for row in _rows(zipped, f'{prefix}_composicao_capital_{year}.csv'):
        ref = row.get('DT_REFER', '')
        if not _ours(row, digits, code) or filings.get(ref) != int(row.get('VERSAO') or 0):
            continue
        count = _shares(row)
        if count:
            shares[ref] = count


def _eps(row):
    try:
        return float(row['VL_CONTA'])  # per share whatever the statement's scale
    except (KeyError, TypeError, ValueError):
        return None


def _shares(row):
    """Shares outstanding (issued less treasury) of each class, ON and PN, and in all."""
    def count(cls, kind):
        value = next((v for k, v in row.items() if k and re.fullmatch(rf'QT_ACAO_{cls}\w*_{kind}\w*', k)), None)
        try:
            return float(value) if value not in (None, '') else None
        except ValueError:
            return None
    out = {}
    for name, cls in (('on', 'ORDIN'), ('pn', 'PREF')):
        issued, treasury = count(cls, 'CAP'), count(cls, 'TESOURO')
        out[name] = max(issued - (treasury or 0), 0) if issued is not None else None
    out['total'] = (out['on'] or 0) + (out['pn'] or 0)
    if out['total'] > 0:
        return out
    issued, treasury = count('TOTAL', 'CAP'), count('TOTAL', 'TESOURO')
    return {'on': None, 'pn': None, 'total': issued - (treasury or 0)} if issued and issued > (treasury or 0) else None


def _quarterly(ytd):
    """Quarter values from year-to-date ones: each quarter is its total less the quarter before it in the same year."""
    out = {}
    for end, values in ytd.items():
        day = date.fromisoformat(end)
        if day.month not in (3, 6, 9, 12):
            continue
        previous = None if day.month == 3 else ytd.get(date(day.year, day.month - 3, 30 if day.month - 3 in (6, 9) else 31).isoformat())
        if day.month != 3 and previous is None:
            continue
        out[end] = {f: (values[f] - previous[f] if previous is not None else values[f])
                    for f in FLOWS if f in values and (previous is None or f in previous)}
        if 'eps' in values:
            out[end]['_ytdEps'] = values['eps']
            out[end]['_ytdNet'] = values.get('netParent', values.get('netTotal'))
    return out


def quarters(cvm_code, cnpj, today=None):
    """Quarter rows in asset_market's shape, oldest first, from this and last year's ITR and DFP archives."""
    from agents import cvm_itr
    import cvm_financials
    today = today or date.today()
    digits = re.sub(r'\D', '', str(cnpj or ''))
    code = int(cvm_code) if str(cvm_code or '').strip().isdigit() else None
    if len(digits) != 14 and not code:
        return [], True
    ytd, stocks, shares, complete = {}, {}, {}, True
    for year in (today.year - 1, today.year):
        for kind, opener in (('dfp', cvm_financials.archive), ('itr', cvm_itr._archive)):
            try:
                with opener(year) as zipped:
                    _read(zipped, kind, year, digits, code, ytd, stocks, shares)
            except (requests.RequestException, ValueError, OSError, zipfile.BadZipFile, csv.Error) as exc:
                # A year CVM hasn't published yet answers 404; anything else leaves the read incomplete.
                status = getattr(getattr(exc, 'response', None), 'status_code', None)
                complete = complete and status == 404
                logger.info('cvm_fundamentals kind=%s year=%s outcome=unavailable reason=%s', kind, year, status or type(exc).__name__)
    flows = _quarterly(ytd)
    rows = []
    for end in sorted(set(flows) | set(stocks)):
        f, s = flows.get(end, {}), stocks.get(end, {})
        classes = dict(shares.get(end) or {})
        count = classes.get('total')
        net = f.get('netParent', f.get('netTotal'))
        # Some filers state the share count in thousands; the year-to-date EPS tells which.
        if count and f.get('_ytdEps') and f.get('_ytdNet'):
            implied = f['_ytdNet'] / f['_ytdEps']
            if implied > 0 and 500 < implied / count < 2000:
                classes = {k: v * 1000 if v else v for k, v in classes.items()}
                count = classes['total']
        equity = s.get('equityTotal') - (s.get('minority') or 0) if s.get('equityTotal') is not None else None
        ebitda = f['ebit'] + f['da'] if f.get('ebit') is not None and f.get('da') is not None else None
        rows.append({'end': date.fromisoformat(end), 'revenue': f.get('revenue'), 'grossProfit': f.get('grossProfit'),
                     'ebit': f.get('ebit'), 'ebitda': ebitda, 'netIncome': net,
                     'eps': net / count if net is not None and count else None,
                     'assets': s.get('assets'), 'equity': equity, 'currentAssets': s.get('currentAssets'),
                     'currentLiabilities': s.get('currentLiabilities'), 'cash': s.get('cash'), 'debt': s.get('debt'),
                     'shares': count, 'sharesOn': classes.get('on'), 'sharesPn': classes.get('pn')})
    return rows, complete


def _load(symbol):
    rows, complete = [], False
    try:
        with _work:
            import release_pipeline
            identity = release_pipeline.issuer_identity(symbol)
            if identity.get('cvm') or identity.get('cnpj'):
                rows, complete = quarters(identity.get('cvm'), identity.get('cnpj'))
        logger.info('cvm_fundamentals issuer=%s outcome=%s quarters=%s', symbol, 'found' if rows else 'not_found', len(rows))
    except Exception:  # a background read must never take the page down
        logger.exception('cvm_fundamentals issuer=%s outcome=error', symbol)
    finally:
        with _lock:
            if len(_cache) > 500:
                _cache.clear()
            # A read that missed an archive is kept briefly, so the next visit tries the archives again.
            _cache[symbol] = (time.monotonic() + (READY_SECONDS if rows and complete else MISS_SECONDS), rows)
            _running.discard(symbol)


def rows_for(symbol):
    """The issuer's quarters, or None while they are being read (the first call starts the read)."""
    with _lock:
        cached = _cache.get(symbol)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        if symbol in _running:
            return None
        _running.add(symbol)
    threading.Thread(target=_load, args=(symbol,), daemon=True, name=f'cvm-{symbol}').start()
    return None


def pending(symbol):
    with _lock:
        return symbol in _running
