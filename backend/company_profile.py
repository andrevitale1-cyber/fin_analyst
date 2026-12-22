"""What a company does and which sector it is in, for the asset page's About section and the portfolio's sector chart.

Sector: B3's listed-company detail for Brazilian shares, the SEC's industry code for US ones. Description: the AI's
summary of the business (company_business) once written, until then the lead section of the company's Wikipedia
article, checked to be about a company of that name, else B3's activity line."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import re
import threading
import time
import unicodedata

import requests

logger = logging.getLogger('uvicorn.error')
B3 = re.compile(r'(?:[A-Z]{4}|B3SA)\d{1,2}')
_lock = threading.Lock()
_sectors, _profiles = {}, {}
WEEK, HOUR = 7 * 86400, 3600
HEADERS = {'User-Agent': 'finanalyser/1.0 (company profile)'}

# B3's economic sectors, with the English name the page shows in English.
SECTORS = {'petroleo': ('Petróleo, gás e biocombustíveis', 'Oil, gas and biofuels'),
           'materiais': ('Materiais básicos', 'Basic materials'), 'industriais': ('Bens industriais', 'Industrials'),
           'nao_ciclico': ('Consumo não cíclico', 'Consumer staples'), 'ciclico': ('Consumo cíclico', 'Consumer discretionary'),
           'saude': ('Saúde', 'Health care'), 'tecnologia': ('Tecnologia da informação', 'Information technology'),
           'comunicacoes': ('Comunicações', 'Communications'), 'utilidade': ('Utilidade pública', 'Utilities'),
           'financeiro': ('Financeiro', 'Financials'), 'imobiliario': ('Imobiliário', 'Real estate'),
           'fundos': ('Fundos', 'Funds'), 'bdrs': ('BDRs', 'BDRs'), 'outros': ('Outros', 'Other')}


def _plain(text):
    return unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().upper().strip()


def b3_sector(classification):
    """The economic sector, the first part of B3's 'sector / subsector / segment' line."""
    head = _plain((classification or '').split('/')[0])
    for key, words in (('nao_ciclico', 'NAO CICLICO'), ('ciclico', 'CICLICO'), ('petroleo', 'PETROLEO'), ('materiais', 'MATERIAIS'),
                       ('industriais', 'INDUSTRIA'), ('saude', 'SAUDE'), ('tecnologia', 'TECNOLOGIA'), ('comunicacoes', 'COMUNICA'),
                       ('utilidade', 'UTILIDADE'), ('financeiro', 'FINANC'), ('imobiliario', 'IMOBILI')):
        if words in head:
            return key
    return 'outros' if head else None


def sic_sector(sic):
    """A broad sector from the SEC's four-digit industry code."""
    try:
        n = int(sic)
    except (TypeError, ValueError):
        return None
    ranges = ((1311, 1389, 'petroleo'), (2910, 2999, 'petroleo'), (4610, 4619, 'petroleo'), (2830, 2836, 'saude'),
              (2840, 2844, 'nao_ciclico'), (3570, 3579, 'tecnologia'), (3630, 3639, 'ciclico'), (3711, 3716, 'ciclico'),
              (3840, 3851, 'saude'), (5122, 5122, 'saude'), (5140, 5149, 'nao_ciclico'), (5400, 5499, 'nao_ciclico'),
              (5912, 5912, 'nao_ciclico'), (6500, 6553, 'imobiliario'), (6798, 6798, 'imobiliario'), (7011, 7011, 'ciclico'),
              (7370, 7379, 'tecnologia'), (7800, 7999, 'comunicacoes'), (8000, 8099, 'saude'),
              (100, 999, 'nao_ciclico'), (1000, 1499, 'materiais'), (1500, 1799, 'industriais'), (2000, 2199, 'nao_ciclico'),
              (2200, 2399, 'ciclico'), (2400, 2699, 'materiais'), (2700, 2799, 'comunicacoes'), (2800, 2899, 'materiais'),
              (3000, 3099, 'materiais'), (3100, 3199, 'ciclico'), (3200, 3399, 'materiais'), (3400, 3569, 'industriais'),
              (3580, 3599, 'industriais'), (3600, 3699, 'tecnologia'), (3700, 3799, 'industriais'), (3800, 3899, 'tecnologia'),
              (3900, 3999, 'ciclico'), (4000, 4799, 'industriais'), (4800, 4899, 'comunicacoes'), (4900, 4999, 'utilidade'),
              (5000, 5199, 'industriais'), (5200, 5999, 'ciclico'), (6000, 6799, 'financeiro'), (7000, 8999, 'industriais'))
    return next((key for low, high, key in ranges if low <= n <= high), 'outros')


