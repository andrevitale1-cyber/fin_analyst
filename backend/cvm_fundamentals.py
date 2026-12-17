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
_cache, _running, _partial = {}, set(), set()
READY_SECONDS, MISS_SECONDS, UNKNOWN_SECONDS = 12 * 3600, 1800, 120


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
        if level == 1 and desc.startswith('RESULTADO FINANCEIRO'):
            return 'financialResult'
        if level == 1 and desc.startswith('IMPOSTO DE RENDA'):
            return 'taxes'
        if level == 1 and 'OPERACOES DESCONTINUADAS' in desc and not desc.startswith('RESULTADO LIQUIDO DAS OPERACOES CONTINUADAS'):
            return 'discontinued'
        if level == 2 and code.startswith('3.06.') and desc.startswith('DESPESAS FINANCEIRAS'):
            return 'interestExpense'
    elif statement == 'BPA':
        if code == '1':
            return 'assets'
        if code == '1.01' and 'CIRCULANTE' in desc:
            return 'currentAssets'
        if code == '1.01.01' and 'CAIXA' in desc:
            return 'cash'
        if code == '1.01.04' and 'ESTOQUE' in desc:
            return 'inventories'
        if code == '1.02.03' and 'IMOBILIZADO' in desc:
            return 'ppe'
        if code.startswith('1.02.04.') and level == 3 and re.search(r'GOODWILL|AGIO', desc):
            return 'goodwill'
    elif statement == 'BPP':
        if level == 1 and 'PATRIMONIO LIQUIDO' in desc:
            return 'equityTotal'
        if level == 2 and 'NAO CONTROLADORES' in desc and code.startswith('2.0'):
            return 'minority'
        if code == '2.01' and 'CIRCULANTE' in desc:
            return 'currentLiabilities'
        if level == 2 and code.startswith(('2.01.', '2.02.')) and 'EMPRESTIMOS E FINANCIAMENTOS' in desc:
            return 'debt'
        if level == 2 and code.startswith(('2.03.', '2.07.', '2.08.')) and re.search(r'RESERVAS? DE LUCRO|LUCROS?( OU |/)PREJUIZOS? ACUMULADOS', desc):
            return 'retained'
    elif statement == 'DFC_MI':
        if level == 3 and code.startswith('6.01.01.') and ('DEPRECIA' in desc or 'AMORTIZA' in desc) and 'AMORTIZACAO DE' not in desc:
            return 'da'
        if code == '6.01':
            return 'operatingCash'
        if level == 2 and code.startswith('6.02.') and re.search(r'AQUISI|COMPRA|ADIC|INVESTIMENTO', desc) and re.search(r'IMOBILIZ|INTANG', desc):
            return 'capex'
        if level == 2 and code.startswith('6.03.') and re.search(r'DIVIDENDO|JUROS SOBRE (O )?CAPITAL', desc):
            return 'dividends'
        # Shares bought back: a purchase line, never a sale or a net movement of treasury shares.
        if level == 2 and code.startswith('6.03.') and re.search(r'RECOMPRA|(AQUISICAO|COMPRA)[A-Z ]*(ACOES|TESOURARIA)', desc) \
                and not re.search(r'ALIENACAO|VENDA|LIQUID', desc):
            return 'buyback'
        if level == 3 and code.startswith('6.01.01.') and re.search(r'BASEAD[OA]S? EM ACOES|OPCO(ES|OES) DE (COMPRA DE )?ACOES|PLANO DE (OPCOES|ACOES)|STOCK OPTION', desc):
            return 'sbc'
    return None


FLOWS = ('revenue', 'grossProfit', 'ebit', 'netTotal', 'netParent', 'da', 'financialResult', 'taxes', 'discontinued',
         'operatingCash', 'capex', 'dividends', 'interestExpense', 'buyback', 'sbc')
SUMMED = ('debt', 'da', 'capex', 'dividends', 'buyback', 'sbc', 'goodwill', 'retained')
OPTIONAL = ('capex', 'dividends', 'discontinued', 'buyback', 'sbc')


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


