"""Home cards of the user's favorite companies: the score of their newest results analysis, and when results came out
and come out next."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
import os
import time

from fastapi import APIRouter, Depends, HTTPException
from psycopg2 import Error as DatabaseError

from account_limits import require_active_user
import asset_page
from asset_page import CALL_MARK, period_of
from company_match import same_company
import market_data
import portfolio
from portfolio import B3, logger, private_response

router = APIRouter(prefix='/api/favorites', tags=['Favorites'], dependencies=[Depends(private_response)])
# Dates per symbol, shared by all users: (expires, {'last': ..., 'next': ...}). A miss is kept shorter so it's retried soon.
_dates = {}
FOUND_SECONDS, MISS_SECONDS = 6 * 3600, 1800
BRAPI_CALENDAR = 'https://brapi.dev/api/v2/stocks/earnings-calendar'


def _day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def newest_analyses(rows, symbols):
    """Newest results analysis of each company among (id, company as typed, year, quarter): latest quarter, then latest saved."""
    newest = {}
    for analysis_id, company, year, quarter in rows:
        period = period_of(year, quarter)
        for symbol in symbols if period else ():
            if same_company(company, symbol) and (*period, analysis_id) > newest.get(symbol, (0, 0, 0)):
                newest[symbol] = (*period, analysis_id)
    return newest


def score_of(raw):
    """Overall score (1 to 5) saved with a results analysis, or None."""
    try:
        data = (json.loads(raw) if isinstance(raw, str) else raw or {}).get('data') or {}
    except (ValueError, AttributeError):
        return None
    score = data.get('nota_geral') if isinstance(data, dict) else None
    return score if isinstance(score, (int, float)) and not isinstance(score, bool) and 1 <= score <= 5 else None


def analyses(user, symbols):
    conn = asset_page.connection()
    try:
        with conn.cursor() as cur:
            # The company is saved as typed ("WEG", "wege3"), so the match is made here, as the asset page does.
            cur.execute(f'''SELECT id,empresa,ano,trimestre FROM historico
                WHERE CAST(user_id AS TEXT)=%s AND COALESCE(resultado_json,'') NOT LIKE '{CALL_MARK}' ''', (user,))
            newest = newest_analyses(cur.fetchall(), symbols)
            if not newest:
                return {}
            cur.execute('SELECT id,resultado_json FROM historico WHERE id = ANY(%s)', ([n[2] for n in newest.values()],))
            raw = dict(cur.fetchall())
    finally:
        conn.close()
    return {s: {'year': y, 'quarter': q, 'analysisId': i, 'score': score_of(raw.get(i))} for s, (y, q, i) in newest.items()}


def brapi_dates(items, symbols):
    """Last published and next expected results per ticker, from brapi's earnings calendar rows."""
    found = {}
    for item in items:
        period = period_of(item.get('fiscalYear'), 4 if str(item.get('fiscalPeriod')).upper() in ('FY', 'ANNUAL') else item.get('fiscalPeriod'))
        published = item.get('status') == 'published'
        day = _day(item.get('reportedDate') or item.get('filingDate') or item.get('date')) if published else _day(item.get('date'))
        if not period or not day:
            continue
        event = {'year': period[0], 'quarter': period[1], 'date': day.isoformat(),
                 **({} if published else {'estimated': item.get('dateStatus') != 'confirmed'})}
        for symbol in set(item.get('tickers') or []) & set(symbols):
            dates, old = found.setdefault(symbol, {}), found.get(symbol, {}).get('last')
            if published:
                if not old or (period, event['date']) > ((old['year'], old['quarter']), old['date']):
                    dates['last'] = event
            elif 'next' not in dates or event['date'] < dates['next']['date']:
                dates['next'] = event
    return found


