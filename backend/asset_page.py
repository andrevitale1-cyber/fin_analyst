"""Asset page: quote, multiples, the latest quarters and the highlights of the user's saved analyses of them."""
import asyncio
from datetime import date, timedelta
import json
import os
import re
import time

from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg2 import Error as DatabaseError

from account_limits import require_active_user
import market_data
import portfolio
from portfolio import B3, SYMBOL, logger, private_response

router = APIRouter(prefix='/api/assets', tags=['Assets'], dependencies=[Depends(private_response)])
QUARTERS = 4
_multiples = {}
# Live transcript searches spend shared search and OpenAI budget without using an analysis, so bound them per account.
# shortcut: counters live in this process and reset on restart; move them to the database if the API runs several instances.
LIVE_SEARCHES_PER_DAY, MISS_SECONDS = 10, 6 * 3600
_live, _busy, _misses = {}, set(), {}


def claim_live_search(user, today):
    """One live search at a time per account and a daily cap; returns False when the account must wait."""
    day, count = _live.get(user, (today, 0))
    count = count if day == today else 0
    if user in _busy or count >= LIVE_SEARCHES_PER_DAY:
        return False
    _busy.add(user)
    _live[user] = (today, count + 1)
    return True


def connection():
    from main import get_db_connection
    return get_db_connection()


def create_tables(cur):
    # One row per user, asset, quarter and kind, from the newest saved analysis of it.
    cur.execute('''CREATE TABLE IF NOT EXISTS asset_highlights (
        user_id TEXT NOT NULL, symbol TEXT NOT NULL, fiscal_year INTEGER NOT NULL,
        fiscal_quarter INTEGER NOT NULL CHECK(fiscal_quarter BETWEEN 1 AND 4),
        kind TEXT NOT NULL CHECK(kind IN ('results','call')),
        analysis_id INTEGER NOT NULL REFERENCES historico(id) ON DELETE CASCADE,
        highlights JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY(user_id,symbol,fiscal_year,fiscal_quarter,kind))''')


def checked_symbol(symbol):
    symbol = symbol.strip().upper()
    if not SYMBOL.fullmatch(symbol):
        raise HTTPException(422, 'Ticker inválido. / Invalid ticker.')
    return symbol


def period_of(year, quarter):
    match = re.fullmatch(r'(?:([1-4])[TQ]?|[TQ]([1-4]))', str(quarter).strip().upper())
    return (int(year), int(match.group(1) or match.group(2))) if match and re.fullmatch(r'\d{4}', str(year).strip()) else None


def previous(period, steps=1):
    index = period[0] * 4 + period[1] - 1 - steps
    return index // 4, index % 4 + 1