def _read(zipped, kind, year, digits, code, ytd, stocks, shares, earlier=None):
    """Read one archive's filings of the issuer into the given dicts.

    With earlier (a pair of dicts), an annual filing's comparative year, the year before it, is kept there too, so
    one archive gives two years."""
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
                if not _ours(row, digits, code) or filings.get(ref) != int(row.get('VERSAO') or 0):
                    continue
                if end == ref:
                    flows_to, stocks_to = ytd, stocks
                elif earlier is not None and ref[4:] == '-12-31' and end == f'{int(ref[:4]) - 1}-12-31':
                    flows_to, stocks_to = earlier
                else:
                    continue  # comparatives from other periods come from those periods' own filings
                seen = True
                if statement in ('DRE', 'DFC_MI') and row.get('DT_INI_EXERC', '') != end[:4] + '-01-01':
                    continue  # flows are read year to date and turned into quarters below
                account, desc = row.get('CD_CONTA', ''), _plain(row.get('DS_CONTA'))
                if statement == 'BPP' and account.startswith(('2.01.', '2.02.')) and 'ARRENDAMENTO' in desc and _number(row) is not None:
                    # Lease liabilities, kept by account so the debt can be shown with and without them.
                    stocks_to.setdefault(end, {}).setdefault('_leases', {})[account] = _number(row)
                field = _field(statement, account, desc)
                value = _number(row) if field != 'eps' else _eps(row)
                if not field or value is None:
                    continue
                bucket = (flows_to if statement in ('DRE', 'DFC_MI') else stocks_to).setdefault(end, {})
                if field == 'debt':
                    bucket.setdefault('_debtLines', {})[account] = value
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
        # Optional cash lines a quarter did not report were zero then; the core lines must be in both filings.
        out[end] = {f: (values[f] - previous.get(f, 0) if previous is not None else values[f])
                    for f in FLOWS if f in values and (previous is None or f in previous or f in OPTIONAL)}
        if 'eps' in values:
            out[end]['_ytdEps'] = values['eps']
            out[end]['_ytdNet'] = values.get('netParent', values.get('netTotal'))
    return out


def _issuer(cvm_code, cnpj):
    digits = re.sub(r'\D', '', str(cnpj or ''))
    code = int(cvm_code) if str(cvm_code or '').strip().isdigit() else None
    return (digits if len(digits) == 14 else '', code) if len(digits) == 14 or code else None


def _collect(issuer, archives):
    """Year-to-date flows, balances and share counts from the given (kind, year) archives, and whether all were read."""
    from agents import cvm_itr
    import cvm_financials
    openers = {'dfp': cvm_financials.archive, 'itr': cvm_itr._archive}
    ytd, stocks, shares, complete = {}, {}, {}, True
    for kind, year in archives:
        try:
            with openers[kind](year) as zipped:
                _read(zipped, kind, year, issuer[0], issuer[1], ytd, stocks, shares)
        except (requests.RequestException, ValueError, OSError, zipfile.BadZipFile, csv.Error) as exc:
            # A year CVM hasn't published yet answers 404; anything else leaves the read incomplete.
            status = getattr(getattr(exc, 'response', None), 'status_code', None)
            complete = complete and status == 404
            logger.info('cvm_fundamentals kind=%s year=%s outcome=unavailable reason=%s', kind, year, status or type(exc).__name__)
    return ytd, stocks, shares, complete


def _debts(stocks):
    """Loans and debentures without leases, and with them.

    CVM's loan accounts hold lease liabilities as a sub-account; other filers report leases on their own lines.
    Only the outermost lease line of each branch counts, so a lease account and its parts are not added twice."""
    lines, leases = stocks.get('_debtLines') or {}, stocks.get('_leases') or {}
    if not lines and not leases:
        return stocks.get('debt'), stocks.get('debt')
    top = {c: v for c, v in leases.items() if not any(c.startswith(o + '.') for o in leases if o != c)}
    inside = sum(v for c, v in top.items() if any(c.startswith(d + '.') for d in lines))
    outside = sum(v for c, v in top.items() if not any(c.startswith(d + '.') or c == d for d in lines))
    gross = sum(lines.values()) if lines else None
    if gross is None:
        return None, outside or None
    return gross - inside, gross + outside


def _build(flows, stocks, shares):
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
        debt, debt_with_leases = _debts(s)
        ebitda = f['ebit'] + f['da'] if f.get('ebit') is not None and f.get('da') is not None else None
        capex = abs(f['capex']) if f.get('capex') is not None else None
        rows.append({'end': date.fromisoformat(end), 'revenue': f.get('revenue'), 'grossProfit': f.get('grossProfit'),
                     'ebit': f.get('ebit'), 'ebitda': ebitda, 'da': f.get('da'), 'netIncome': net,
                     # A comparative year has no share count of its own: its reported earnings per share stand in.
                     'eps': net / count if net is not None and count else f.get('_eps'),
                     'financialResult': f.get('financialResult'), 'taxes': f.get('taxes'), 'discontinued': f.get('discontinued'),
                     'operatingCash': f.get('operatingCash'), 'capex': capex,
                     'freeCash': f['operatingCash'] - capex if f.get('operatingCash') is not None and capex is not None else None,
                     'dividends': abs(f['dividends']) if f.get('dividends') is not None else None,
                     'assets': s.get('assets'), 'equity': equity, 'currentAssets': s.get('currentAssets'),
                     'currentLiabilities': s.get('currentLiabilities'), 'cash': s.get('cash'), 'debt': debt,
                     'debtWithLeases': debt_with_leases, 'inventories': s.get('inventories'), 'ppe': s.get('ppe'),
                     'goodwill': s.get('goodwill'), 'retained': s.get('retained'),
                     'interestExpense': abs(f['interestExpense']) if f.get('interestExpense') is not None else None,
                     'buyback': max(-f['buyback'], 0) if f.get('buyback') is not None else None,  # an outflow
                     'sbc': f.get('sbc'), 'rnd': None,
                     'shares': count, 'sharesOn': classes.get('on'), 'sharesPn': classes.get('pn')})
    return rows


