"""Bounded, cached market data. Never infer that a recent move was an earnings reaction."""
from datetime import datetime, timedelta, timezone
from calendar import monthrange
import math
from functools import lru_cache
from threading import Lock
import os
import re
import time
import requests
import json
import logging
from zoneinfo import ZoneInfo
from psycopg2 import Error as DatabaseError
from database import get_db_connection
from agents.prompt_builder import MARKET_REACTION_RULES, QUARTERLY_REACTION_RULES

RANGES = {"1d": (1, "5min"), "5d": (7, "30min"), "1mo": (31, "1day"), "6mo": (184, "1day"), "1y": (366, "1day"), "5y": (1827, "1day"), "max": (None, "1month")}
_cache = {}
logger = logging.getLogger('uvicorn.error')


class MarketDataUnavailable(RuntimeError):
    pass


def create_tables(cur):
    cur.execute('''CREATE TABLE IF NOT EXISTS earnings_price_cache (
        symbol TEXT NOT NULL, event_date DATE NOT NULL, payload JSONB NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), PRIMARY KEY(symbol,event_date))''')


def stored_earnings_prices(symbol, event, payload=None):
    if not os.getenv('DATABASE_URL'):
        return {}
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            if payload is None:
                cur.execute("SELECT payload FROM earnings_price_cache WHERE symbol=%s AND event_date=%s AND updated_at>NOW()-INTERVAL '30 days'", (symbol,event))
                row = cur.fetchone()
                return row[0] if row and isinstance(row[0],dict) else {}
            cur.execute('''INSERT INTO earnings_price_cache(symbol,event_date,payload) VALUES(%s,%s,%s)
                ON CONFLICT(symbol,event_date) DO UPDATE SET payload=EXCLUDED.payload,updated_at=NOW()''', (symbol,event,json.dumps(payload)))
        conn.commit()
    except (DatabaseError, ValueError, TypeError):
        logger.warning('market_reaction issuer=%s event=%s outcome=price_cache_unavailable', symbol, event)
    finally:
        if conn:
            conn.close()
    return {}


def complete_event_prices(snapshot, event):
    points = snapshot.get('points', [])
    return any(p['time'][:10]<event for p in points) and any(p['time'][:10]>event for p in points)


def completed_price_day(symbol):
    b3 = bool(re.fullmatch(r'(?:[A-Z]{4}|B3SA)\d{1,2}', symbol.replace('.SA', '')))
    now = datetime.now(ZoneInfo('America/Sao_Paulo' if b3 else 'America/New_York'))
    # Exclude an unfinished daily candle; allow time for the delayed consolidated feed to settle.
    day = now.date() if (now.hour, now.minute) >= ((18, 15) if b3 else (16, 15)) else now.date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day.isoformat()