def latest_calendar_quarter(today):
    """Newest calendar quarter that ended at least 45 days ago, roughly when most companies have reported it."""
    day = today - timedelta(days=44)
    return previous((day.year, (day.month - 1) // 3 + 1))


def recent_quarters(symbol, known, today):
    # shortcut: fiscal quarters of non-B3 issuers with offset years (e.g. NVDA) only show once the app has seen one; add a fiscal calendar to fix.
    latest = max([*known, latest_calendar_quarter(today)] if B3.fullmatch(symbol) or not known else known)
    return [previous(latest, i) for i in range(QUARTERS)]


def _plain(text):
    text = re.sub(r'\[\d{1,2}:\d{2}(?::\d{2})?\]', '', text)
    return re.sub(r'\s+', ' ', re.sub(r'\*\*|__|`', '', text)).strip(' -*•\t')


def _sentence(text, limit=240):
    text = _plain(text)
    cut = re.search(r'(?<=[.!?])\s', text)
    text = text[:cut.start()] if cut else text
    return text if len(text) <= limit else text[:limit - 1].rsplit(' ', 1)[0] + '…'


def results_highlights(result):
    """Bold lead of each highlight paragraph of a quarterly analysis, its score and the conclusion's verdict."""
    text = result.get('analise_completa') or ''
    data = result.get('data') or {}
    body, *conclusion = re.split(r'(?im)^\W*(?:Conclus[ãa]o IA|AI Conclusion)\b\W*', text, maxsplit=1)
    conclusion = conclusion[0] if conclusion else ''
    body = re.split(r'(?im)^\W*(?:Rea[çc][ãa]o do mercado|Market reaction)', body, maxsplit=1)[0]
    points = [_sentence(m.group(1)) for m in re.finditer(r'(?m)^[ \t]*\*\*(.+?)\*\*', body)
              if not re.match(r'(?i)(?:Se[cç][aã]o|Section|Nota|Overall|Classifica)', m.group(1))]
    if not points:  # analyses written before the compact format have no bold leads; fall back to the thesis
        points = [_sentence(s) for s in re.split(r'(?<=[.!?])\s+', _plain(data.get('tese_investimento') or ''))[:3] if s.strip()]
    score = data.get('nota_geral')
    return {'score': score if isinstance(score, (int, float)) and 1 <= score <= 5 else None,
            'points': [p for p in points if p][:5], 'verdict': _sentence(conclusion) if conclusion.strip() else None}


def call_highlights(result):
    """First sentence of each driver in section 1 of a call analysis, and the predominant tone."""
    text = result.get('analise_completa') or ''
    section = re.search(r'(?ims)^\W*1\.\s*(?:O que explica|What explains)[^\n]*\n(.*?)(?=^\W*2\.\s)', text)
    points = [_sentence(line) for line in re.findall(r'(?m)^[ \t]*[-*•][ \t]+(.+)$', section.group(1) if section else '')]
    tone = re.search(r'(?i)(?:Tom predominante|Predominant tone)\W*:?\W*([^\W\d_]+)', text)
    return {'tone': tone.group(1).lower() if tone else None, 'points': [p for p in points if p][:5]}


def kind_of(result):
    return 'call' if (result.get('metadata') or {}).get('tipo') == 'Earnings Call' else 'results'


def save_new_highlights(cur, user, symbol):
    """Turn the user's analyses of this asset that are newer than the stored highlights into highlight rows."""
    cur.execute('SELECT COALESCE(MAX(analysis_id),0) FROM asset_highlights WHERE user_id=%s AND symbol=%s', (user, symbol))
    newest = cur.fetchone()[0]
    cur.execute('''SELECT id,ano,trimestre,resultado_json FROM historico
        WHERE CAST(user_id AS TEXT)=%s AND UPPER(TRIM(empresa))=%s AND id>%s ORDER BY id LIMIT 50''', (user, symbol, newest))
    for analysis_id, year, quarter, raw in cur.fetchall():
        period = period_of(year, quarter)
        try:
            result = json.loads(raw) if isinstance(raw, str) else raw or {}
        except ValueError:
            continue
        if not period or not isinstance(result, dict):
            continue
        kind = kind_of(result)
        highlights = call_highlights(result) if kind == 'call' else results_highlights(result)
        cur.execute('''INSERT INTO asset_highlights(user_id,symbol,fiscal_year,fiscal_quarter,kind,analysis_id,highlights)
            VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb)
            ON CONFLICT (user_id,symbol,fiscal_year,fiscal_quarter,kind) DO UPDATE SET analysis_id=EXCLUDED.analysis_id,
                highlights=EXCLUDED.highlights,created_at=NOW() WHERE EXCLUDED.analysis_id>asset_highlights.analysis_id''',
                    (user, symbol, *period, kind, analysis_id, json.dumps(highlights, ensure_ascii=False)))


def saved_highlights(user, symbol):
    conn = connection()
    try:
        with conn.cursor() as cur:
            save_new_highlights(cur, user, symbol)
            cur.execute('''SELECT fiscal_year,fiscal_quarter,kind,analysis_id,highlights,created_at FROM asset_highlights
                WHERE user_id=%s AND symbol=%s''', (user, symbol))
            rows = cur.fetchall()
        conn.commit()
    finally:
        conn.close()
    return {(y, q, kind): {'analysisId': aid, 'highlights': h if isinstance(h, dict) else json.loads(h),
                           'createdAt': c.isoformat() if hasattr(c, 'isoformat') else c} for y, q, kind, aid, h, c in rows}


def released(symbol):
    conn = None
    try:
        conn = connection()
        with conn.cursor() as cur:
            cur.execute('''SELECT fiscal_year,fiscal_quarter,document FROM official_release_cache
                WHERE status='found' AND symbol=%s''', (symbol,))
            return {(y, q): (doc if isinstance(doc, dict) else {}).get('url') for y, q, doc in cur.fetchall()}
    except (DatabaseError, ValueError):
        logger.warning('asset_page outcome=release_cache_unavailable')
        return {}
    finally:
        if conn:
            conn.close()


def multiples(symbol, price):
    """P/L, P/VP, EV/EBITDA and market value from the provider the quote already uses; missing ones stay None."""
    cached = _multiples.get(symbol)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    n = market_data.number
    if B3.fullmatch(symbol):
        token = os.getenv('BRAPI_API_KEY', '').strip()
        body = market_data._json('https://brapi.dev/api/v2/stocks/statistics', {'symbols': symbol, 'mode': 'current'},
                                 {'Authorization': f'Bearer {token}'}) if token else {}
        row = next((r.get('data') or {} for r in body.get('results', []) if isinstance(r, dict) and r.get('symbol') == symbol), {})
        if isinstance(row, list):
            row = row[0] if row and isinstance(row[0], dict) else {}
        # brapi mirrors Yahoo's key statistics; compute P/L from EPS when the ratio itself is absent.
        eps = n(row.get('trailingEps'))
        found = {'pe': n(row.get('trailingPE') or row.get('priceEarnings')) or (price / eps if price and eps and eps > 0 else None),
                 'pb': n(row.get('priceToBook')), 'evEbitda': n(row.get('enterpriseToEbitda')), 'marketCap': n(row.get('marketCap')),
                 'source': 'brapi'}
    else:
        token = os.getenv('TWELVE_DATA_API_KEY', '').strip()
        body = market_data._json('https://api.twelvedata.com/statistics', {'symbol': symbol},
                                 {'Authorization': f'apikey {token}'}) if token else {}
        if (body.get('meta') or {}).get('symbol', symbol).upper() != symbol:
            body = {}
        row = (body.get('statistics') or {}).get('valuations_metrics') or {}
        found = {'pe': n(row.get('trailing_pe')), 'pb': n(row.get('price_to_book_mrq')), 'evEbitda': n(row.get('enterprise_to_ebitda')),
                 'marketCap': n(row.get('market_capitalization')), 'source': 'Twelve Data'}
    # Dividend yield from the payouts the portfolio already reads, so its unit is never in doubt.
    year_ago = date.today() - timedelta(days=365)
    paid = sum(amount for day, amount in portfolio.dividends(symbol) if day > year_ago)
    found['dividendYield'] = paid / price * 100 if price and paid else None
    if len(_multiples) > 1000:
        _multiples.clear()
    _multiples[symbol] = (time.monotonic() + (6 * 3600 if body else 120), found)
    return found


def build(user, symbol, today=None):
    today = today or date.today()
    snapshot = market_data.market_snapshot(symbol, '1y')
    price = market_data.number(snapshot.get('price'))
    saved, cache = saved_highlights(user, symbol), released(symbol)
    periods = recent_quarters(symbol, {(y, q) for y, q, _ in saved} | set(cache), today)
    return {
        'symbol': symbol, 'assetClass': portfolio.asset_class(symbol),
        'quote': {'price': price, 'changePercent': market_data.number(snapshot.get('changePercent')),
                  'currency': portfolio.currency_of(symbol, snapshot), 'asOf': snapshot.get('asOf'), 'source': snapshot.get('source'),
                  'points': [{'time': p['time'], 'close': p['close']} for p in snapshot.get('points', [])]},
        'multiples': multiples(symbol, price),
        'quarters': [{'year': y, 'quarter': q, 'released': (y, q) in cache or any((y, q, k) in saved for k in ('results', 'call')),
                      'releaseUrl': cache.get((y, q)), 'results': saved.get((y, q, 'results')), 'call': saved.get((y, q, 'call'))}
                     for y, q in periods],
    }


@router.get('/{symbol}')
async def asset(symbol: str, user: str = Depends(require_active_user)):
    symbol = checked_symbol(symbol)
    try:
        return await asyncio.to_thread(build, user, symbol)
    except DatabaseError:
        logger.exception('asset_page outcome=database_error')
        raise HTTPException(503, 'Não foi possível abrir o ativo agora. Tente novamente. / Could not open this asset right now. Please try again.') from None


def stored_transcript(user, symbol, period):
    """A call transcript already saved with an analysis: the user's own first, otherwise a public one."""
    conn = connection()
    try:
        with conn.cursor() as cur:
            cur.execute('''SELECT h.ano,h.trimestre,h.resultado_json,d.source_text,d.source_title FROM historico h
                JOIN analysis_documents d ON d.analysis_id=h.id
                WHERE UPPER(TRIM(h.empresa))=%s AND (CAST(h.user_id AS TEXT)=%s OR d.visibility='public')
                ORDER BY (CAST(h.user_id AS TEXT)=%s) DESC,h.id DESC LIMIT 100''', (symbol, user, user))
            for year, quarter, raw, text, title in cur.fetchall():
                try:
                    is_call = kind_of(json.loads(raw) if isinstance(raw, str) else raw or {}) == 'call'
                except ValueError:
                    continue
                if is_call and period_of(year, quarter) == period and (text or '').strip():
                    return text, title
    finally:
        conn.close()
    return None


@router.get('/{symbol}/transcript')
async def transcript(symbol: str, year: int, quarter: int, user: str = Depends(require_active_user)):
    symbol = checked_symbol(symbol)
    if not (1900 <= year <= 2100 and 1 <= quarter <= 4):
        raise HTTPException(422, 'Período inválido. / Invalid period.')
    found = await asyncio.to_thread(stored_transcript, user, symbol, (year, quarter))
    if not found:
        from agents.auto_fetcher import AutoFetcher
        from agents.search_client import SearchError
        key = (symbol, year, quarter)
        if _misses.get(key, 0) > time.monotonic():
            raise HTTPException(404, 'Não encontramos uma transcrição pública desta call. / No public transcript of this call was found.')
        if not claim_live_search(user, date.today()):
            raise HTTPException(429, f'Você pode buscar até {LIVE_SEARCHES_PER_DAY} transcrições novas por dia, uma de cada vez. Tente mais tarde. / You can search up to {LIVE_SEARCHES_PER_DAY} new transcripts a day, one at a time. Please try later.')
        # The search thread keeps running after a timeout, so the account stays busy until it really ends.
        search = asyncio.ensure_future(asyncio.to_thread(AutoFetcher().fetch_transcript, symbol, str(year), f'{quarter}T'))
        search.add_done_callback(lambda _: _busy.discard(user))
        try:
            document = await asyncio.wait_for(asyncio.shield(search), timeout=90.0)
        except (asyncio.TimeoutError, TimeoutError):
            raise HTTPException(504, 'A busca pela transcrição demorou muito. Tente novamente. / The transcript search took too long. Please try again.') from None
        except (ValueError, SearchError):
            raise HTTPException(502, 'A busca de transcrições está indisponível agora. / Transcript search is unavailable right now.') from None
        if not document or not (document.text or '').strip():
            if len(_misses) > 1000:
                _misses.clear()
            _misses[key] = time.monotonic() + MISS_SECONDS
            raise HTTPException(404, 'Não encontramos uma transcrição pública desta call. / No public transcript of this call was found.')
        found = document.text, document.source
    text, title = found
    name = f'{symbol}-{quarter}T{str(year)[2:]}-transcricao.txt'
    return Response(f'{title}\n\n{text}' if title else text, media_type='text/plain; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{name}"', 'Cache-Control': 'no-store'})