def _b3_detail(symbol):
    import release_pipeline
    identity = release_pipeline.issuer_identity(symbol)
    if not identity.get('cvm'):
        return {}
    query = base64.b64encode(json.dumps({'codeCVM': str(identity['cvm']), 'language': 'pt-br'}, separators=(',', ':')).encode()).decode()
    try:
        response = requests.get('https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/GetDetail/' + query, timeout=6)
        response.raise_for_status()
        body = response.json()
    except (requests.RequestException, ValueError):
        # B3's detail service fails at times: the company is still known by name, without its sector line.
        logger.info('company_profile issuer=%s outcome=b3_detail_unavailable', symbol)
        return {'name': identity.get('name'), 'legal': identity.get('name'), 'partial': True}
    body = body[0] if isinstance(body, list) and body else body
    if not isinstance(body, dict):
        return {'name': identity.get('name')}
    return {'name': (body.get('tradingName') or identity.get('name') or '').strip(), 'legal': identity.get('name'),
            'classification': body.get('industryClassification'), 'activity': (body.get('activity') or '').strip(),
            'website': body.get('website'), 'segment': _text(identity.get('segment')),
            'registrar': _text(body.get('institutionCommon') or body.get('institutionPreferred'))}


def _sec_detail(symbol):
    from agents.sec_fetcher import SECFetcher
    fetcher = SECFetcher()
    rows = [r for r in fetcher._catalog() if isinstance(r, dict) and r.get('ticker') == symbol.replace('.', '-')]
    if len(rows) != 1:
        return {}
    info = fetcher._get(f'https://data.sec.gov/submissions/CIK{str(int(rows[0]["cik_str"])).zfill(10)}.json').json()
    address = (info.get('addresses') or {}).get('business') or {}
    city = ', '.join(_text(x) for x in (address.get('city'), address.get('stateOrCountryDescription') or address.get('stateOrCountry')) if _text(x))
    exchanges = [_text(x) for x in info.get('exchanges') or [] if _text(x)]
    return {'name': rows[0].get('title'), 'legal': info.get('name'), 'sic': info.get('sic'), 'industry': info.get('sicDescription'),
            'website': info.get('website'), 'city': city.title() if city.isupper() else city, 'segment': exchanges[0] if exchanges else None}


def _detail(symbol):
    if not B3.fullmatch(symbol):
        found = _sec_detail(symbol)
        return {**found, 'sector': sic_sector(found.get('sic'))} if found else {}
    suffix = int(re.search(r'\d+$', symbol).group())
    found = _b3_detail(symbol) if suffix < 31 else {}
    sector = b3_sector(found.get('classification'))
    if not sector and not found.get('partial'):  # a unit's detail that failed to load says nothing about it being a fund
        sector = 'bdrs' if suffix >= 31 else 'fundos' if suffix == 11 else None
    parts = [p.strip() for p in (found.get('classification') or '').split('/') if p.strip()]
    return {**found, 'sector': sector, 'industry': parts[-1] if parts else None}


def _text(value, limit=80):
    """A short plain string from a source field, or None."""
    if not isinstance(value, str):
        return None
    value = re.sub(r'\s+', ' ', value).strip()
    return value[:limit] if value else None


def sector_of(symbol):
    """The sector key for one ticker, cached for a week; None when no source could tell."""
    with _lock:
        cached = _sectors.get(symbol)
        if cached and cached[0] > time.monotonic():
            return cached[1]
    try:
        detail = _detail(symbol)
    except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError):
        logger.info('company_profile issuer=%s outcome=detail_unavailable', symbol)
        detail = {}
    with _lock:
        if len(_sectors) > 4096:
            _sectors.clear()
        _sectors[symbol] = (time.monotonic() + (WEEK if detail.get('sector') and not detail.get('partial') else HOUR), detail)
    return detail