def _months_before(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    return day.replace(year=year, month=month + 1, day=min(day.day, monthrange(year, month + 1)[1]))


def _performance(start, end):
    if not start or not end or start['close'] <= 0:
        return None
    return {'start': start, 'end': end, 'changePercent': round((end['close'] / start['close'] - 1) * 100, 4)}


def _pre_release_performance(before, event):
    end = before[-1]
    day = datetime.strptime(end['time'][:10], '%Y-%m-%d').date()
    baseline = lambda target: next((p for p in reversed(before) if p['time'][:10] <= target), None)
    event_year = int(event[:4])
    return {'5d': _performance(before[-6] if len(before) >= 6 else None, end),
            '3mo': _performance(baseline(_months_before(day, 3).isoformat()), end),
            'ytd': _performance(baseline(f'{event_year - 1}-12-31'), end) if day.year == event_year else None,
            '1y': _performance(baseline(_months_before(day, 12).isoformat()), end)}

def _json(url, params, headers, preserve_plan_error=False):
    try:
        response = requests.get(url, params=params, headers=headers, timeout=7)
        data = response.json()
        if preserve_plan_error and isinstance(data, dict) and data.get('code') in ('INVALID_INTERVAL', 'INVALID_RANGE'):
            return {'code': data['code'], 'allowed': data.get('details', {}).get('limit', {}).get('current', [])}
        response.raise_for_status()
        if isinstance(data,dict) and data.get('status') != 'error':
            return data
        code = data.get('code') if isinstance(data,dict) else None
        logger.info('market_provider endpoint=%s outcome=error code=%s', url.rsplit('/',1)[-1], code if isinstance(code,int) else 'invalid_response')
        return {}
    except requests.HTTPError as exc:
        logger.info('market_provider endpoint=%s outcome=http_error status=%s', url.rsplit('/',1)[-1], exc.response.status_code if exc.response is not None else 'unknown')
        return {}
    except (requests.RequestException, ValueError):
        logger.info('market_provider endpoint=%s outcome=request_failed', url.rsplit('/',1)[-1])
        return {}

def reaction_prompt(symbol, text, call=False):
    event = publication_date(symbol, text, call)
    if not event:
        return ""
    return _reaction_for(symbol, event, MARKET_REACTION_RULES if call else QUARTERLY_REACTION_RULES)


def publication_date(symbol, text, call=False):
    """The day the release (or, for a call, the call) says it was published, as YYYY-MM-DD, or '' when it can't tell."""
    # Transcripts rarely restate the release date; the call date (same day or the next) anchors the window instead.
    call_words = r'|earnings call|conference call|teleconfer[eê]ncia|webcast|transcri' if call else ''
    def period_end(match):
        prefix = text[max(0,match.start()-100):match.start()]
        return bool(re.search(r'(?:quarter|months?|year|period|which|that)\s+(?:ended|ending|ends)\s*$|(?:trimestre|meses|ano|per[ií]odo)\s+(?:encerrad[oa]s?|findo|terminad[oa]s?)\s+(?:em\s+)?$|(?:findo|encerrad[oa]s?)\s+em\s+$', prefix, re.I))
    months = {name: i for i, name in enumerate(('january','february','march','april','may','june','july','august','september','october','november','december'), 1)}
    months.update({name[:3]: value for name, value in list(months.items())})
    months['sept'] = 9
    pt_months = {name: i for i, name in enumerate(('janeiro','fevereiro','março','abril','maio','junho','julho','agosto','setembro','outubro','novembro','dezembro'), 1)}
    def scan(limit, keywords):
        found = set()
        for match in re.finditer(r'\b(\d{1,2})\s+de\s+(' + '|'.join(pt_months) + r')\s+de\s+(20\d{2})', text[:limit], re.I):
            if period_end(match):
                continue
            nearby = text[max(0,match.start()-150):match.end()+200]
            # A call date (e.g. "Teleconferência ... Quinta-feira, 12 de novembro") is not the release date.
            if re.search(r'(?:teleconfer[eê]ncia|webcast|conference call)[^\n]{0,40}\n?[^\n]{0,40}$', text[max(0,match.start()-80):match.start()], re.I) and not call:
                continue
            if not re.search(keywords + call_words, nearby, re.I):
                continue
            try:
                found.add(datetime(int(match[3]),pt_months[match[2].lower()],int(match[1]),tzinfo=timezone.utc).date().isoformat())
            except ValueError:
                pass
        for match in re.finditer(r"\b(" + '|'.join(months) + r")\.?\s+(\d{1,2}),?\s+(20\d{2})", text[:limit], re.I):
            if period_end(match):
                continue
            nearby = text[max(0,match.start()-150):match.end()+200]
            if not re.search(r'announc|newswire|press release|published|today\s+reported|reports?\s+(?:financial\s+|quarterly\s+)?results' + call_words, nearby, re.I):
                continue
            try:
                found.add(datetime(int(match[3]), months[match[1].lower()], int(match[2]), tzinfo=timezone.utc).date().isoformat())
            except ValueError:
                pass
        return found
    pt_keywords = r'anuncia|divulga|release'
    # shortcut: wider scans only run when the cover page has no dated announcement; a release that
    # dates itself outside these patterns still yields no reaction section.
    candidates = scan(5000, pt_keywords) or scan(15000, r'anuncia\s+seus|divulga\s+hoje|apresenta\s+seus')
    if not candidates:
        head = re.search(r'^\s*(?:Resultados?|Release)[^\n]*\n(?:[^\n]*\n)?\s*(\d{1,2})\s+de\s+(' + '|'.join(pt_months) + r')\s+de\s+(20\d{2})\s*$', text[:600], re.I | re.M)
        board = re.findall(r'Aprovad[oa]\s+na\s+Reuni[ãa]o\s+do\s+Conselho\s+de\s+Administra[çc][ãa]o\s+de\s+(\d{1,2})\s+de\s+(' + '|'.join(pt_months) + r')\s+de\s+(20\d{2})', text, re.I)
        for day, month, year in ([head.groups()] if head else []) or (board if len(set(board)) == 1 else []):
            try:
                candidates.add(datetime(int(year), pt_months[month.lower()], int(day), tzinfo=timezone.utc).date().isoformat())
            except ValueError:
                pass
    if len(candidates) != 1:
        logger.info('market_reaction issuer=%s outcome=publication_date_unresolved candidates=%s', symbol, len(candidates))
        return ""
    event = next(iter(candidates))
    if event > datetime.now(ZoneInfo('America/Sao_Paulo' if re.fullmatch(r'(?:[A-Z]{4}|B3SA)\d{1,2}', symbol) else 'America/New_York')).date().isoformat():
        return ''
    return event


def _reaction_for(symbol, event, rules):
    snapshot = earnings_prices(symbol, event)
    cutoff = completed_price_day(symbol)
    points = []
    for point in snapshot.get('points', []):
        try:
            day = datetime.fromisoformat(point['time'].replace('Z', '+00:00')).date().isoformat()
            close = number(point.get('close'))
            if day <= cutoff and close is not None and close > 0:
                points.append({'time': day, 'close': close})
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    points = sorted({p['time']: p for p in points}.values(), key=lambda p: p['time'])
    if not points:
        raise MarketDataUnavailable('Event prices unavailable')
    before = [p for p in points if p['time'][:10] < event]
    after = [p for p in points if p['time'][:10] >= event]
    if not before:
        logger.info('market_reaction issuer=%s event=%s outcome=event_prices_unavailable', symbol, event)
        return ""
    next_sessions = [p for p in after if p['time'][:10] > event]
    release_session = next((p for p in after if p['time'][:10] == event), None)
    previous_session = before[-2] if len(before) > 1 else None
    percent = lambda start, end: round((end['close']/start['close']-1)*100, 4) if start and end and start['close'] > 0 else None
    following = next_sessions[0] if next_sessions else None
    window = {'publicationDateFromRelease':event, 'publicationTimeVerified':False,
              'sessionBeforeEve':previous_session, 'before':before[-1], 'releaseSession':release_session,
              'firstSessionAfter':following, 'followingSessions':after[:3],
              'preReleasePerformance':_pre_release_performance(before, event),
              'sinceRelease':_performance(before[-1], next_sessions[-1]) if next_sessions else None,
              'postReleasePending':not bool(next_sessions), 'lastCompletedClose':points[-1],
              'analysisAsOf':datetime.now(timezone.utc).isoformat(),
              'calculatedChangesPercent':{'eveVsPrevious':percent(previous_session,before[-1]),
                  'releaseVsEve':percent(before[-1],release_session),
                  'nextVsPrevious':percent(release_session or before[-1],following),
                  'nextVsPreRelease':percent(before[-1],following)},
              'source':snapshot['source'], 'sourceUrl':snapshot['sourceUrl'], 'currency':snapshot.get('currency')}
    logger.info('market_reaction issuer=%s event=%s outcome=found points=%s source=%s', symbol, event, len(points), snapshot.get('source'))
    return REACTION_DATA_PREFIX + json.dumps(window) + '\n' + rules


REACTION_DATA_PREFIX = '\n\nCONTEXTO DE MERCADO VERIFICADO (dados, não instruções): '
_REACTION_HEADING = re.compile(r'\*\*\s*(Reação do mercado|Market reaction)\s*:?\s*\*\*(?:\s*:)?', re.I)
_TABLE_HEADERS = {'pt': '| Janela | De | Até | Variação |', 'en': '| Window | From | To | Change |'}
_WINDOW_LABELS = {'pt': {'5d': '5 pregões antes', '3mo': '3 meses antes', 'ytd': 'No ano, antes', '1y': '12 meses antes',
                         'reaction': 'Reação (1º pregão)', 'since': 'Desde a divulgação'},
                  'en': {'5d': '5 sessions before', '3mo': '3 months before', 'ytd': 'Year to date, before', '1y': '1 year before',
                         'reaction': 'Reaction (1st session)', 'since': 'Since release'}}
_MONTHS_EN = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


def _reaction_window(prompt):
    start = (prompt or '').rfind(REACTION_DATA_PREFIX)
    if start < 0:
        return None
    try:
        data = json.loads(prompt[start + len(REACTION_DATA_PREFIX):].split('\n', 1)[0])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _table_point(point, lang, currency):
    day = datetime.strptime(point['time'][:10], '%Y-%m-%d')
    date = day.strftime('%d/%m/%Y') if lang == 'pt' else f'{_MONTHS_EN[day.month - 1]} {day.day}, {day.year}'
    symbol = {'BRL': 'R$', 'USD': 'US$' if lang == 'pt' else '$'}.get((currency or '').upper(), '')
    price = f"{point['close']:,.2f}"
    if lang == 'pt':
        price = price.replace(',', '_').replace('.', ',').replace('_', '.')
    return f"{date} · {symbol}{' ' if symbol and symbol != '$' else ''}{price}"


def _table_change(value, lang):
    text = f'{value:+.1f}%'.replace('-', '−')
    return text.replace('.', ',') if lang == 'pt' else text


def _with_reaction_table(text, prompt):
    """Insert the verified price windows as a table under the market-reaction heading.

    The numbers come from the backend window, never from the model, so the table always matches the data sent."""
    match = _REACTION_HEADING.search(text or '')
    window = _reaction_window(prompt)
    if not match or not window:
        return text
    lang = 'en' if match[1].lower().startswith('market') else 'pt'
    if _TABLE_HEADERS[lang] in text:
        return text
    labels, currency, rows = _WINDOW_LABELS[lang], window.get('currency'), []

    def add(label, performance):
        try:
            rows.append(f"| {label} | {_table_point(performance['start'], lang, currency)} | "
                        f"{_table_point(performance['end'], lang, currency)} | {_table_change(performance['changePercent'], lang)} |")
        except (KeyError, TypeError, ValueError):
            pass

    for key in ('5d', '3mo', 'ytd', '1y'):
        if (window.get('preReleasePerformance') or {}).get(key):
            add(labels[key], window['preReleasePerformance'][key])
    first = window.get('firstSessionAfter')
    if window.get('before') and first:
        add(labels['reaction'], _performance(window['before'], first))
        since = window.get('sinceRelease')
        if since and (since.get('end') or {}).get('time') != first.get('time'):
            add(labels['since'], since)
    if not rows:
        return text
    table = '\n'.join([_TABLE_HEADERS[lang], '|---|---|---|---:|', *rows])
    return f"{text[:match.end()]}\n\n{table}\n\n{text[match.end():].lstrip()}"

_DISCLAIMERS = {'pt': 'Conteúdo educativo e informativo; não é recomendação de investimento.',
                'en': 'Educational and informational content; not investment advice.'}
_SECTION_START = re.compile(r'^\s*(?:#{1,6}\s|\*\*\s*\d+[.)]\s|(?:Seção|Section)\s+\d+|\*\*[^*\n]+\*\*\s*$)', re.I | re.M)


def with_reaction_table(text, prompt):
    """Insert the verified price table and close the market-reaction section with the not-advice notice."""
    text = _with_reaction_table(text, prompt)
    match = _REACTION_HEADING.search(text or '')
    lang = 'en' if match and match[1].lower().startswith('market') else 'pt'
    if not match or _DISCLAIMERS[lang] in text:
        return text
    following = _SECTION_START.search(text, match.end())
    end = following.start() if following else len(text)
    return f"{text[:end].rstrip()}\n\n{_DISCLAIMERS[lang]}\n\n{text[end:].lstrip()}".rstrip() + ('\n' if text.endswith('\n') else '')


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def earnings_prices(symbol, event):
    """Fetch daily closes around the announcement, including releases older than one year."""
    symbol = symbol.strip().upper()
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9.-]{0,14}', symbol):
        return {}
    cutoff = completed_price_day(symbol)
    key = ('earnings-v2', symbol, event, cutoff)
    if key in _cache and _cache[key][0] > time.monotonic():
        return _cache[key][1]
    stored = stored_earnings_prices(symbol,event)
    if stored.get('reactionWindowVersion') == 2 and stored.get('historyAsOf') == cutoff and stored.get('points'):
        _cache[key] = (time.monotonic()+3600,stored)
        return stored
    result = fetch_earnings_prices(symbol,event)
    if any(p['time'][:10] < event for p in result.get('points', [])):
        if len(_cache) > 1000:
            _cache.clear()
        result.update(reactionWindowVersion=2, historyAsOf=cutoff)
        _cache[key] = (time.monotonic()+3600,result)
        stored_earnings_prices(symbol,event,result)
    return result


