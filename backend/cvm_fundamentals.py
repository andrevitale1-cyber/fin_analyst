"""Quarterly statements and share counts from CVM open data (ITR and DFP), for B3 issuers whose statements
brapi's plan does not serve. Reading the yearly archives takes a while, so the work runs in the background and
callers see None until it is done."""
import csv
from datetime import date, timedelta
import json
import logging
import math
import re
import threading
import time
import unicodedata
import zipfile

import requests

import cvm_csv

logger = logging.getLogger('uvicorn.error')
_lock = threading.Lock()
_work = threading.Semaphore(1)  # one issuer at a time: each read walks several large CSVs
_cache, _running, _partial = {}, set(), set()
READY_SECONDS, MISS_SECONDS, UNKNOWN_SECONDS = 12 * 3600, 1800, 120
# Rows kept in the database by the nightly refresh are read again within the hour, so a new night's rows show.
STORED_SECONDS, STORED_DAYS = 3600, 7
# When the reading rules last changed, also the mark each kept row carries: rows with another mark are read again (the
# nightly refresh runs at once after the deploy), so a fix to how a line is read reaches every company that night.
RULES_CHANGED_AT = '2026-12-23T15:02:00+00:00'


def _plain(text):
    return unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().upper().strip()


def _number(row):
    try:
        value = float(row['VL_CONTA'])
    except (KeyError, TypeError, ValueError):
        return None
    return value * (1000 if row.get('ESCALA_MOEDA') == 'MIL' else 1)


