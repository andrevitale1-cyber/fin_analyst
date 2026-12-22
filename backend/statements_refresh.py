"""Every night, read CVM's archives once and keep the statements of every listed B3 company in the database, so a
company's page opens with its numbers instead of waiting for CVM on the first visit."""
from datetime import datetime, timedelta, timezone
import logging
import os
import re
from threading import Event, Thread

stop = Event()
logger = logging.getLogger('uvicorn.error')
BRASILIA = timezone(timedelta(hours=-3))
NIGHT = range(2, 6)  # 2 to 6 AM in Brasília, when few people use the site
STALE = timedelta(hours=30)  # older than this, the refresh runs at once instead of waiting for the night
EQUITY = re.compile(r'(?:[A-Z]{4}|B3SA)(3|4|5|6|7|8|11)')  # B3's own code is the only one with a digit in its root
# Trading codes missing or wrong in the company's own reference form, by CNPJ: a CVM code or "ADR" where the ticker
# should be (BTG, CSN, CSN Mineração, MBRF), an end of trading that never was (Raízen), a class left out (Axia).
CODES = {'30306294000145': ['BPAC11', 'BPAC3', 'BPAC5'], '33042730000104': ['CSNA3'], '08902291000115': ['CMIN3'],
         '03853896000140': ['MBRF3'], '33453598000123': ['RAIZ4'], '00001180000126': ['AXIA6']}


def listed():
    """{cnpj digits: [tickers]} of the companies CVM's reference forms list as traded on B3."""
    from datetime import date
    import cvm_registry
    year, tickers = date.today().year, {}
    for y in (year - 1, year):  # this year's forms win over last year's
        try:
            tickers.update(cvm_registry._year_index(y))
        except Exception:  # noqa: BLE001 - a year not published yet, or CVM down
            logger.info('statements_refresh registry year=%s outcome=unavailable', y)
    out = {}
    for ticker, company in tickers.items():
        digits = re.sub(r'\D', '', company.get('cnpj') or '')
        if EQUITY.fullmatch(ticker) and len(digits) == 14:
            out.setdefault(digits, []).append(ticker)
    for digits, codes in CODES.items() if out else ():
        out[digits] = [*out.get(digits, []), *(t for t in codes if t not in out.get(digits, []))]
    return out


def last_refresh(cur):
    """When the all-company read last ran; a visit that saves one ticker doesn't count."""
    cur.execute("SELECT ran_at FROM b3_statements_runs WHERE id=1")
    found = cur.fetchone()
    return found[0] if found else None


def mark_run(conn, complete):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO b3_statements_runs(id,ran_at,complete) VALUES(1,NOW(),%s)
            ON CONFLICT(id) DO UPDATE SET ran_at=NOW(), complete=EXCLUDED.complete''', (complete,))
    conn.commit()


def due(last, now, outdated=False):
    import cvm_fundamentals
    if last is None or now - last > STALE or outdated or last < datetime.fromisoformat(cvm_fundamentals.RULES_CHANGED_AT):
        return True  # never ran, too old, or some rows were read under rules that have changed since
    local = now.astimezone(BRASILIA)
    return local.hour in NIGHT and last.astimezone(BRASILIA).date() < local.date()


def refresh_once(connection=None, now=None):
    """Run the refresh if it is due and no other server is running it. Returns how many tickers were kept."""
    import cvm_fundamentals
    from database import get_db_connection
    conn = (connection or get_db_connection)()
    try:
        with conn.cursor() as cur:
            # A session lock keeps the two servers of a deploy from both reading CVM.
            cur.execute('SELECT pg_try_advisory_lock(20261217, 3301)')
            if not cur.fetchone()[0]:
                return 0
            last = last_refresh(cur)
            if not due(last, now or datetime.now(timezone.utc), last is not None and cvm_fundamentals.outdated(cur, last)):
                return 0
        conn.commit()
        companies = listed()
        if not companies:
            return 0
        started, complete, saved = datetime.now(timezone.utc), {}, 0
        try:
            with cvm_fundamentals._work:  # one read of CVM's large files at a time on this server
                found, complete = cvm_fundamentals.read_all(companies)
            entries = [(ticker, kind, rows, complete[kind])
                       for kind, by_company in found.items() for cnpj, rows in by_company.items() for ticker in companies[cnpj]]
            saved = cvm_fundamentals.save(entries, conn) and len(entries)
            cvm_fundamentals.forget()
            logger.info('statements_refresh outcome=%s companies=%s annual=%s quarterly=%s tickers=%s complete=%s seconds=%d',
                        'saved' if saved else 'save_failed', len(companies), len(found.get('annual', {})),
                        len(found.get('quarterly', {})), len(entries), complete, (datetime.now(timezone.utc) - started).total_seconds())
        finally:
            # Once a night, whatever came of it: a read that missed an archive or failed tries again the next night,
            # instead of reading CVM's large files every half hour.
            mark_run(conn, bool(saved) and all(complete.values()))
        return saved or 0
    finally:
        conn.close()  # also releases the advisory lock


def _run():
    if stop.wait(120):  # let the server finish starting first
        return
    while not stop.is_set():
        try:
            refresh_once()
        except Exception:  # noqa: BLE001 - a failed night is tried again within the hour
            logger.exception('statements_refresh outcome=error')
        if stop.wait(1800):
            break


def start():
    if os.getenv('STATEMENTS_REFRESH_ENABLED', os.getenv('RENDER', '')).lower() not in ('1', 'true'):
        return
    stop.clear()
    Thread(target=_run, name='b3-statements-refresh', daemon=True).start()