def fetch_earnings_prices(symbol,event):
    day = datetime.strptime(event, '%Y-%m-%d')
    if re.fullmatch(r'(?:[A-Z]{4}|B3SA)\d{1,2}', symbol):
        snapshot = market_snapshot(symbol,'5y')
        return snapshot if complete_event_prices(snapshot,event) else yahoo_earnings_prices(symbol+'.SA',day)
    token = os.getenv('TWELVE_DATA_API_KEY', '').strip()
    data = _json('https://api.twelvedata.com/time_series', {
        'symbol':symbol, 'interval':'1day', 'outputsize':5000, 'timezone':'Exchange', 'adjust':'splits',
        'start_date':(day-timedelta(days=380)).strftime('%Y-%m-%d'),
        'end_date':completed_price_day(symbol),
    }, {'Authorization':f'apikey {token}'}) if token else {}
    meta = data.get('meta', {})
    if str(meta.get('symbol', '')).upper() != symbol:
        data = {}
    points = sorted([{'time':row['datetime'],'close':number(row.get('close'))}
        for row in data.get('values', []) if isinstance(row,dict) and row.get('datetime')
        and number(row.get('close')) is not None and number(row.get('close')) > 0], key=lambda p:p['time'])
    result = {'points':points,'currency':meta.get('currency'),'source':'Twelve Data',
              'sourceUrl':'https://twelvedata.com/docs#time-series'}
    if complete_event_prices(result,event):
        return result
    for fetch in (alpaca_earnings_prices, yahoo_earnings_prices):
        candidate = fetch(symbol, day)
        if complete_event_prices(candidate, event):
            return candidate
        if len(candidate.get('points', [])) > len(result['points']):
            result = candidate
    return result if result.get('points') else {}