def _days(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def _level(code):
    return code.count('.')


NOT_DA = re.compile(r'CAPTAC|TRANSAC|EMISS|EMPREST|DEBENT|FINANCIAMENT|CUSTO AMORTIZADO|CUSTOS? (A|DE) AMORTIZ|ANTECIPAD|PIS|COFINS|IMPOSTO|FISCA|TRIBUT|'
                    r'JUROS|CAMBIA|MONETARIA|ESTOQUE|RECEITA|PROV\.|PASSIVO|A AMORTIZAR|TERRENO|OUTORGA DE|OUTROS AJUSTES|DIFERIMENTO|SUBVEN|DESAGIO')


PARTED = ('3.11.', '3.09.', '3.10.', '3.13.', '3.15.')  # where the period's result is split between the parent and the minority


def _field(statement, code, desc):
    """Which line of the page a CVM account feeds, by its code and its standard description."""
    level = _level(code)
    if statement == 'DRE':
        if code == '3.01':
            return 'revenue'
        if level == 2 and code.startswith('3.01.') and desc.startswith(('DESPESA', 'CUSTO')):
            return 'costInRevenue'  # Hapvida's insurance expenses in some quarters, Quality's cost of services in its years
        if level == 2 and 'NAO CONTROLADOR' in desc and code.startswith(PARTED):
            return 'netMinority'
        if code == '3.03' and 'RESULTADO BRUTO' in desc:
            return 'grossProfit'
        if level == 1 and 'ANTES DO RESULTADO FINANCEIRO' in desc:
            return 'ebit'
        if level == 1 and desc.startswith('LUCRO') and 'PERIODO' in desc:
            return 'netTotal'
        if level == 2 and 'CONTROLADORA' in desc and code.startswith(PARTED) and 'NAO' not in desc:
            return 'netParent'
        if code.startswith('3.99.01.') and level == 3:
            return 'eps'
        if code.startswith('3.99.02.') and level == 3:
            return 'epsDiluted'
        if level == 1 and desc.startswith('RESULTADO FINANCEIRO'):
            return 'financialResult'
        if level == 1 and desc.startswith(('IMPOSTO DE RENDA', 'PROVISAO PARA IR', 'IR DIFERIDO')):
            return 'taxes'  # the banks' chart of accounts splits it in two lines, current and deferred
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
        if code == '1.01.02' and desc.startswith('APLICAC'):
            return 'investments'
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
        # Loans some companies state inside "other obligations" (Allos) or among accounts of their own.
        if level >= 3 and code.startswith(('2.01.', '2.02.')) and not code.startswith(('2.01.04', '2.02.01')) \
                and re.search(r'EMPRESTIMO|DEBENTURE|FINANCIAMENTO|NOTAS? COMERCIA', desc) \
                and not re.search(r'PARCELAMENTO|TRIBUT|FORNECEDOR|SEGURIDADE|COMPULS|PARTICIPATIVA|DERIVATIV|VALOR JUSTO|ARREND', desc):
            return 'debt'
        if level == 2 and code.startswith(('2.03.', '2.07.', '2.08.')) and re.search(r'RESERVAS? DE LUCRO|LUCROS?( OU |/)PREJUIZOS? ACUMULADOS', desc):
            return 'retained'
        if level == 3 and code.startswith('2.07.01.') and re.search(r'RESERVAS? DE LUCRO', desc):
            return 'retained'  # banks state it one level down, under the parent's equity
    elif statement == 'DFC_MI':
        # Depreciation, amortization and depletion, wherever the operating section holds them; never the amortization of
        # what is not a fixed or intangible asset (borrowing costs, premiums, tax credits, inventories' gains).
        if level == 3 and code.startswith('6.01.') and re.search(r'DEPREC|AMORTIZ|EXAUST|DEPLECAO', desc) and not NOT_DA.search(desc):
            return 'da'
        if code == '6.01':
            return 'operatingCash'
        # Capex: every investing line on fixed or intangible assets, however it is worded ("Aquisição de imobilizado",
        # "Aplicações no imobilizado", or WEG's bare "Imobilizado"); sales and write-offs stay out, and only outflows
        # count (see the sign check where the line is read).
        # A concession's investments go into its contract asset. Malls and warehouses bought, investment property, are not
        # counted at any company, so Iguatemi's one line for every non-current asset, stakes in malls included, tells no capex.
        if level == 2 and code.startswith('6.02.') and re.search(
                r'IMOBILI?Z|INTANG|(AQUISIC|ADIC)[A-Z]+ (DE |AO )(ATIVOS? )?(FIXO|PERMANENTE)|ATIVOS? (DE )?CONTRAT|ATIVO CONTRATUAL|ATIVOS? (FINANCEIROS? )?DA CONCESSAO|INFRAESTRUTURA DA TRANSMISSAO', desc) \
                and not re.search(r'VENDA|ALIENA|BAIXA|RECEB|RESGATE|DIVIDEND|JUROS|SUBVEN|CONTROLADA|INVESTIDA|AMORTIZ|MUTUO|EMPREST', desc):
            return 'capex'
        if level == 2 and code.startswith('6.03.') and re.search(
                r'DI?VIDENDO|JUROS (SOBRE|S/|DE|DO) ?(O )?CAPITAL|\bJCP\b|\bJSCP\b|PROVENTOS|REMUNERACAO (PAGA )?AOS ACIONISTAS|DISTRIBUICAO DE LUCROS', desc) \
                and not re.search(r'RECEBID|^IMPOSTO|^IRRF|RECOMPRA|AFAC|(?<! E )(NAO.CONTROL|MINORIT)', desc):
            return 'dividends'  # a payment stated gross of its tax counts; a line that is the tax alone doesn't
        # Shares bought back: a purchase line, or treasury shares with nothing about a sale.
        if level == 2 and code.startswith('6.03.') and re.search(
                r'(RECOMPRA|AQUISICAO|AQUISICOES|COMPRA).*(\bACOES\b|TESOURARIA)|^RECOMPRA$|^\W*ACOES EM TESOURARIA', desc) \
                and not re.search(r'ALIENA|VEND|LIQUID|UTILIZA|DEBENT|DIVIDA|EMPREST|TITULOS|PARTICIPAC|CONTROLAD|RECEBIVE|NOTAS', desc):
            return 'buyback'
        if level == 2 and code.startswith('6.03.') and re.search(r'TESOURARIA|ACOES (DA )?PROPRIA', desc):
            return 'treasury'  # purchases net of sales, or not named as either (see _settle)
        # Companies name the line in many ways: share-based pay, stock options, restricted or granted shares, incentive
        # plans paid in shares. An incentive line that doesn't say it is paid in shares may be a cash bonus, so it stays out.
        if level == 3 and code.startswith('6.01.01.') and re.search(
                r'BASEAD[OA]S? EM ACOES|(REMUNERACAO|PAGAMENTOS?|PREMIO) EM ACOES|OPCO(ES|OES) DE (COMPRA DE )?ACOES|'
                r'PLANOS? DE (OPCOES|ACOES)|STOCK OPTION|ACOES RESTRITAS|ACOES OUTORGADAS|OUTORGA DE (OPCOES|ACOES)|'
                r'INCENTIVO[A-Z ]* EM ACOES|INCENTIVO[A-Z ]* ACOES|MATCHING', desc):
            return 'sbc'
    return None


FLOWS = ('revenue', 'grossProfit', 'ebit', 'netTotal', 'netParent', 'da', 'financialResult', 'taxes', 'discontinued',
         'operatingCash', 'capex', 'dividends', 'interestExpense', 'buyback', 'sbc')
SUMMED = ('debt', 'taxes', 'costInRevenue', 'da', 'capex', 'dividends', 'buyback', 'treasury', 'sbc', 'goodwill', 'retained')
# The income statement's lines, which the second and third quarters' filings also state for the quarter alone.
STATED_FLOWS = ('revenue', 'grossProfit', 'ebit', 'netTotal', 'netParent', 'financialResult', 'taxes', 'discontinued')
OPTIONAL = ('capex', 'dividends', 'discontinued', 'buyback', 'sbc')


def _before(end):
    """The month a year before a date: years that close in February end on the 28th or the 29th, so days don't tell."""
    return f'{int(end[:4]) - 1}{end[4:7]}'


def _add_missing(own, stated):
    """own with the periods it lacks taken from stated, months compared."""
    months = {end[:7] for end in own}
    return {**{end: v for end, v in stated.items() if end[:7] not in months}, **own}


def _rows(zipped, name):
    if name not in zipped.namelist() or zipped.getinfo(name).file_size > 600_000_000:
        return
    with zipped.open(name) as stream:
        yield from cvm_csv.dict_rows(stream)


def _ours(row, digits, code):
    if digits and re.sub(r'\D', '', row.get('CNPJ_CIA') or '') == digits:
        return True
    raw = (row.get('CD_CVM') or '').strip()
    return bool(code and raw.isdigit() and int(raw) == code)


def _read(zipped, kind, year, digits, code, ytd, stocks, shares, earlier=None):
    """Read one archive's filings of the issuer into the given dicts.

    With earlier (a pair of dicts), an annual filing's comparative year, the year before it, is kept there too, so
    one archive gives two years."""
    _scan(zipped, kind, year, lambda row: 0 if _ours(row, digits, code) else None, lambda key: (ytd, stocks, shares, earlier))


def _scan(zipped, kind, year, pick, bags):
    """Read one archive's filings of every issuer that pick(row) names (a key, or None for others) into the dicts
    bags(key) gives as (ytd, stocks, shares, earlier). One pass serves one issuer or all of them."""
    prefix = f'{kind}_cia_aberta'
    filings = {}
    for row in _rows(zipped, f'{prefix}_{year}.csv'):
        key = pick(row)
        if key is not None:
            mine, ref = filings.setdefault(key, {}), row.get('DT_REFER', '')
            mine[ref] = max(int(row.get('VERSAO') or 0), mine.get(ref, 0))
    if not filings:
        return
    for statement in ('DRE', 'BPA', 'BPP', 'DFC_MI'):
        # The cash flow by the indirect or the direct method; Santander files one alone and the other consolidated.
        files = ('DFC_MI', 'DFC_MD') if statement == 'DFC_MI' else (statement,)
        # Periods of each filing (issuer, filing date, period end) whose consolidated statement holds figures. Holdings may
        # file only individual ones, and some companies file a consolidated statement of zeros for a year they had no
        # subsidiaries, sometimes beside a filled comparative year (TIM's 2024): the individual one is read for that
        # period then, and what the empty one wrote is taken back first.
        consolidated, written, from_individual = set(), {}, set()
        for scope in ('con', 'ind'):
            summed = set()  # CVM's files repeat every line of some filings two or three times: each counts once
            if scope == 'ind':
                for filing, writes in written.items():
                    if filing not in consolidated:
                        for bucket, field in writes:
                            bucket.pop(field, None)
            for row in (r for name in files for r in _rows(zipped, f'{prefix}_{name}_{scope}_{year}.csv')):
                key = pick(row)
                if key is None:
                    continue
                ref, end = row.get('DT_REFER', ''), row.get('DT_FIM_EXERC', '')
                # Earnings per share are the parent's in either statement, and some filers state them only in the
                # individual one; they tell whether the share count is in thousands, so they are read from there too.
                eps_only = scope == 'ind' and (key, ref, end) in consolidated
                if eps_only and not (statement == 'DRE' and (row.get('CD_CONTA', '').startswith('3.99.') or _level(row.get('CD_CONTA', '')) == 1)):
                    continue
                if filings.get(key, {}).get(ref) != int(row.get('VERSAO') or 0):
                    continue
                ytd, stocks, shares, earlier = bags(key)
                if end == ref:
                    flows_to, stocks_to = ytd, stocks
                elif earlier is not None and end[:7] == _before(ref):
                    flows_to, stocks_to = earlier
                else:
                    continue  # comparatives from other periods come from those periods' own filings
                if scope == 'con' and _number(row):
                    consolidated.add((key, ref, end))
                writes = written.setdefault((key, ref, end), []) if scope == 'con' else None
                if statement in ('DRE', 'DFC_MI'):  # each period by its start too: a filing may state the quarter beside the year to date
                    start = row.get('DT_INI_EXERC', '')
                    if not start or _days(start, end) > 380:
                        continue
                    end = (start, end)
                account, desc = row.get('CD_CONTA', ''), _plain(row.get('DS_CONTA'))
                if statement == 'BPP' and account.startswith(('2.01.', '2.02.')) and 'ARRENDAMENTO' in desc \
                        and not re.search(r'EMPRESTIMO|DEBENTURE', desc) and _number(row) is not None:
                    # Lease liabilities, kept by account so the debt can be shown with and without them.
                    stocks_to.setdefault(end, {}).setdefault('_leases', {})[account] = _number(row)
                    if writes is not None:
                        writes.append((stocks_to[end], '_leases'))
                field = _field(statement, account, desc)
                if eps_only and field not in ('eps', 'epsDiluted'):
                    # The parent company's own result, which tells the parent's share of the consolidated one (see _settle).
                    if field == 'netTotal' and _number(row) and end in flows_to:
                        flows_to[end]['netOwn'] = _number(row)
                    continue
                value = _number(row) if field not in ('eps', 'epsDiluted') else _eps(row)
                if not field or value is None or (field in ('capex', 'treasury', 'costInRevenue') and value > 0):
                    continue  # money coming in is a sale, not an investment or a purchase
                if field in SUMMED:
                    if (key, ref, end, account) in summed:
                        continue
                    summed.add((key, ref, end, account))
                bucket = (flows_to if statement in ('DRE', 'DFC_MI') else stocks_to).setdefault(end, {})
                if not eps_only:
                    bucket.setdefault('_scope', {})[statement] = scope
                if writes is not None:
                    writes.append((bucket, field))
                    if field == 'debt':
                        writes.append((bucket, '_debtLines'))
                if field == 'debt':
                    bucket.setdefault('_debtLines', {})[account] = value
                if field in SUMMED:
                    bucket[field] = bucket.get(field, 0) + value
                elif field in ('eps', 'epsDiluted'):
                    if eps_only:
                        if not bucket.get(field) and (id(bucket), field) not in from_individual:
                            bucket[field] = value  # the first class listed (ON), in place of a missing or zero one
                            from_individual.add((id(bucket), field))
                    else:
                        bucket.setdefault(field, value)  # the first class listed (ON) when both are
                else:
                    bucket[field] = value
    for row in _rows(zipped, f'{prefix}_composicao_capital_{year}.csv'):
        key = pick(row)
        if key is None or filings.get(key, {}).get(row.get('DT_REFER', '')) != int(row.get('VERSAO') or 0):
            continue
        count = _shares(row)
        if count:
            bags(key)[2][row.get('DT_REFER', '')] = count
    # The longest period to each date is the fiscal year to date, whatever month the company's year starts in; it is
    # turned into quarters later.
    for key in filings:
        ytd, stocks, _, earlier = bags(key)
        balances = {end[:7] for held in (stocks, earlier[1] if earlier else {}) for end in held}
        for flows in (ytd, *(earlier[:1] if earlier else ())):
            for start, end in sorted(k for k in flows if isinstance(k, tuple)):
                values, begun = flows.pop((start, end)), start
                if kind == 'dfp' and _before(end) in balances and (_days(start, end) <= 31 or 330 <= _days(start, end) < 340):
                    # A year typed as starting in its last month or at the end of its first one. The company closed a year
                    # twelve months before, so this one is whole (the next filing states it so, with the same numbers).
                    begun = (date.fromisoformat(f'{int(end[:4]) - 1}{end[4:]}' if end[5:] != '02-29' else f'{int(end[:4]) - 1}-02-28') + timedelta(days=1)).isoformat()
                if end not in flows:
                    flows[end] = {**values, '_start': begun}
                elif 80 <= _days(start, end) <= 100:
                    flows[end].setdefault('_quarter', values)  # the quarter on its own, beside the year to date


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


def _dilution(basic, diluted):
    """Diluted over basic earnings per share of the same filing, 1 when either is missing or they don't fit."""
    import sec_statements
    return sec_statements.dilution(basic, diluted)


def _parent_share(values):
    """The parent's share of the result where its line has a slip: a sign turned around (Americanas in 1Q26), the minority's
    number in its place (OSX), another number (Eneva in 3Q26: 274.2, and 322.9 in its release) or none. The parent company's
    individual result is the same figure, so when it is also the total less the minority's share, or what stands in the
    minority's line, it is the parent's. Some companies' individual results follow other rules (banks, Klabin) and match
    neither: theirs stays as filed."""
    own, minority = values.pop('netOwn', None), values.pop('netMinority', None) or 0
    total, parent = values.get('netTotal'), values.get('netParent')
    if not total or parent is None:
        return
    if own and not _near(own, parent, 0.01) and (_near(own, total - minority, 0.002) or minority and _near(own, minority, 0.002)):
        values['netParent'] = own
    elif parent == 0:
        split = minority and not _near(minority, total, 0.002)
        values['netParent'] = total - minority if split else total
        values['_whole'] = not split  # the total stands for it: a quarter is never one filing's total less another's share


def _settle(ytd):
    """Earnings lines the filer left at zero. CVM's form has fixed lines for the parent company's and the minority's
    shares of earnings, and some companies leave them at zero and state only the total (Vivara in 2022, Sabesp, TIM):
    the total stands for the parent's share then, and an earnings per share of zero is dropped, so it comes from the
    earnings and the share count. Buybacks the filing doesn't tell apart from sales become not a number.

    Costs netted inside the revenue account are taken back out of it (Hapvida's 1,391.8 for a quarter of 8,076.1)."""
    for values in ytd.values():
        netted = values.pop('costInRevenue', 0)
        if values.get('revenue') is not None:
            values['revenue'] -= netted
        _parent_share(values)
        if values.get('dividends') is not None:
            values['dividends'] = -abs(values['dividends'])
        # What was bought back isn't known beside a net treasury line that is more than a trace of it, nor when the
        # purchase line itself brought money in.
        if values.pop('treasury', 0) < 0.05 * values.get('buyback', 0):
            values['buyback'] = math.nan
        if values.get('netParent', values.get('netTotal')):
            for field in ('eps', 'epsDiluted'):
                if values.get(field) == 0:
                    del values[field]
    return ytd


def _told(periods):
    """The periods whose filing holds figures: one left all at zero (the banks' comparative year in 2025, GPAR3's 2026) says nothing."""
    return {end: values for end, values in periods.items() if any(v and isinstance(v, float) for f, v in values.items())}


def _shift(own, stated, month):
    """How much of a period's revenue a later filing's comparative moved, or None when either is missing."""
    a, b = own.get(month), stated.get(month)
    if not a or not b or not _same_scope(a, b, 'DRE') or (a.get('revenue') or 0) <= 0 or (b.get('revenue') or 0) <= 0:
        return None
    return b['revenue'] / a['revenue'] - 1


def _year_bases(own, stated):
    """The years whose annual filing is on another basis than their nine months, as when a business is put up for sale in
    December (Motiva's airports: 18.9 billion for 2025 less nine months of 15.6 gave a quarter of 3.2 beside others of 5):
    {year end: the nine months on the annual filing's basis, as the next year's filing states them, or None when no filing
    does}. The sign is that the annual filing restates the year before, and the nine months' filing did not."""
    mine, later, out = {end[:7]: v for end, v in own.items()}, {end[:7]: v for end, v in stated.items()}, {}
    for end, values in own.items():
        start = values.get('_start') or end[:4] + '-01-01'
        nine = next((d for d, v in own.items() if 80 <= _days(d, end) <= 100 and (v.get('_start') or d[:4] + '-01-01') == start), None)
        moved = _shift(mine, later, _before(end)) if _days(start, end) >= 340 and nine else None
        if moved is None or abs(moved) <= 0.02:
            continue
        nines_too, after = _shift(mine, later, _before(nine)), _shift(mine, later, nine[:7])
        if after is not None and abs(after) <= 0.01 or nines_too is not None and abs(moved - nines_too) <= max(0.01, 0.25 * abs(moved)):
            continue  # the nine months were already on it
        if after is not None and 0.4 <= after / moved <= 2.5:
            out[end] = later[nine[:7]]
        elif nines_too is not None:
            out[end] = None
    return out


def _quarterly(ytd, bases=None):
    """Quarter values from year-to-date ones: each quarter is its total less the quarter before it in the same year.

    bases names the years whose nine months are on another basis (see _year_bases): the last quarter comes from the nine
    months given there, or without the lines a change of basis moves."""
    _settle(ytd)
    start = lambda end: ytd[end].get('_start') or end[:4] + '-01-01'
    # A cash line the company states in other filings, up to two years away, and not in this one was zero in it, since its
    # cash flow statement was read; unless the same year's earlier filings had money there, which a year to date can't
    # lose: it was renamed.
    stated = {f: [end for end, values in ytd.items() if f in values] for f in OPTIONAL if f != 'discontinued'}
    for end in sorted(ytd):
        for f, ends in stated.items():
            if 'operatingCash' in ytd[end] and any(abs(_days(d, end)) <= 731 for d in ends) and not any(ytd[d].get(f) for d in ytd if d < end and start(d) == start(end)):
                ytd[end].setdefault(f, 0.0)
    out = {}
    for end, values in ytd.items():
        span, previous = _days(start(end), end), None
        if span < 80:
            continue  # a few weeks, or a year filed with its last month for a start (BRB): not a quarter
        if span > 100:  # not the fiscal year's first quarter
            before = next((d for d in ytd if start(d) == start(end) and 80 <= _days(d, end) <= 100), None)
            if before is None:
                # The filing before is missing: the quarter's own column still tells its income statement.
                column = _settle({'': dict(values.get('_quarter') or {})})['']
                if any(column.get(f) for f in STATED_FLOWS):
                    out[end] = {**{f: column[f] for f in STATED_FLOWS if f in column}, '_alone': True, '_scope': values.get('_scope') or {}}
                    if int(end[5:7]) % 3:
                        out[end]['_fiscal'] = int(start(end)[:4]), max(1, min(4, round(span / 91.3)))
                continue
            previous = ytd[before]
            if 0 < (values.get('revenue') or 0) < 0.01 * (previous.get('revenue') or 0):
                continue  # filed in another scale (PDTC3's years, a thousand times under its quarters)
        # A line must be in both filings (an optional one not reported was filled with zero above).
        out[end] = {f: (values[f] - previous.get(f, 0) if previous is not None else values[f])
                    for f in FLOWS if f in values and (previous is None or f in previous or f == 'discontinued')}
        if values.get('_scope'):
            out[end]['_scope'] = values['_scope']
        if previous is not None:
            if bool(values.get('_whole')) != bool(previous.get('_whole')) and 'netTotal' in out[end]:
                out[end]['netParent'] = out[end]['netTotal']
            if end in (bases or {}):
                _on_basis(out[end], values, bases[end])
            elif not values.get('_quarter') and (values.get('revenue') or 0) >= 0 > out[end].get('revenue', 0):
                _on_basis(out[end], values, None)  # no quarter sells less than nothing: the two are on different bases
        if previous is not None and 'revenue' in out[end]:
            out[end]['_toDate'] = out[end]['revenue']
        if previous is not None and values.get('_quarter'):
            _as_stated(out[end], values)
        if '_moved' in out[end]:
            out[end]['_began'], out[end]['_prior'] = start(end), round(span / 91.3) - 1  # the quarters before it in its year
        if int(end[5:7]) % 3:  # Camil's year starts in March, and it names its quarters by that year
            out[end]['_fiscal'] = int(start(end)[:4]), max(1, min(4, round(span / 91.3)))
        if 'eps' in values:
            out[end]['_ytdEps'] = values['eps']
            out[end]['_ytdDiluted'] = values.get('epsDiluted')
            out[end]['_ytdNet'] = values.get('netParent', values.get('netTotal'))
    return out


def _on_basis(quarter, year, nine):
    """The last quarter as the year less nine months on the year's own basis, or without the lines the change moves."""
    if nine is None:
        for f in set(STATED_FLOWS) - {'netTotal', 'netParent'}:
            quarter.pop(f, None)
        return
    for f in (*STATED_FLOWS, 'da', 'operatingCash', 'capex'):
        if f in quarter and f in nine and not math.isclose(year[f] - nine[f], quarter[f], abs_tol=1):
            quarter.setdefault('_moved', {})[f] = quarter[f] - (year[f] - nine[f])
            quarter[f] = year[f] - nine[f]


def _as_stated(quarter, to_date):
    """The second and third quarters' income statements as the filing's own quarter column gives them. The year to date
    less an earlier filing's says something else when the company changes its basis on the way: Hapvida's revenue moved
    from 0.9 to 7.9 billion a quarter in 3Q25, and the subtraction gave 21. What the two differ by is kept, because the
    twelve months do add up from the years to date (see _twelve_months). Under 1% it is rounding and the subtraction stays;
    it stays too when the column has a slip of its own: a line left at zero, a sign
    turned around, or a result that isn't the sum of its lines."""
    column = _settle({'': dict(to_date['_quarter'])})['']
    if not any(column.get(f) for f in ('revenue', 'ebit', 'netTotal')):
        return
    if column.get('ebit') is not None and not _near(sum(column.get(f) or 0 for f in ('ebit', 'financialResult', 'taxes', 'discontinued')),
                                                    column.get('netTotal'), 0.02):
        return
    if any(column.get(f) and _near(-column[f], quarter.get(f), 0.01) for f in STATED_FLOWS):
        return
    quarter['_column'] = True
    for f in STATED_FLOWS:
        value = column.get(f)
        if value is None or quarter.get(f) is None or value == 0 and to_date.get(f) or _near(value, quarter[f], 0.01):
            continue
        quarter.setdefault('_moved', {})[f] = quarter[f] - value
        quarter[f] = value


# The lines behind each figure whose twelve months are kept, with the sign the row shows them with.
BEHIND = {**{f: ((f, 1),) for f in ('revenue', 'grossProfit', 'ebit', 'da', 'financialResult', 'taxes', 'discontinued', 'operatingCash')},
          'ebitda': (('ebit', 1), ('da', 1)), 'netIncome': (('netParent', 1),), 'capex': (('capex', -1),),
          'freeCash': (('operatingCash', 1), ('capex', 1))}


def _twelve_months(rows, flows, own=None, stated=None):
    """The rows with the twelve months the years to date add up to, where a quarter between them isn't its year to date less
    the one before.

    What such a quarter moved belongs to the quarters before it in its year, so it counts while they are all in the twelve
    months and not once they have left. With only some of them in, the twelve months are the year to date and the year
    before, less the part of it that the same filing states for comparison; none when a filing is missing."""
    own, later = own or {}, {end[:7]: v for end, v in (stated or {}).items()}

    def line(values, field):
        parts = [(values.get('netParent', values.get('netTotal')) if f == 'netParent' else values.get(f), sign) for f, sign in BEHIND[field]]
        return sum(v * sign for v, sign in parts) if all(v is not None for v, _ in parts) else None

    def moved(flow, field):
        held = flow.get('_moved') or {}
        return sum(held.get('netTotal' if f == 'netParent' and f not in flow else f, 0) * sign for f, sign in BEHIND[field])

    def as_filed(end, field):
        now, ago = own.get(end), later.get(_before(end))
        year = next((v for d, v in own.items() if now and _days(d, now.get('_start') or end[:4] + '-01-01') == 1
                     and _days(v.get('_start') or d[:4] + '-01-01', d) >= 340), None)
        if not now or not ago or not year or not _same_scope(now, ago, 'DRE') or not _same_scope(now, year, 'DRE'):
            return None
        values = [line(v, field) for v in (now, year, ago)]
        return values[0] + values[1] - values[2] if all(v is not None for v in values) else None

    for i, row in enumerate(rows):
        window = rows[max(i - 3, 0):i + 1]
        if len(window) < 4 or (window[-1]['end'] - window[0]['end']).days > 300:
            continue
        found, ends = {}, [r['end'].isoformat() for r in window]
        for field in BEHIND:
            values, by, part = [r.get(field) for r in window], 0, 0
            if any(v is None for v in values):
                continue
            for end in ends:
                flow = flows.get(end, {})
                amount = moved(flow, field)
                before = sum(flow['_began'] < d < end for d in ends) if amount else 0
                if before and before == flow['_prior']:
                    by += amount
                elif before:
                    part += amount
            if abs(part) > 0.01 * abs(sum(values)):
                found[field] = as_filed(ends[-1], field)
            elif by:
                found[field] = sum(values) + by
        if found:
            row['ttm'] = found
    return rows


def _issuer(cvm_code, cnpj):
    digits = re.sub(r'\D', '', str(cnpj or ''))
    code = int(cvm_code) if str(cvm_code or '').strip().isdigit() else None
    return (digits if len(digits) == 14 else '', code) if len(digits) == 14 or code else None


# Quarters kept: the twelve the charts show, the same ones a year before, and three more for the oldest one's twelve months.
QUARTERS = 20


def _quarter_archives(today):
    return [(kind, year) for year in range(today.year - 4, today.year + 1) for kind in ('dfp', 'itr')]


def _near(a, b, by):
    return a is not None and b is not None and abs(a - b) <= by * max(abs(a), abs(b))


def _same_scope(own, stated, statement):
    return own.get('_scope', {}).get(statement) == stated.get('_scope', {}).get(statement)


def _complete(own, stated):
    """Depreciation and capex of the periods whose own filing gives the cash flow in totals only, as companies new to the
    exchange do, from the next year's filing, which opens it for comparison. Only while both tell the same period: same
    consolidation, revenue within 2% and, for depreciation, EBIT within 10% or, for capex, operating cash within 5%."""
    after = {end[:7]: v for end, v in stated.items()}
    for end, values in own.items():
        then = after.get(end[:7])
        if not then or not (_same_scope(values, then, 'DRE') and _same_scope(values, then, 'DFC_MI') and values.get('revenue')
                            and _near(values['revenue'], then.get('revenue'), 0.02)):
            continue
        if values.get('da') is None and then.get('da') and (values.get('ebit') == then.get('ebit') or _near(values.get('ebit'), then.get('ebit'), 0.1)):
            values['da'] = then['da']
        if values.get('capex') is None and then.get('capex') and _near(values.get('operatingCash'), then.get('operatingCash'), 0.05):
            values['capex'] = then['capex']


def _year_ago(rows, own, stated):
    """The rows with 'yearAgo' where the filing states the period of a year before with other numbers than that period's
    own filing: a business sold, a change in accounting. It is what the change over a year is measured against; the
    period itself keeps the numbers it was filed with.

    A column the company forgot to update, with the numbers of the year before that (Vivara in 2Q26), is left out, and so is
    a statement of another consolidation."""
    filed, before = {end[:7]: v for end, v in own.items()}, {end[:7]: v for end, v in stated.items()}
    figures = lambda f: {k: f.get(k) for k in ('revenue', 'ebit', 'netTotal')}
    same = lambda a, b: any(a.get(k) and a[k] == b.get(k) for k in figures(a))
    # A column stands for the wrong year when it repeats what either filing gave for the year before it.
    stale = {month for month, v in before.items() if not same(v, filed.get(month, {}))
             and any(same(v, held.get(_before(month), {})) for held in (filed, before))}
    shown = {row['end'].isoformat()[:7]: row for row in rows}
    for row in rows:
        month = row['end'].isoformat()[:7]
        ago = _before(month)
        now, then, base = filed.get(month), before.get(ago), shown.get(ago)
        if not now or not then or not base or ago in stale or not _same_scope(now, then, 'DRE') \
                or (then.get('revenue') or 0) <= 0 < (base.get('revenue') or 0):  # left blank, as the banks did in 2025
            continue
        # The cash flow only comes to date, so its quarter is as good as the filing before it, and only on the same basis.
        after_stale = '_toDate' in then and _follows(ago, stale)
        cash = _same_scope(now, then, 'DFC_MI') and not after_stale and ('_toDate' not in then or _near(then.get('revenue'), then['_toDate'], 0.02))
        if after_stale and not then.get('_column'):
            continue  # the year less a wrong nine months
        ebit, da, spent, made = then.get('ebit'), then.get('da'), then.get('capex'), then.get('operatingCash')
        found = {'revenue': then.get('revenue'), 'netIncome': then.get('netParent', then.get('netTotal')),
                 'ebitda': ebit + da if cash and ebit is not None and da is not None else None,
                 'freeCash': made + spent if cash and made is not None and spent is not None else None}
        found = {k: v for k, v in found.items() if v is not None and (v or k != 'revenue')}
        if any(not _near(v, base.get(k), 0.001) for k, v in found.items()):
            row['yearAgo'] = found
    return rows


def _follows(month, stale):
    """Whether the quarter before this month is one of those."""
    year, number = int(month[:4]), int(month[5:7]) - 3
    return f'{year if number > 0 else year - 1}-{(number - 1) % 12 + 1:02d}' in stale


def _quarter_rows(ytd, stocks, shares, earlier_flows, earlier_stocks):
    """The last quarters, each from its own year's filings. One they don't give (a company not listed yet, a missing
    filing) comes from the next year's, which state it for comparison: whole, never one's total less the other's."""
    ytd, earlier_flows = _settle(_told(ytd)), _settle(_told(earlier_flows))
    stocks, earlier_stocks = _told(stocks), _told(earlier_stocks)
    bases = _year_bases(ytd, earlier_flows)
    # The annual filing's comparative year is on its own basis too, and its nine months' filing is not.
    own, stated = _quarterly(ytd, bases), _quarterly(earlier_flows, {end: None for end in earlier_flows if any(end[:7] == _before(d) for d in bases)})
    whole = {end[:7] for end in stated}
    own = {end: v for end, v in own.items() if '_alone' not in v or end[:7] not in whole}
    _complete(own, stated)
    flows = _add_missing(own, stated)
    stocks = _add_missing(stocks, {end: v for end, v in earlier_stocks.items() if end in flows})
    # A balance older than the first quarter read says nothing on its own.
    rows = _build(flows, {end: v for end, v in stocks.items() if end >= min(flows, default='')}, shares)
    rows = _twelve_months(_year_ago(rows, own, stated), flows, ytd, earlier_flows)
    for row in rows:  # a last quarter on its year's new basis, against one no filing restates: no change to show
        if bases.get(row['end'].isoformat()):
            row['yearAgo'] = {**row.get('yearAgo', {}), 'revenue': None, 'ebitda': None}
    return rows[-QUARTERS:]


def _collect(issuer, archives):
    """Year-to-date flows, balances and share counts from the given (kind, year) archives, the flows and balances they
    state for the year before, and whether all were read."""
    from agents import cvm_itr
    import cvm_financials
    openers = {'dfp': cvm_financials.archive, 'itr': cvm_itr._archive}
    ytd, stocks, shares, earlier, complete = {}, {}, {}, ({}, {}), True
    for kind, year in archives:
        try:
            with openers[kind](year) as zipped:
                _read(zipped, kind, year, issuer[0], issuer[1], ytd, stocks, shares, earlier)
        except (requests.RequestException, ValueError, OSError, zipfile.BadZipFile, csv.Error) as exc:
            # A year CVM hasn't published yet answers 404; anything else leaves the read incomplete.
            status = getattr(getattr(exc, 'response', None), 'status_code', None)
            complete = complete and status == 404
            logger.info('cvm_fundamentals kind=%s year=%s outcome=unavailable reason=%s', kind, year, status or type(exc).__name__)
    return ytd, stocks, shares, *earlier, complete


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


def _units(flows, shares):
    """Share counts by period end, as shares: some filers state them in thousands, and a period's EPS tells which."""
    out = {}
    for end, classes in shares.items():
        f, classes = flows.get(end, {}), dict(classes or {})
        implied = f['_ytdNet'] / f['_ytdEps'] if f.get('_ytdEps') and f.get('_ytdNet') else None
        if classes.get('total') and implied and implied > 0 and 500 < implied / classes['total'] < 2000:
            classes = {k: v * 1000 if v else v for k, v in classes.items()}
        out[end] = classes
    return out


def _reconcile(*series):
    """Counts left in thousands where no EPS told: no company's share count moves a thousandfold within a year, so a
    count 500 to 2000 times below another period's within a year of it (in any of the series) is put in shares."""
    rows = sorted((r for s in series for r in s if r.get('shares')), key=lambda r: r['end'])
    for _ in range(len(rows)):  # each pass can carry the fix one year further back
        low = [r for r in rows if any(500 < o['shares'] / r['shares'] < 2000 and abs((o['end'] - r['end']).days) <= 400 for o in rows)]
        if not low:
            break
        for r in low:
            r.update({k: r[k] * 1000 for k in ('shares', 'sharesOn', 'sharesPn') if r.get(k)})
            if r.get('netIncome') is not None:
                r['eps'] = r['netIncome'] / r['shares']
    return series


def _build(flows, stocks, shares):
    rows = []
    counts = _units(flows, shares)
    for end in sorted(set(flows) | set(stocks)):
        f, s = flows.get(end, {}), stocks.get(end, {})
        classes = counts.get(end) or {}
        count = classes.get('total')
        net = f.get('netParent', f.get('netTotal'))
        equity = s.get('equityTotal') - (s.get('minority') or 0) if s.get('equityTotal') is not None else None
        debt, debt_with_leases = _debts(s)
        ebitda = f['ebit'] + f['da'] if f.get('ebit') is not None and f.get('da') is not None else None
        # Money out, shown as a positive number. The sign is the filing's: a quarter can take back part of the year, and a
        # currency gain can turn a period's financial expenses into income (Petrobras in 2025).
        capex, dividends, interest, buyback = (-f[k] + 0.0 if f.get(k) is not None and not math.isnan(f[k]) else None for k in ('capex', 'dividends', 'interestExpense', 'buyback'))
        cash = s['cash'] + (s.get('investments') or 0) if s.get('cash') is not None else None
        rows.append({'end': date.fromisoformat(end), 'revenue': f.get('revenue'), 'grossProfit': f.get('grossProfit'),
                     'ebit': f.get('ebit'), 'ebitda': ebitda, 'da': f.get('da'), 'netIncome': net,
                     # A comparative year has no share count of its own: its reported earnings per share stand in.
                     'eps': net / count if net is not None and count else f.get('_eps'),
                     'financialResult': f.get('financialResult'), 'taxes': f.get('taxes'), 'discontinued': f.get('discontinued'),
                     'operatingCash': f.get('operatingCash'), 'capex': capex,
                     'freeCash': f['operatingCash'] - capex if f.get('operatingCash') is not None and capex is not None else None,
                     'dividends': dividends,
                     'assets': s.get('assets'), 'equity': equity, 'currentAssets': s.get('currentAssets'),
                     'currentLiabilities': s.get('currentLiabilities'), 'cash': cash, 'debt': debt,
                     'debtWithLeases': debt_with_leases, 'inventories': s.get('inventories'), 'ppe': s.get('ppe'),
                     'goodwill': s.get('goodwill'), 'retained': s.get('retained'),
                     'interestExpense': interest, 'buyback': buyback,
                     'sbc': f.get('sbc'), 'rnd': None, 'dilution': _dilution(f.get('_ytdEps'), f.get('_ytdDiluted')),
                     'shares': count, 'sharesOn': classes.get('on'), 'sharesPn': classes.get('pn')})
        if '_fiscal' in f:
            rows[-1]['fiscalYear'], rows[-1]['fiscalQuarter'] = f['_fiscal']
    # A holding whose income is its share of other companies' results leaves the revenue account at zero in every period
    # (BB Seguridade, Caixa Seguridade, Bradespar): it states no revenue, which is not the same as having sold nothing.
    earned = [r['netIncome'] > 0 for r in rows if r['netIncome']]
    if not any(r['revenue'] for r in rows) and sum(earned) > len(earned) / 2:
        for r in rows:
            r['revenue'] = r['grossProfit'] = None
    return _reconcile(rows)[0]


def quarters(cvm_code, cnpj, today=None):
    """Quarter rows in asset_market's shape, oldest first, from the ITR and DFP archives of the last five years."""
    today = today or date.today()
    issuer = _issuer(cvm_code, cnpj)
    if not issuer:
        return [], True
    *read, complete = _collect(issuer, _quarter_archives(today))
    return _quarter_rows(*read), complete


YEARS = 10


def _oldest_year(today):
    """The first year read: the one before the ten shown, for the first one's change over a year. The last year's annual
    filings come out by the end of March."""
    return today.year - YEARS - (1 if today.month > 3 else 2)


def years(cvm_code, cnpj, today=None):
    """Full-year rows, oldest first, for the last ten years and the one before.

    Each annual filing (DFP) also states the year before it, so every other archive is read: six downloads for eleven
    years. A year's own filing wins over the comparative in the next one when both are read."""
    import cvm_financials
    today = today or date.today()
    issuer = _issuer(cvm_code, cnpj)
    if not issuer:
        return [], True
    ytd, stocks, shares, earlier_flows, earlier_stocks, complete = {}, {}, {}, {}, {}, True
    year, oldest = today.year, _oldest_year(today)
    while year >= oldest:
        try:
            with cvm_financials.archive(year) as zipped:
                _read(zipped, 'dfp', year, issuer[0], issuer[1], ytd, stocks, shares, (earlier_flows, earlier_stocks))
            if year == today.year and not any(end.startswith(str(year)) for end in (*ytd, *stocks)):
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
    return _full_years(ytd, stocks, shares, earlier_flows, earlier_stocks, oldest)[-YEARS - 1:], complete


def _full_years(ytd, stocks, shares, earlier_flows, earlier_stocks, oldest):
    """Fiscal year rows from oldest on: a year's own filing wins over the comparative in the next year's."""
    ytd, earlier_flows = _settle(_told(ytd)), _settle(_told(earlier_flows))
    stocks, earlier_stocks = _told(stocks), _told(earlier_stocks)
    _complete(ytd, earlier_flows)
    own, ytd, stocks = ytd, _add_missing(ytd, earlier_flows), _add_missing(stocks, earlier_stocks)
    # The month the latest year ends in, December for nearly all; a year of another length (a new or moved one) stays out.
    closes = max((*ytd, *stocks), default='-12-31')[4:7]  # the month: February ends on the 28th or the 29th
    kept = lambda d: {k: v for k, v in d.items() if k[4:7] == closes and int(k[:4]) > oldest - 1}
    years_only = lambda d: {end: dict(v) for end, v in kept(d).items() if _days(v.get('_start') or end[:4] + '-01-01', end) >= 340}
    flows = years_only(ytd)
    for v in flows.values():
        if 'eps' in v:
            v['_ytdEps'], v['_ytdNet'], v['_eps'], v['_ytdDiluted'] = v['eps'], v.get('netParent', v.get('netTotal')), v['eps'], v.get('epsDiluted')
    return _year_ago(_build(flows, kept(stocks), shares), years_only(own), years_only(earlier_flows))


def _status(exc):
    return getattr(getattr(exc, 'response', None), 'status_code', None)


def read_all(cnpjs, today=None):
    """Every given company's quarters and full years in one pass over CVM's archives, which hold all companies:
    {'quarterly': {cnpj: rows}, 'annual': {cnpj: rows}} and, for each kind, whether every archive was read.

    Reading the archives once costs about what reading them for one company does, so the nightly refresh reads
    them for all the listed companies together. cnpjs are the 14 digits."""
    from agents import cvm_itr
    import cvm_financials
    today = today or date.today()
    wanted, memo = set(cnpjs), {}

    def pick(row):
        raw = row.get('CNPJ_CIA') or ''
        if raw not in memo:
            digits = re.sub(r'\D', '', raw)
            memo[raw] = digits if digits in wanted else None
        return memo[raw]

    out, complete = {}, {}
    for kind in ('quarterly', 'annual'):
        bags, complete[kind] = {}, True
        bag = lambda key: bags.setdefault(key, ({}, {}, {}, ({}, {})))
        if kind == 'quarterly':
            archives = _quarter_archives(today)
            opener = {'dfp': cvm_financials.archive, 'itr': cvm_itr._archive}
        else:
            # Every year's own filing, newest first; the oldest year comes from its successor's comparative.
            archives = [('dfp', y) for y in range(today.year, _oldest_year(today), -1)]
            opener = {'dfp': cvm_financials.archive}
        for archive_kind, year in archives:
            try:
                with opener[archive_kind](year) as zipped:
                    _scan(zipped, archive_kind, year, pick, bag)
            except (requests.RequestException, ValueError, OSError, zipfile.BadZipFile, csv.Error) as exc:
                # Only this year's archive may not be out yet; a past year missing leaves a gap.
                complete[kind] = complete[kind] and _status(exc) == 404 and year == today.year
                logger.info('cvm_fundamentals bulk kind=%s year=%s outcome=unavailable reason=%s', archive_kind, year,
                            _status(exc) or type(exc).__name__)
        found = {}
        for key, (ytd, stocks, shares, earlier) in bags.items():
            rows = _quarter_rows(ytd, stocks, shares, *earlier) if kind == 'quarterly' else \
                _full_years(ytd, stocks, shares, *earlier, _oldest_year(today))[-YEARS - 1:]
            if rows:
                found[key] = rows
        out[kind] = found
        bags.clear()
    for key in set(out['quarterly']) & set(out['annual']):
        _reconcile(out['quarterly'][key], out['annual'][key])
    return out, complete


def _encode(rows):
    clean = lambda v: None if isinstance(v, float) and not math.isfinite(v) else v
    # Each row carries the rules it was read under, so rows a server still running older code saves during a deploy
    # are never taken for current ones.
    return json.dumps([{**{k: (v.isoformat() if k == 'end' else clean(v)) for k, v in row.items()}, 'rules': RULES_CHANGED_AT}
                       for row in rows])


def _decode(rows):
    return [{**{k: v for k, v in row.items() if k != 'rules'}, 'end': date.fromisoformat(row['end'])} for row in rows]


# Rows read under the current rules; an empty list (no statements) holds nothing that could be out of date.
CURRENT = "(jsonb_array_length(rows) = 0 OR rows->0->>'rules' = %s)"


def outdated(cur, since):
    """Whether rows read under older rules were kept after the last all-company read, as a server still running older
    code does during a deploy; the refresh then runs again at once. Rows that read couldn't replace (a ticker no longer
    listed) are older than it, so they never set off another one."""
    cur.execute(f'SELECT EXISTS(SELECT 1 FROM b3_statements WHERE refreshed_at > %s AND NOT {CURRENT})', (since, RULES_CHANGED_AT))
    return bool(cur.fetchone()[0])


def stored(symbol, kind):
    """(rows, complete) kept in the database for the ticker in the last week, or None."""
    from database import get_db_connection
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            cur.execute('''SELECT rows,complete FROM b3_statements WHERE symbol=%s AND kind=%s
                AND refreshed_at > NOW() - make_interval(days => %s) AND ''' + CURRENT, (symbol, kind, STORED_DAYS, RULES_CHANGED_AT))
            row = cur.fetchone()
        return (_decode(row[0] if isinstance(row[0], list) else json.loads(row[0])), bool(row[1])) if row else None
    except Exception:  # noqa: BLE001 - without the database the page reads CVM as before
        logger.info('cvm_fundamentals issuer=%s kind=%s outcome=store_unavailable', symbol, kind)
        return None
    finally:
        if conn:
            conn.close()


def save(entries, conn=None):
    """Keep (symbol, kind, rows, complete) in the database. A read that missed an archive never replaces a complete one,
    unless that one was read under older rules."""
    from database import get_db_connection
    own = conn is None
    try:
        conn = conn or get_db_connection()
        with conn.cursor() as cur:
            for symbol, kind, rows, complete in entries:
                cur.execute('''INSERT INTO b3_statements(symbol,kind,rows,complete) VALUES(%s,%s,%s::jsonb,%s)
                    ON CONFLICT(symbol,kind) DO UPDATE SET rows=EXCLUDED.rows, complete=EXCLUDED.complete, refreshed_at=NOW()
                    WHERE EXCLUDED.complete OR NOT b3_statements.complete OR NOT ''' + CURRENT.replace('rows', 'b3_statements.rows'),
                    (symbol, kind, _encode(rows), complete, RULES_CHANGED_AT))
        conn.commit()
        return True
    except Exception:  # noqa: BLE001
        logger.info('cvm_fundamentals outcome=save_failed entries=%s', len(entries))
        return False
    finally:
        if own and conn:
            conn.close()


def forget(symbol=None):
    """Drop what this server holds in memory, so the next visit reads the database's newer rows."""
    with _lock:
        for key in [k for k in _cache if symbol is None or k[0] == symbol]:
            del _cache[key]


def _load(key):
    symbol, kind = key
    rows, complete, known, saved = [], False, True, False
    try:
        with _work:
            import release_pipeline
            identity = release_pipeline.issuer_identity(symbol)
            known = bool(identity.get('cvm') or identity.get('cnpj'))
            if known:
                rows, complete = (years if kind == 'annual' else quarters)(identity.get('cvm'), identity.get('cnpj'))
        logger.info('cvm_fundamentals issuer=%s kind=%s outcome=%s periods=%s', symbol, kind, 'found' if rows else 'not_found', len(rows))
        # The next visit, on any server and after a deploy, starts from these; kept in the database, this server
        # reads them again within the hour, so a night's refresh shows here too.
        saved = bool(rows) and save([(symbol, kind, rows, complete)])
    except Exception:  # a background read must never take the page down
        logger.exception('cvm_fundamentals issuer=%s outcome=error', symbol)
    finally:
        with _lock:
            if len(_cache) > 500:
                _cache.clear()
            # A read that missed an archive is kept briefly, so the next visit tries the archives again.
            # When the company itself couldn't be identified, the next visit tries again within a couple of minutes.
            _cache[key] = (time.monotonic() + (STORED_SECONDS if saved and complete else READY_SECONDS if rows and complete
                                               else MISS_SECONDS if known else UNKNOWN_SECONDS), rows)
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
    kept = stored(symbol, kind)  # the nightly refresh's rows, so a first visit doesn't wait for CVM
    with _lock:
        if kept and kept[0]:
            _cache[key] = (time.monotonic() + STORED_SECONDS, kept[0])
            (_partial.discard if kept[1] else _partial.add)(key)
            return kept[0]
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