def sectors(symbols, lang='pt'):
    """{symbol: {'key', 'label'}} for each ticker, read side by side."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        details = dict(zip(symbols, pool.map(sector_of, symbols)))
    index = 0 if lang == 'pt' else 1
    out = {}
    for symbol, detail in details.items():
        key = detail.get('sector') or 'outros'
        out[symbol] = {'key': key, 'label': SECTORS[key][index]}
    return out


COMPANY_WORDS = re.compile(r'\b(EMPRESA|COMPANHIA|BANCO|MULTINACIONAL|CONGLOMERADO|HOLDING|FABRICANTE|VAREJISTA|INSTITUICAO FINANCEIRA|'
                           r'SOCIEDADE ANONIMA|ESTATAL|COMPANY|CORPORATION|BANK|MANUFACTURER|RETAILER|CONGLOMERATE|FIRM|ENTERPRISE)\b')
SUFFIXES = re.compile(r'\b(S\.?\s?A\.?|S/A|CIA\.?|CORP(ORATION)?\.?|INC\.?|LTDA\.?|PLC|N\.?V\.?|LTD\.?|CO\.?|HOLDINGS?|GROUP|'
                      r'PARTICIPACOES|PART|ON|PN|NM|N1|N2)\b', re.I)


def _core(name):
    words = [w for w in re.split(r'[^A-Z0-9&]+', SUFFIXES.sub(' ', _plain(name))) if len(w) >= 2]
    return words


def wikipedia(names, lang):
    """The lead section of the first article that reads as one about this company, its link and its Wikidata id, or Nones."""
    host = f'https://{lang}.wikipedia.org'
    for name in [n for n in names if n]:
        core = _core(name)
        if not core:
            continue
        response = requests.get(host + '/w/api.php', headers=HEADERS, timeout=6, params={
            'action': 'query', 'format': 'json', 'generator': 'search', 'gsrsearch': ' '.join(core), 'gsrlimit': 3,
            'prop': 'extracts|info|pageprops', 'exintro': 1, 'explaintext': 1, 'inprop': 'url', 'redirects': 1})
        response.raise_for_status()
        pages = sorted((response.json().get('query') or {}).get('pages', {}).values(), key=lambda p: p.get('index', 99))
        for page in pages:
            text = (page.get('extract') or '').strip()
            if 'disambiguation' in (page.get('pageprops') or {}) or len(text) < 120:
                continue
            plain = _plain(text[:600])
            if all(w in plain for w in core[:2]) and COMPANY_WORDS.search(plain):
                return _trim(text), page.get('fullurl'), (page.get('pageprops') or {}).get('wikibase_item')
    return None, None, None


def _claims(entity, prop):
    """The values of a property, current ones only: preferred-rank claims when there are any, without ended ones."""
    claims = [c for c in (entity.get('claims') or {}).get(prop, []) if isinstance(c, dict) and c.get('rank') != 'deprecated'
              and not (c.get('qualifiers') or {}).get('P582')]
    preferred = [c for c in claims if c.get('rank') == 'preferred']
    return [c.get('mainsnak', {}).get('datavalue', {}).get('value') for c in preferred or claims]


def _point_in_time(claim):
    for q in ((claim.get('qualifiers') or {}).get('P585') or []):
        value = (q.get('datavalue') or {}).get('value') or {}
        if isinstance(value, dict) and value.get('time'):
            return value['time'].lstrip('+')
    return ''


def wikidata(item, lang):
    """Founding year, headquarters, employees and chief executive from the company's Wikidata item."""
    if not re.fullmatch(r'Q\d{1,12}', item or ''):
        return {}
    response = requests.get(f'https://www.wikidata.org/wiki/Special:EntityData/{item}.json', headers=HEADERS, timeout=6)
    response.raise_for_status()
    entity = (response.json().get('entities') or {}).get(item) or {}
    out = {}
    founded = next((v.get('time') for v in _claims(entity, 'P571') if isinstance(v, dict) and v.get('time')), None)
    year = re.match(r'[+]?(\d{4})-', founded or '')
    if year:
        out['founded'] = int(year.group(1))
    # The headcount with the latest date, the preferred one when the item marks one.
    counts = [c for c in (entity.get('claims') or {}).get('P1128', []) if isinstance(c, dict) and c.get('rank') != 'deprecated'
              and not (c.get('qualifiers') or {}).get('P582') and isinstance(((c.get('mainsnak') or {}).get('datavalue') or {}).get('value'), dict)]
    if counts:
        best = max(counts, key=lambda c: (c.get('rank') == 'preferred', _point_in_time(c)))
        try:
            out['employees'] = int(float(best['mainsnak']['datavalue']['value']['amount']))
        except (KeyError, TypeError, ValueError):
            pass
    ids = {key: next((v.get('id') for v in _claims(entity, prop) if isinstance(v, dict) and re.fullmatch(r'Q\d+', v.get('id') or '')), None)
           for key, prop in (('headquarters', 'P159'), ('ceo', 'P169'), ('country', 'P17'))}
    wanted = [q for q in ids.values() if q]
    if wanted:
        response = requests.get('https://www.wikidata.org/w/api.php', headers=HEADERS, timeout=6, params={
            'action': 'wbgetentities', 'ids': '|'.join(wanted), 'props': 'labels', 'languages': f'{lang}|en', 'format': 'json'})
        response.raise_for_status()
        labels = response.json().get('entities') or {}
        for key, q in ids.items():
            names = (labels.get(q) or {}).get('labels') or {}
            label = (names.get(lang) or names.get('en') or {}).get('value')
            if _text(label):
                out[key] = _text(label)
    return out