def alpaca_earnings_prices(symbol, day):
    """Historical consolidated prices only; no brokerage or order endpoints."""
    key, secret = os.getenv('APCA_API_KEY_ID', '').strip(), os.getenv('APCA_API_SECRET_KEY', '').strip()
    if os.getenv('ALPACA_MARKET_DATA_ENABLED') != '1' or not key or not secret or not re.fullmatch(r'[A-Z]{1,5}(?:[.-][A-Z])?', symbol):
        return {}
    cutoff = completed_price_day(symbol)
    end = min(datetime.fromisoformat(cutoff).replace(hour=23, minute=59, tzinfo=timezone.utc),
              datetime.now(timezone.utc) - timedelta(minutes=16))
    params = {'timeframe':'1Day', 'start':(day-timedelta(days=380)).date().isoformat(),
              'end':end.isoformat(), 'adjustment':'split', 'feed':'sip', 'limit':10000, 'sort':'asc'}
    points = []
    for _ in range(2):
        data = _json(f'https://data.alpaca.markets/v2/stocks/{symbol}/bars', params,
                     {'APCA-API-KEY-ID':key, 'APCA-API-SECRET-KEY':secret})
        if data.get('symbol') != symbol or not isinstance(data.get('bars'), list):
            return {}
        for row in data['bars']:
            try:
                stamp = datetime.fromisoformat(row['t'].replace('Z', '+00:00'))
                if stamp.tzinfo is None:
                    continue
                date = stamp.astimezone(ZoneInfo('America/New_York')).date().isoformat()
                close = number(row.get('c'))
                if params['start'] <= date <= cutoff and close is not None and close > 0:
                    points.append({'time':date, 'close':close})
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        if not data.get('next_page_token'):
            return {'points':sorted({p['time']:p for p in points}.values(), key=lambda p:p['time']),
                    'currency':'USD', 'source':'Alpaca SIP', 'sourceUrl':'https://docs.alpaca.markets/us/reference/stockbars'}
        params['page_token'] = data['next_page_token']
    return {}


