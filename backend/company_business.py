"""A fuller description of what a company does, its business segments and their main products, for the About card.

US companies: the AI summarizes the Business section (Item 1) of the latest 10-K or 20-F filed with the SEC.
Brazilian ones: the AI writes it from a web search of public sources such as the company's investor relations site
and its reference form filed with CVM. The text is generated once per company and language and kept 90 days; the
page shows the Wikipedia summary until it is ready."""
import html
import logging
import re
import threading
import time

import requests

logger = logging.getLogger('uvicorn.error')
B3 = re.compile(r'(?:[A-Z]{4}|B3SA)\d{1,2}')
KEEP_DAYS = 90
# Writing a summary calls the AI (with a web search for B3 companies), so it is bounded for the whole server:
# a few at a time and a daily total, and only for companies a registry has identified.
MAX_RUNNING, DAILY_LIMIT = 2, 200
_lock = threading.Lock()
_memory, _running = {}, set()
_today = {'day': None, 'count': 0}
LIMIT = 1400


def _text_of(page):
    """Plain text of a filing's HTML, keeping paragraph breaks."""
    page = re.sub(r'(?is)<(script|style|ix:header)[^>]*>.*?</\1>', ' ', page)
    page = re.sub(r'(?i)<\s*(br|/p|/div|/tr|/li|/h\d)\s*/?>', '\n', page)
    page = html.unescape(re.sub(r'<[^>]+>', ' ', page))
    page = re.sub(r'[ \t\xa0]+', ' ', page)
    return re.sub(r'\n\s*\n+', '\n\n', page).strip()


def business_section(text, limit=20000):
    """Item 1 (Business) of a 10-K: the stretch from an 'Item 1. Business' heading to 'Item 1A', the longest one,
    since the table of contents lists the same headings a few lines apart."""
    starts = [m.end() for m in re.finditer(r'(?i)item\s*1\s*[.:\-–—]?\s*business\b', text)]
    best = ''
    for start in starts:
        end = re.search(r'(?i)item\s*1a\s*[.:\-–—]?\s*risk\s*factors', text[start:])
        chunk = text[start:start + end.start()] if end else text[start:start + limit]
        if len(chunk) > len(best):
            best = chunk
    if len(best) < 800:  # a 20-F has no Item 1 Business: its Item 4 holds the company's information
        m = re.search(r'(?i)item\s*4\s*[.:\-–—]?\s*information\s+on\s+the\s+company', text)
        if m:
            best = text[m.end():m.end() + limit]
    return best.strip()[:limit]


def _sec_source(symbol):
    """(Business section text, the filing's address) from the latest annual report, or (None, None)."""
    from agents.sec_fetcher import SECFetcher
    fetcher = SECFetcher()
    rows = [r for r in fetcher._catalog() if isinstance(r, dict) and r.get('ticker') == symbol.replace('.', '-')]
    if len(rows) != 1:
        return None, None
    cik = int(rows[0]['cik_str'])
    recent = (fetcher._get(f'https://data.sec.gov/submissions/CIK{cik:010d}.json').json().get('filings') or {}).get('recent') or {}
    for form, accession, document in zip(recent.get('form', []), recent.get('accessionNumber', []), recent.get('primaryDocument', [])):
        if form in ('10-K', '20-F') and re.fullmatch(r'[\w.-]+\.html?', document or ''):
            url = f'https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace("-", "")}/{document}'
            return business_section(_text_of(fetcher._get(url).text)), url
    return None, None


def _prompt(name, lang, source):
    if lang == 'pt':
        return (f'Escreva um parágrafo de 70 a 130 palavras, em português do Brasil, que descreva o que a empresa {name} faz: '
                'o negócio principal, pelo que ela é conhecida e como se organiza em segmentos de negócio, citando entre '
                'parênteses os principais produtos, marcas ou serviços de cada segmento. Não cite números, datas, resultados '
                'financeiros, metas nem opiniões. Sem título, sem listas e sem markdown.' + source)
    return (f'Write one paragraph of 70 to 130 words, in English, describing what {name} does: its main business, what it is '
            'known for and how it is organized into business segments, naming in parentheses the main products, brands or '
            'services of each segment. Leave out figures, dates, financial results, targets and opinions. No title, no lists '
            'and no markdown.' + source)


def _clean(text):
    text = re.sub(r'[*_#`]+', '', text or '').strip()
    text = re.sub(r'\s*\[[^\]]*\]\([^)]*\)', '', text)  # inline citation links from a web search
    text = re.sub(r'\s+', ' ', text)
    if len(text) > LIMIT:
        cut = text[:LIMIT]
        text = cut[:cut.rfind('. ') + 1] or cut
    return text if len(text) >= 120 else None