def b3_dates(symbols, today):
    token = os.getenv('BRAPI_API_KEY', '').strip()
    if not token:
        return {}
    items = []
    for start in range(0, len(symbols), 20):  # brapi takes up to 20 tickers a request
        params = {'symbols': ','.join(symbols[start:start + 20]), 'from': (today - timedelta(days=200)).isoformat(),
                  'to': (today + timedelta(days=200)).isoformat(), 'limit': 100}
        for page in range(1, 4):
            body = market_data._json(BRAPI_CALENDAR, {**params, 'page': page}, {'Authorization': f'Bearer {token}'})
            items += body.get('results') or []
            if not (body.get('pagination') or {}).get('hasMore'):
                break
    return brapi_dates(items, symbols)


def sec_dates(days, reported, today):
    """Last results from the SEC's earnings 8-Ks (item 2.02) and the next one estimated a year after the same release of
    last year: the release that followed the one about a year before the latest, moved 52 weeks on to keep its weekday."""
    days = sorted(set(days))
    if not days:
        return {}
    latest = days[-1]
    dates = {'last': {'date': latest.isoformat(), **({'year': reported[0], 'quarter': reported[1]} if reported else {})}}
    year_before = [d for d in days if abs((latest - d).days - 364) <= 45]
    if year_before:
        before = min(year_before, key=lambda d: abs((latest - d).days - 364))
        following = next((d for d in days if d > before), None)
        guess = following and following + timedelta(weeks=52)
        if guess and guess > max(today, latest):
            following_period = reported and ((reported[0] + 1, 1) if reported[1] == 4 else (reported[0], reported[1] + 1))
            dates['next'] = {'date': guess.isoformat(), 'estimated': True,
                             **({'year': following_period[0], 'quarter': following_period[1]} if following_period else {})}
    return dates


def us_dates(symbol, today):
    import company_financials
    import sec_statements
    try:
        cik = company_financials._KNOWN_CIKS.get(symbol) or company_financials._ticker_index().get(symbol.replace('.', '-'))
        if not cik:
            return {}
        days = [_day(filed) for form, items, filed in sec_statements._recent_filings(cik) if form == '8-K' and '2.02' in (items or '')]
        return sec_dates([d for d in days if d], sec_statements.latest_reported(symbol), today)
    except Exception:  # noqa: BLE001 - the card then shows what the release cache knows
        logger.info('favorite_cards symbol=%s outcome=sec_dates_unavailable', symbol)
        return {}


def result_dates(symbols, today):
    now = time.monotonic()
    found = {s: _dates[s][1] for s in symbols if s in _dates and _dates[s][0] > now}
    missing = [s for s in symbols if s not in found]
    if missing:
        fresh = b3_dates([s for s in missing if B3.fullmatch(s)], today)
        others = [s for s in missing if not B3.fullmatch(s)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            fresh.update(zip(others, pool.map(lambda s: us_dates(s, today), others)))
        # Releases the app already found and dated stand in for the last results a provider couldn't give.
        for event in portfolio.released_results([s for s in missing if 'last' not in fresh.get(s, {})]):
            if event['date']:
                fresh.setdefault(event['symbol'], {})['last'] = {'year': event['year'], 'quarter': event['quarter'], 'date': event['date']}
        if len(_dates) > 2048:
            _dates.clear()
        for symbol in missing:
            found[symbol] = fresh.get(symbol, {})
            _dates[symbol] = (now + (FOUND_SECONDS if found[symbol] else MISS_SECONDS), found[symbol])
    return found


def overview(user, today=None):
    today = today or date.today()
    listed = asset_page.favorites(user)['favorites']
    symbols = [f['symbol'] for f in listed]
    if not symbols:
        return {'favorites': []}
    scored, dates = analyses(user, symbols), result_dates(symbols, today)
    return {'favorites': [{**f, 'analysis': scored.get(f['symbol']), 'last': dates[f['symbol']].get('last'),
                           'next': dates[f['symbol']].get('next')} for f in listed]}


@router.get('/overview')
async def favorites_overview(user: str = Depends(require_active_user)):
    try:
        return await asyncio.to_thread(overview, user)
    except DatabaseError:
        logger.exception('favorite_cards outcome=database_error')
        raise HTTPException(503, 'Não foi possível carregar as favoritas agora. / Could not load your favorites right now.') from None