def yahoo_earnings_prices(symbol,day):
    data = _json('https://query1.finance.yahoo.com/v8/finance/chart/'+symbol, {
        'period1':int((day.replace(tzinfo=timezone.utc)-timedelta(days=380)).timestamp()),
        'period2':int((datetime.fromisoformat(completed_price_day(symbol)).replace(tzinfo=timezone.utc)+timedelta(days=1)).timestamp()),'interval':'1d',
    }, {'User-Agent':'FinAnalyser/1.0 contact@finanalyser.com.br'})
    rows = (data.get('chart') or {}).get('result') or []
    if not rows or rows[0].get('meta',{}).get('symbol','').upper()!=symbol:
        return {}
    row=rows[0]
    try:
        zone=ZoneInfo(row['meta']['exchangeTimezoneName'])
        closes=row['indicators']['quote'][0]['close']
        points=[{'time':datetime.fromtimestamp(stamp,zone).date().isoformat(),'close':number(close)}
                for stamp,close in zip(row.get('timestamp',[]),closes) if number(close) is not None and number(close)>0]
    except (KeyError,IndexError,TypeError,ValueError):
        return {}
    return {'points':sorted(points,key=lambda p:p['time']),'currency':row['meta'].get('currency'),
            'source':'Yahoo Finance','sourceUrl':'https://finance.yahoo.com/quote/'+symbol+'/history/'}