def generate(symbol, lang, name):
    """{'text', 'source': {'name', 'url'}} or None."""
    from openai_client import OpenAIClient
    client = OpenAIClient()
    if not client.api_key:
        return None
    if not B3.fullmatch(symbol):
        section, url = _sec_source(symbol)
        if not section or len(section) < 800:
            return None
        intro = '\n\nUse somente o texto abaixo, da seção Business do relatório anual entregue à SEC.\n\n' if lang == 'pt' \
            else '\n\nUse only the text below, from the Business section of the annual report filed with the SEC.\n\n'
        text = _clean(client.chat_text(_prompt(name, lang, intro + section), max_tokens=600, timeout=60))
        label = 'SEC, relatório anual (resumo por IA)' if lang == 'pt' else 'SEC annual report (AI summary)'
        return {'text': text, 'source': {'name': label, 'url': url}} if text else None
    intro = ('\n\nPesquise o site de relações com investidores da empresa e o formulário de referência entregue à CVM, '
             'e use somente o que essas fontes dizem.') if lang == 'pt' else \
            ("\n\nSearch the company's investor relations site and the reference form it files with Brazil's CVM, and use "
             'only what those sources say.')
    response = client.research_company(_prompt(f'{name} ({symbol}, listada na B3)' if lang == 'pt' else f'{name} ({symbol}, listed on B3)', lang, intro),
                                       max_tool_calls=3, max_output_tokens=1200, timeout=90)
    if response.get('status') != 'completed':
        return None
    parts = [part for item in response.get('output', []) if item.get('type') == 'message'
             for part in item.get('content', []) if part.get('type') == 'output_text']
    text = _clean(''.join(p.get('text', '') for p in parts))
    cited = [c.get('url', '') for p in parts for c in p.get('annotations', []) if c.get('type') == 'url_citation']
    url = next((u for u in cited if re.match(r'https://[A-Za-z0-9.-]+(/[^\s]*)?$', u)), None)
    label = 'Fontes públicas (resumo por IA)' if lang == 'pt' else 'Public sources (AI summary)'
    return {'text': text, 'source': {'name': label, 'url': url.split('?')[0] if url else None}} if text else None


def _stored(symbol, lang):
    from asset_page import connection
    conn = None
    try:
        conn = connection()
        with conn.cursor() as cur:
            cur.execute('''SELECT text,source_name,source_url FROM company_descriptions
                WHERE symbol=%s AND lang=%s AND created_at > NOW() - make_interval(days => %s)''', (symbol, lang, KEEP_DAYS))
            row = cur.fetchone()
        return {'text': row[0], 'source': {'name': row[1], 'url': row[2]}} if row else None
    except Exception:  # noqa: BLE001 - the page falls back to Wikipedia when the database can't answer
        logger.info('company_business issuer=%s outcome=store_unavailable', symbol)
        return None
    finally:
        if conn:
            conn.close()


def _save(symbol, lang, found):
    from asset_page import connection
    conn = None
    try:
        conn = connection()
        with conn.cursor() as cur:
            cur.execute('''INSERT INTO company_descriptions(symbol,lang,text,source_name,source_url) VALUES(%s,%s,%s,%s,%s)
                ON CONFLICT(symbol,lang) DO UPDATE SET text=EXCLUDED.text, source_name=EXCLUDED.source_name,
                source_url=EXCLUDED.source_url, created_at=NOW()''',
                        (symbol, lang, found['text'], found['source']['name'], found['source'].get('url')))
        conn.commit()
    except Exception:  # noqa: BLE001
        logger.info('company_business issuer=%s outcome=save_failed', symbol)
    finally:
        if conn:
            conn.close()


def _work(symbol, lang, name, on_ready):
    found = None
    try:
        found = generate(symbol, lang, name)
        logger.info('company_business issuer=%s lang=%s outcome=%s', symbol, lang, 'found' if found else 'not_found')
        if found:
            _save(symbol, lang, found)
    except Exception:  # noqa: BLE001 - a background summary must never take the page down
        logger.exception('company_business issuer=%s outcome=error', symbol)
    finally:
        with _lock:
            # Without a summary the next try waits a day, so a company with no usable source isn't asked every visit.
            _memory[(symbol, lang)] = (time.monotonic() + (86400 * 7 if found else 86400), found)
            _running.discard((symbol, lang))
        if found and on_ready:
            on_ready(symbol)


def _claim():
    """True when another summary may start now: under the concurrency and the daily limits. Call with _lock held."""
    day = time.strftime('%Y-%m-%d', time.gmtime())
    if _today['day'] != day:
        _today.update(day=day, count=0)
    if len(_running) >= MAX_RUNNING or _today['count'] >= DAILY_LIMIT:
        return False
    _today['count'] += 1
    return True


def description(symbol, lang, name, on_ready=None, known=True):
    """(summary or None, state): state True while it is being written, False when there is nothing to write, and None
    when the server's limits held it back, so a later visit tries again. The first call for a company that was
    identified (known) starts writing it in the background."""
    key = (symbol, lang)
    with _lock:
        hit = _memory.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1], False
        if key in _running:
            return None, True
    found = _stored(symbol, lang)
    if found:
        with _lock:
            _memory[key] = (time.monotonic() + 86400 * 7, found)
        return found, False
    if not known:
        return None, False
    with _lock:
        if key in _running:
            return None, True
        if not _claim():
            return None, None
        _running.add(key)
    threading.Thread(target=_work, args=(symbol, lang, name or symbol, on_ready), daemon=True, name=f'about-{symbol}-{lang}').start()
    return None, True