def _trim(text, limit=1400):
    paragraphs = [p.strip() for p in text.split('\n') if p.strip()]
    out = ''
    for p in paragraphs:
        if len(out) + len(p) > limit and out:
            break
        out = (out + '\n\n' + p).strip()
    if len(out) > limit:
        cut = out[:limit]
        out = cut[:cut.rfind('. ') + 1] or cut
    return out


def profile(symbol, lang='pt'):
    """Name, sector, industry, website and a description with its source, cached for a week."""
    key = (symbol, lang)
    with _lock:
        cached = _profiles.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
    detail = sector_of(symbol)
    about, url, item, facts = None, None, None, {}
    # A lookup that failed, or came back without B3's detail, is kept only an hour, so its cards come back soon.
    failed = not detail or bool(detail.get('partial'))
    try:
        about, url, item = wikipedia([detail.get('name'), detail.get('legal')] if detail else [symbol], lang)
    except (requests.RequestException, ValueError):
        logger.info('company_profile issuer=%s outcome=wikipedia_unavailable', symbol)
        failed = True
    if item:
        try:
            facts = wikidata(item, lang)
        except (requests.RequestException, ValueError, TypeError, KeyError):
            logger.info('company_profile issuer=%s outcome=wikidata_unavailable', symbol)
            failed = True
    source = {'name': 'Wikipedia', 'url': url} if about else None
    if not about and detail.get('activity'):
        about, source = detail['activity'][:1400], {'name': 'B3', 'url': None}
    # The AI's fuller summary of the business and its segments replaces the encyclopedia's once it is written.
    import company_business
    # Only for a company that B3, CVM or the SEC identified, so a made-up ticker never starts a summary.
    written, writing = company_business.description(symbol, lang, detail.get('name') or detail.get('legal') or symbol, forget,
                                                    known=bool(detail.get('name') or detail.get('legal')))
    if written:
        about, source = written['text'], written['source']
    sector = detail.get('sector')
    result = {'symbol': symbol, 'name': detail.get('name'), 'sector': SECTORS[sector][0 if lang == 'pt' else 1] if sector else None,
              'industry': detail.get('industry'), 'website': _website(detail.get('website')), 'about': about, 'source': source,
              'founded': facts.get('founded'), 'headquarters': facts.get('headquarters') or detail.get('city'),
              'employees': facts.get('employees'), 'ceo': facts.get('ceo'), 'segment': detail.get('segment'),
              'registrar': detail.get('registrar'),
              # Shares and units on B3 are Brazilian companies; BDRs (31 and up) stand for foreign ones.
              'country': facts.get('country') or (('Brasil' if lang == 'pt' else 'Brazil')
                                                  if B3.fullmatch(symbol) and int(re.search(r'\d+$', symbol).group()) < 31 else None),
              'aboutPending': bool(writing)}
    with _lock:
        if len(_profiles) > 4096:
            _profiles.clear()
        # While the summary is being written the profile is asked again shortly, so keep it only a minute.
        # A summary held back by the server's limits (writing is None) is tried again within the hour.
        _profiles[key] = (time.monotonic() + (60 if writing else HOUR if writing is None or failed or not about else WEEK), result)
    return result


def forget(symbol):
    """Drop a company's cached profiles, so the next visit picks up its new summary."""
    with _lock:
        for key in [k for k in _profiles if k[0] == symbol]:
            _profiles.pop(key, None)


def _website(value):
    value = (value or '').strip()
    if not value:
        return None
    value = value if value.startswith(('http://', 'https://')) else 'https://' + value
    return value if re.fullmatch(r'https?://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(/[^\s]*)?', value) else None