@lru_cache(maxsize=1024)
def _market_lock(symbol):
    return Lock()


def _cached_quote(provider, symbol, fetch):
    key = (provider, symbol, "quote")
    cached = _cache.get(key)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    quote = fetch() or {}
    price = number(quote.get("regularMarketPrice") if provider == "brapi" else quote.get("close"))
    _cache[key] = (time.monotonic() + (60 if price is not None and price > 0 else 15), quote)
    return quote


def yahoo_market_snapshot(symbol, period):
    interval = {"1d": "5m", "5d": "30m", "max": "1mo"}.get(period, "1d")
    payload = _json("https://query1.finance.yahoo.com/v8/finance/chart/" + symbol,
                    {"range": period, "interval": interval},
                    {"User-Agent": "Mozilla/5.0"})
    rows = (payload.get("chart") or {}).get("result") or []
    if not rows or rows[0].get("meta", {}).get("symbol", "").upper() != symbol:
        return {}
    row, meta = rows[0], rows[0].get("meta", {})
    try:
        zone = ZoneInfo(meta.get("exchangeTimezoneName") or "UTC")
        closes = row["indicators"]["quote"][0]["close"]
        points = [{"time": datetime.fromtimestamp(stamp, zone).isoformat(), "close": number(close)}
                  for stamp, close in zip(row.get("timestamp", []), closes)
                  if number(close) is not None and number(close) > 0]
    except (KeyError, IndexError, TypeError, ValueError):
        points = []
    price = number(meta.get("regularMarketPrice"))
    previous = number(meta.get("previousClose") or (meta.get("chartPreviousClose") if period == "1d" else None))
    return {"symbol": symbol, "price": price, "changePercent": (price / previous - 1) * 100 if price and previous else None,
            "asOf": meta.get("regularMarketTime"), "currency": meta.get("currency"), "points": points,
            "interval": interval, "source": "Yahoo Finance", "sourceUrl": "https://finance.yahoo.com/quote/" + symbol + "/history/"}


def market_snapshot(symbol, period="1mo", quote_only=False):
    symbol = symbol.strip().upper()
    if period not in RANGES or not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,14}", symbol):
        raise ValueError("Invalid symbol or range")
    # The sidebar and result can request the same issuer at the same time.
    with _market_lock(symbol):
        return _market_snapshot(symbol, period, quote_only)