def quarters(cvm_code, cnpj, today=None):
    """Quarter rows in asset_market's shape, oldest first, from this and last year's ITR and DFP archives."""
    today = today or date.today()
    issuer = _issuer(cvm_code, cnpj)
    if not issuer:
        return [], True
    ytd, stocks, shares, complete = _collect(issuer, [(k, y) for y in (today.year - 1, today.year) for k in ('dfp', 'itr')])
    return _build(_quarterly(ytd), stocks, shares), complete


YEARS = 10


def years(cvm_code, cnpj, today=None):
    """Full-year rows, oldest first, for the last ten years.

    Each annual filing (DFP) also states the year before it, so every other archive is read: five downloads for ten
    years. A year's own filing wins over the comparative in the next one when both are read."""
    import cvm_financials
    today = today or date.today()
    issuer = _issuer(cvm_code, cnpj)
    if not issuer:
        return [], True
    ytd, stocks, shares, earlier_flows, earlier_stocks, complete = {}, {}, {}, {}, {}, True
    year, oldest = today.year, today.year - YEARS
    while year > oldest:
        try:
            with cvm_financials.archive(year) as zipped:
                _read(zipped, 'dfp', year, issuer[0], issuer[1], ytd, stocks, shares, (earlier_flows, earlier_stocks))
            if year == today.year and f'{year}-12-31' not in ytd and f'{year}-12-31' not in stocks:
                year -= 1  # the archive is out but this issuer hasn't filed in it yet: start from last year's
                continue
        except (requests.RequestException, ValueError, OSError, zipfile.BadZipFile, csv.Error) as exc:
            status = getattr(getattr(exc, 'response', None), 'status_code', None)
            logger.info('cvm_fundamentals kind=dfp year=%s outcome=unavailable reason=%s', year, status or type(exc).__name__)
            if status == 404 and year == today.year:
                year -= 1  # this year's filing isn't out yet: start from last year's
                continue
            complete = False
            year -= 1  # read the year before on its own, so the gap is one year at most
            continue
        year -= 2
    for end, values in earlier_flows.items():
        ytd.setdefault(end, values)
    for end, values in earlier_stocks.items():
        stocks.setdefault(end, values)
    december = lambda d: {k: v for k, v in d.items() if k.endswith('-12-31') and int(k[:4]) > oldest - 1}
    flows = {end: dict(v) for end, v in december(ytd).items()}
    for v in flows.values():
        if 'eps' in v:
            v['_ytdEps'], v['_ytdNet'], v['_eps'] = v['eps'], v.get('netParent', v.get('netTotal')), v['eps']
    return _build(flows, december(stocks), shares), complete


def _load(key):
    symbol, kind = key
    rows, complete, known = [], False, True
    try:
        with _work:
            import release_pipeline
            identity = release_pipeline.issuer_identity(symbol)
            known = bool(identity.get('cvm') or identity.get('cnpj'))
            if known:
                rows, complete = (years if kind == 'annual' else quarters)(identity.get('cvm'), identity.get('cnpj'))
        logger.info('cvm_fundamentals issuer=%s kind=%s outcome=%s periods=%s', symbol, kind, 'found' if rows else 'not_found', len(rows))
    except Exception:  # a background read must never take the page down
        logger.exception('cvm_fundamentals issuer=%s outcome=error', symbol)
    finally:
        with _lock:
            if len(_cache) > 500:
                _cache.clear()
            # A read that missed an archive is kept briefly, so the next visit tries the archives again.
            # When the company itself couldn't be identified, the next visit tries again within a couple of minutes.
            _cache[key] = (time.monotonic() + (READY_SECONDS if rows and complete else MISS_SECONDS if known else UNKNOWN_SECONDS), rows)
            (_partial.add if rows and not complete else _partial.discard)(key)
            _running.discard(key)


def rows_for(symbol, kind='quarterly'):
    """The issuer's quarters (or full years), or None while they are being read (the first call starts the read)."""
    key = (symbol, kind)
    with _lock:
        cached = _cache.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        if key in _running:
            return None
        _running.add(key)
    threading.Thread(target=_load, args=(key,), daemon=True, name=f'cvm-{symbol}-{kind}').start()
    return None


def partial(symbol, kind='quarterly'):
    """Whether the last read missed an archive, so its rows may lack periods."""
    with _lock:
        return (symbol, kind) in _partial


def pending(symbol, kind='quarterly'):
    with _lock:
        return (symbol, kind) in _running