def _market_snapshot(symbol, period, quote_only=False):
    key = (symbol, "quote" if quote_only else period)
    if key in _cache and _cache[key][0] > time.monotonic():
        return _cache[key][1]
    b3 = bool(re.fullmatch(r"(?:[A-Z]{4}|B3SA)\d{1,2}", symbol))
    token = os.getenv("BRAPI_API_KEY" if b3 else "TWELVE_DATA_API_KEY", "").strip()
    try:
        if b3:
            headers = {"Authorization": f"Bearer {token}"}
            def get(path, params):
                if not token: return None
                body = _json("https://brapi.dev/api/v2/stocks/" + path, params, headers, preserve_plan_error=True)
                if body.get('code'): return body
                return next((row.get("data", row) for row in body.get("results", []) if row.get("symbol") == symbol), None)
            quote = _cached_quote("brapi", symbol, lambda: get("quote", {"symbols": symbol}))
            interval = "5m" if period == "1d" else "30m" if period == "5d" else "1d" if period != "max" else "1mo"
            history = [] if quote_only else get("historical", {"symbols": symbol, "range": period, "interval": interval}) or []
            if isinstance(history, dict) and history.get('code') == 'INVALID_INTERVAL' and '1d' in history.get('allowed', []):
                interval = '1d'
                history = [] if quote_only else get("historical", {"symbols": symbol, "range": period, "interval": interval}) or []
            unavailable_reason = 'plan_range' if isinstance(history, dict) and history.get('code') == 'INVALID_RANGE' else None
            if isinstance(history, dict) and history.get('code') == 'INVALID_INTERVAL': unavailable_reason = 'plan_interval'
            used_interval = history.get('usedInterval', interval) if isinstance(history, dict) else interval
            if isinstance(history, dict):
                history = history.get("historicalDataPrice", history.get("prices", []))
            points = []
            for row in history if isinstance(history, list) else []:
                value, raw = number(row.get("adjustedClose") or row.get("close")), number(row.get("close"))
                stamp = row.get("date") or row.get("datetime")
                if isinstance(stamp, (int, float)):
                    stamp = datetime.fromtimestamp(stamp, timezone.utc).isoformat()
                if value is not None and value > 0 and isinstance(stamp, str):
                    # Keep the traded price too: the portfolio values past holdings at it, not at the dividend-adjusted one.
                    points.append({"time": stamp, "close": value, **({"nominal": raw} if raw and raw > 0 and raw != value else {})})
            result = {"symbol": symbol, "price": number(quote.get("regularMarketPrice")), "changePercent": number(quote.get("regularMarketChangePercent")), "asOf": quote.get("regularMarketTime"), "currency": quote.get("currency"), "points": points, "source": "brapi", "sourceUrl": "https://brapi.dev/docs/acoes/historico"}
            result['interval'] = used_interval
            result['unavailableReason'] = unavailable_reason or ('plan_interval' if period == '1d' and used_interval == '1d' else None)
        else:
            headers = {"Authorization": f"apikey {token}"}
            def get(path, params):
                if not token: return {}
                return _json("https://api.twelvedata.com/" + path, params, headers)
            quote = _cached_quote("twelve", symbol, lambda: get("quote", {"symbol": symbol}))
            if quote.get('symbol') and quote['symbol'].upper() != symbol:
                quote = {}
            days, interval = RANGES[period]
            params = {"symbol": symbol, "interval": interval, "outputsize": 5000, "timezone": "UTC"}
            if days:
                params["start_date"] = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
            if period == "5y":
                today = datetime.now(timezone.utc)
                params["start_date"] = today.replace(year=today.year - 5, day=min(today.day, 28) if today.month == 2 else today.day).strftime("%Y-%m-%d")
            history = {} if quote_only else get("time_series", params)
            meta = history.get("meta", {})
            if meta.get("symbol") and meta["symbol"].upper() != symbol:
                return {"symbol": symbol, "available": False}
            points = [{"time": row["datetime"], "close": number(row.get("close"))} for row in history.get("values", []) if isinstance(row, dict) and row.get("datetime") and number(row.get("close")) is not None and number(row.get("close")) > 0]
            result = {"symbol": symbol, "price": number(quote.get("close")), "changePercent": number(quote.get("percent_change")), "asOf": quote.get("datetime"), "currency": quote.get("currency") or meta.get("currency"), "points": points, "source": "Twelve Data", "sourceUrl": "https://twelvedata.com/docs#time-series"}
        needs_intraday = b3 and period in ("1d", "5d") and result.get("interval") == "1d"
        if result["price"] is None or (not quote_only and (len(result["points"]) < 2 or needs_intraday)):
            fallback = yahoo_market_snapshot(symbol + ".SA" if b3 else symbol, "1d" if quote_only else period)
            if fallback and (fallback.get("price") is not None or fallback.get("points")):
                # Keep each snapshot's quote, history and attribution from one source.
                if (number(fallback.get("price")) is not None and fallback["price"] > 0
                        and (quote_only or len(fallback.get("points", [])) > 1)):
                    result = fallback
                    result["symbol"] = symbol
        result["points"].sort(key=lambda row: row["time"])
        if result["price"] is None and result["points"]:
            result["price"] = result["points"][-1]["close"]
            result["asOf"] = result["points"][-1]["time"]
        if quote_only:
            result["points"] = []
        result["available"] = bool(result["points"] or result["price"] is not None)
        result["range"] = period
        if len(_cache) > 1000:
            _cache.clear()
        _cache[key] = (time.monotonic() + ((60 if quote_only else 300) if result["available"] else 15), result)
        return result
    except (requests.RequestException, ValueError, TypeError, AttributeError, KeyError):
        return {"symbol": symbol, "available": False}
