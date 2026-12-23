from datetime import date

import asset_page


RESULTS = """<!-- compact-quarterly -->
**Receita de R$ 2,4 bilhões (+12% a/a).** A alta veio de volume e preço. Segunda frase.

**Margem EBITDA de 31% (+2 p.p.).** Custos caíram.

Parágrafo sem negrito no começo.

**Nota Seção 1:** 4/5

**Reação do mercado:**
**Ação subiu 3%** depois da divulgação.

**Conclusão IA:** Entregou um bom trimestre. O resto da conclusão.

Nota Geral: 4/5"""

CALL = """**1. O que explica os resultados**
- **Volume** cresceu **8%** [12:30] com novos contratos. Mais detalhe aqui.
* Preço médio caiu **3%** no mercado externo.

**2. Números e indicadores citados na call**
- não é destaque

**8. Conclusão da IA**
Tom predominante: **confiante**. A gestão reforçou o guidance."""


def test_results_highlights_take_bold_leads_score_and_verdict():
    h = asset_page.results_highlights({'analise_completa': RESULTS, 'data': {'nota_geral': 4}})
    assert h['points'] == ['Receita de R$ 2,4 bilhões (+12% a/a).', 'Margem EBITDA de 31% (+2 p.p.).']
    assert h['score'] == 4
    assert h['verdict'] == 'Entregou um bom trimestre.'


def test_results_highlights_fall_back_to_thesis_for_older_analyses():
    h = asset_page.results_highlights({'analise_completa': 'Texto corrido.', 'data': {'tese_investimento': 'Primeira. Segunda. Terceira. Quarta.', 'nota_geral': 0}})
    assert h == {'score': None, 'points': ['Primeira.', 'Segunda.', 'Terceira.'], 'verdict': None}


def test_call_highlights_read_section_one_and_tone():
    h = asset_page.call_highlights({'analise_completa': CALL, 'metadata': {'tipo': 'Earnings Call'}})
    assert h == {'tone': 'confiante', 'points': ['Volume cresceu 8% com novos contratos.', 'Preço médio caiu 3% no mercado externo.']}


def test_recent_quarters_follow_the_calendar_for_b3_and_known_fiscal_periods_abroad():
    today = date(2026, 12, 15)
    assert asset_page.recent_quarters('PETR4', set(), today) == [(2026, 3), (2026, 2), (2026, 1), (2025, 4), (2025, 3)]
    assert asset_page.recent_quarters('PETR4', {(2025, 2)}, today)[0] == (2026, 3)
    assert asset_page.recent_quarters('NVDA', {(2027, 3), (2027, 2)}, today) == [(2027, 3), (2027, 2), (2027, 1), (2026, 4), (2026, 3)]
    # The quarter the filings show counts before anyone here opened it.
    assert asset_page.recent_quarters('MU', {(2026, 4)}, today, (2027, 1))[0] == (2027, 1)
    assert asset_page.recent_quarters('MU', set(), today, (2027, 1))[0] == (2027, 1)
    assert asset_page.recent_quarters('WEGE3', set(), today, (2026, 4))[0] == (2026, 4)
    assert asset_page.latest_calendar_quarter(date(2026, 11, 14)) == (2026, 3) and asset_page.latest_calendar_quarter(date(2026, 11, 13)) == (2026, 2)
    assert asset_page.period_of('2026', '1T') == (2026, 1) and asset_page.period_of('26', '1T') is None


def test_live_transcript_searches_are_one_at_a_time_and_capped_per_day(monkeypatch):
    monkeypatch.setattr(asset_page, '_live', {}); monkeypatch.setattr(asset_page, '_busy', set())
    day = date(2026, 12, 15)
    assert asset_page.claim_live_search('u', day)
    assert not asset_page.claim_live_search('u', day)  # still searching
    for _ in range(asset_page.LIVE_SEARCHES_PER_DAY - 1):
        asset_page._busy.discard('u')
        assert asset_page.claim_live_search('u', day)
    asset_page._busy.discard('u')
    assert not asset_page.claim_live_search('u', day)
    assert asset_page.claim_live_search('u', date(2026, 12, 16))


def test_sentences_keep_abbreviations_together():
    assert asset_page._sentence('Margem subiu 2,1 p.p. Ante o 2T25 caiu. Outra frase.') == 'Margem subiu 2,1 p.p. Ante o 2T25 caiu.'
    assert asset_page._sentence('A Vale S.A. Reportou lucro. Depois.') == 'A Vale S.A. Reportou lucro.'
    assert asset_page._sentence('Receita subiu 12% vs. 2T25. 30% veio de preço.') == 'Receita subiu 12% vs. 2T25.'
    assert asset_page._sentence('Divulgou em nov. 12 de 2026 o guidance. Outra.') == 'Divulgou em nov. 12 de 2026 o guidance.'
    assert asset_page._sentence('O guidance sai em nov. A margem caiu.') == 'O guidance sai em nov.'
    assert asset_page._sentence('Detalhes no item. Depois veio a call.') == 'Detalhes no item.'


def test_text_pick_never_overwrites_an_ai_pick_saved_by_a_visit_alongside(monkeypatch):
    import json
    monkeypatch.setenv('OPENAI_API_KEY', 'test')
    db, Cursor = memory_db()
    db.execute('INSERT INTO historico VALUES (?,?,?,?,?,?)', (1, 'PETR4', '2026', '1T', json.dumps({'metadata': {'tipo': 'Earnings Call'}, 'analise_completa': CALL}), 'u'))
    ai = json.dumps({'points': ['Guidance mantido.'], 'tone': 'confiante', 'source': 'ai'})
    other = Cursor()

    class Client:  # the other visit saves its AI pick while this one waits on the model, which then fails
        def __init__(self, **_): pass
        def chat_text(self, *a, **k):
            other.execute('INSERT INTO asset_highlights VALUES (%s,%s,%s,%s,%s,%s,%s,NOW())', ('u', 'PETR4', 2026, 1, 'call', 1, ai))
            raise asset_page.OpenAIError('down')
    monkeypatch.setattr(asset_page, 'OpenAIClient', Client)
    asset_page.save_new_highlights(Cursor(), 'u', 'PETR4')
    (h,), = db.execute('SELECT highlights FROM asset_highlights')
    assert json.loads(h)['source'] == 'ai'


def test_analysis_without_text_spends_no_ai_pick(monkeypatch):
    import json
    monkeypatch.setenv('OPENAI_API_KEY', 'test')
    calls = []

    class Client:
        def __init__(self, **_): pass
        def chat_text(self, prompt, *a, **k):
            calls.append(prompt)
            return '{"points": ["Ponto."], "verdict": "Bom."}'
    monkeypatch.setattr(asset_page, 'OpenAIClient', Client)
    db, Cursor = memory_db()
    for id, quarter, text in ((1, '3T', ''), (2, '2T', ''), (3, '1T', RESULTS)):
        db.execute('INSERT INTO historico VALUES (?,?,?,?,?,?)', (id, 'PETR4', '2026', quarter, json.dumps({'data': {'tese_investimento': 'Tese boa.'}, 'analise_completa': text}), 'u'))
    asset_page.save_new_highlights(Cursor(), 'u', 'PETR4')
    asset_page.save_new_highlights(Cursor(), 'u', 'PETR4')
    assert len(calls) == 1
    sources = {q: json.loads(h)['source'] for q, h in db.execute('SELECT fiscal_quarter, highlights FROM asset_highlights')}
    assert sources == {3: 'text', 2: 'text', 1: 'ai'}


def memory_db():
    import sqlite3
    db = sqlite3.connect(':memory:')
    db.executescript('''CREATE TABLE historico(id INTEGER PRIMARY KEY,empresa TEXT,ano TEXT,trimestre TEXT,resultado_json TEXT,user_id TEXT);
        CREATE TABLE asset_highlights(user_id TEXT,symbol TEXT,fiscal_year INTEGER,fiscal_quarter INTEGER,kind TEXT,analysis_id INTEGER,
            highlights TEXT,created_at TEXT,PRIMARY KEY(user_id,symbol,fiscal_year,fiscal_quarter,kind));''')
    db.create_function('pg_advisory_xact_lock', 1, lambda key: 1)  # no other visit holds the turn

    class Cursor:
        def execute(self, sql, params=()):
            if sql.startswith('SET LOCAL'):
                return
            self.rows = db.execute(sql.replace('%%', '%').replace('%s', '?').replace('::jsonb', '').replace('NOW()', 'CURRENT_TIMESTAMP'), params)
        def fetchall(self): return self.rows.fetchall()
        def fetchone(self): return self.rows.fetchone()
    return db, Cursor


def test_ai_pick_replaces_the_text_extraction_newest_quarters_first(monkeypatch):
    import json
    monkeypatch.setenv('OPENAI_API_KEY', 'test')
    calls = []

    class Client:
        def __init__(self, **_): pass
        def chat_text(self, prompt, system='', **_):
            calls.append(prompt)
            if 'earnings call' in prompt:
                return '```json\n{"points": ["Guidance de 2027 mantido.", "Capex sobe 10%.", "Dividendo extra.", "Quarta frase."], "tone": "Cauteloso"}\n```'
            return '{"points": ["Receita subiu 12%."], "verdict": "Bom trimestre."}'
    monkeypatch.setattr(asset_page, 'OpenAIClient', Client)
    db, Cursor = memory_db()
    for id, quarter, result in ((1, '1T', {'data': {'nota_geral': 4}, 'analise_completa': RESULTS}),
                                (2, '2T', {'data': {}, 'analise_completa': RESULTS}),
                                (3, '2T', {'metadata': {'tipo': 'Earnings Call'}, 'analise_completa': CALL})):
        db.execute('INSERT INTO historico VALUES (?,?,?,?,?,?)', (id, 'PETR4', '2026', quarter, json.dumps(result), 'u'))

    def rows():
        asset_page.save_new_highlights(Cursor(), 'u', 'PETR4')
        return {(q, k): json.loads(h) for _u, _s, _y, q, k, _a, h, _c in db.execute('SELECT * FROM asset_highlights')}

    first = rows()  # two picks per visit: the 2T call and 2T results; 1T waits with the text extraction
    assert len(calls) == 2
    assert first[(2, 'call')] == {'points': ['Guidance de 2027 mantido.', 'Capex sobe 10%.', 'Dividendo extra.'], 'tone': 'confiante', 'source': 'ai'}
    assert first[(2, 'results')]['points'] == ['Receita subiu 12%.'] and first[(2, 'results')]['verdict'] == 'Bom trimestre.'
    assert first[(1, 'results')]['source'] == 'text' and first[(1, 'results')]['points'][0].startswith('Receita de R$ 2,4')
    second = rows()
    assert len(calls) == 3 and second[(1, 'results')] == {'points': ['Receita subiu 12%.'], 'verdict': 'Bom trimestre.', 'score': 4, 'source': 'ai'}
    rows()
    assert len(calls) == 3  # nothing left to pick


def test_failed_ai_pick_keeps_the_text_extraction_and_stops_after_two_tries(monkeypatch):
    import json
    monkeypatch.setenv('OPENAI_API_KEY', 'test')
    tries = []

    class Client:
        def __init__(self, **_): pass
        def chat_text(self, *a, **k):
            tries.append(1)
            raise asset_page.OpenAIError('down')
    monkeypatch.setattr(asset_page, 'OpenAIClient', Client)
    db, Cursor = memory_db()
    db.execute('INSERT INTO historico VALUES (?,?,?,?,?,?)', (1, 'PETR4', '2026', '1T', json.dumps({'metadata': {'tipo': 'Earnings Call'}, 'analise_completa': CALL}), 'u'))
    for _ in range(4):
        asset_page.save_new_highlights(Cursor(), 'u', 'PETR4')
    (h,), = db.execute('SELECT highlights FROM asset_highlights')
    assert len(tries) == 2 and json.loads(h)['source'] == 'text' and json.loads(h)['points'][0].startswith('Volume cresceu 8%')


def test_highlights_follow_the_newest_analysis_and_fall_back_after_a_deletion(monkeypatch):
    import json
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    db, Cursor = memory_db()

    def add(id, tese, call=False):
        result = {'metadata': {'tipo': 'Earnings Call'}, 'analise_completa': '**1. O que explica**\n- ' + tese + '\n**2. Números**'} if call \
            else {'data': {'tese_investimento': tese}, 'analise_completa': ''}
        db.execute('INSERT INTO historico VALUES (?,?,?,?,?,?)', (id, 'petr4 ', '2026', '1T', json.dumps(result), 'u'))

    def points():
        asset_page.save_new_highlights(Cursor(), 'u', 'PETR4')
        return {k: (aid, json.loads(h)['points']) for *_, k, aid, h, _c in db.execute('SELECT * FROM asset_highlights')}

    add(1, 'Antiga.'); add(2, 'Nova.'); add(3, 'Call boa.', call=True)
    assert points() == {'results': (2, ['Nova.']), 'call': (3, ['Call boa.'])}
    db.execute('DELETE FROM historico WHERE id=2'); db.execute('DELETE FROM asset_highlights WHERE analysis_id=2')  # ON DELETE CASCADE
    assert points()['results'] == (1, ['Antiga.'])


def test_a_visit_whose_wait_runs_out_writes_nothing(monkeypatch):
    import json, sqlite3
    monkeypatch.setenv('OPENAI_API_KEY', 'test')
    calls = []

    class Client:
        def __init__(self, **_): pass
        def chat_text(self, *a, **k):
            calls.append(1)
            return '{"points": ["Receita subiu 12%."], "verdict": "Bom trimestre."}'
    monkeypatch.setattr(asset_page, 'OpenAIClient', Client)
    monkeypatch.setattr(asset_page, 'DatabaseError', sqlite3.Error)
    db, Cursor = memory_db()

    def held(key):
        raise RuntimeError('lock timeout')  # another visit kept the turn past the wait
    db.create_function('pg_advisory_xact_lock', 1, held)
    db.execute('INSERT INTO historico VALUES (?,?,?,?,?,?)', (1, 'PETR4', '2026', '1T', json.dumps({'data': {}, 'analise_completa': RESULTS}), 'u'))
    asset_page.save_new_highlights(Cursor(), 'u', 'PETR4')
    assert calls == [] and db.execute('SELECT COUNT(*) FROM asset_highlights').fetchone() == (0,)


def test_rating_saves_the_users_stars_and_returns_the_average(monkeypatch):
    calls = []

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql, args=()): calls.append((' '.join(sql.split()), args))
        def fetchone(self): return (4.5, 2, 5)

    class Conn:
        def cursor(self): return Cursor()
        def commit(self): calls.append('commit')
        def close(self): pass

    monkeypatch.setattr(asset_page, 'connection', lambda: Conn())
    assert asset_page.rating('u', 'WEGE3', stars=5) == {'average': 4.5, 'count': 2, 'mine': 5}
    assert calls[0][0].startswith('INSERT INTO asset_ratings') and calls[0][1] == ('u', 'WEGE3', 5) and 'commit' in calls
    calls.clear()
    asset_page.rating('u', 'WEGE3', remove=True)
    assert calls[0] == ('DELETE FROM asset_ratings WHERE user_id=%s AND symbol=%s', ('u', 'WEGE3'))


def test_rating_rejects_stars_outside_one_to_five():
    import pytest
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        asset_page.Rating(stars=6)
    with pytest.raises(ValidationError):
        asset_page.Rating(stars=0)


def test_favorites_add_and_list(monkeypatch):
    calls = []

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql, args=()): calls.append((' '.join(sql.split()), args))
        def fetchone(self): return (0,)
        def fetchall(self): return [('WEGE3', 'WEG'), ('MSFT', 'Microsoft')]

    class Conn:
        def cursor(self): return Cursor()
        def commit(self): pass
        def close(self): pass

    monkeypatch.setattr(asset_page, 'connection', lambda: Conn())
    assert asset_page.favorites('u', 'WEGE3', add='WEG') == {'favorite': True}
    assert any(c[0].startswith('INSERT INTO asset_favorites') and c[1] == ('u', 'WEGE3', 'WEG') for c in calls)
    assert asset_page.favorites('u') == {'favorites': [{'symbol': 'WEGE3', 'name': 'WEG'}, {'symbol': 'MSFT', 'name': 'Microsoft'}]}


def test_metric_history_waits_for_the_quarterly_filing_behind_the_share_basis(monkeypatch):
    called = []
    monkeypatch.setattr(asset_page, 'provider_multiples', lambda symbol: {})
    monkeypatch.setattr(asset_page.market_data, 'market_snapshot', lambda *a, **k: {'price': 10.0})
    monkeypatch.setattr(asset_page.asset_market, 'share_ratio', lambda symbol, price: None)
    monkeypatch.setattr(asset_page.asset_market, 'pending', lambda symbol: True)
    monkeypatch.setattr(asset_page.asset_market, 'multiples_history', lambda *a: called.append(a) or [])
    assert asset_page.metric_history('WEGE3', 'pe') == {'metric': 'pe', 'points': [], 'pending': True}
    assert called == []


def test_metric_history_ends_at_todays_value(monkeypatch):
    monkeypatch.setattr(asset_page, 'provider_multiples', lambda symbol: {'shares': None})
    monkeypatch.setattr(asset_page.market_data, 'market_snapshot', lambda *a, **k: {'price': 120.0})
    monkeypatch.setattr(asset_page.asset_market, 'share_ratio', lambda symbol, price: None)
    monkeypatch.setattr(asset_page.asset_market, 'pending', lambda symbol: False)
    monkeypatch.setattr(asset_page, 'shares_of', lambda found, price: 10.0)
    monkeypatch.setattr(asset_page.asset_market, 'multiples_history', lambda *a: [{'time': '2026-01-25', 'value': 38.7}])
    monkeypatch.setattr(asset_page, 'multiples', lambda symbol, price: {'pe': 13.2})
    points = asset_page.metric_history('NVDA', 'pe')['points']
    assert points[0] == {'time': '2026-01-25', 'value': 38.7}
    assert points[-1]['value'] == 13.2 and points[-1]['current'] and points[-1]['time'] > '2026-01-25'
    monkeypatch.setattr(asset_page, 'multiples', lambda symbol, price: {'pe': None})
    assert len(asset_page.metric_history('NVDA', 'pe')['points']) == 1  # no value today, the series stays as it was


def test_eps_price_ends_at_the_last_twelve_months(monkeypatch):
    monkeypatch.setattr(asset_page, 'provider_multiples', lambda symbol: {})
    monkeypatch.setattr(asset_page.market_data, 'market_snapshot', lambda *a, **k: {'price': 122.5})
    monkeypatch.setattr(asset_page.asset_market, 'share_ratio', lambda symbol, price: None)
    monkeypatch.setattr(asset_page.asset_market, 'pending', lambda symbol: False)
    monkeypatch.setattr(asset_page, 'shares_of', lambda found, price: 10.0)
    monkeypatch.setattr(asset_page.asset_market, 'eps_and_price', lambda *a: [{'time': '2026-01-25', 'eps': 4.9, 'price': 190.0}])
    monkeypatch.setattr(asset_page, 'multiples', lambda symbol, price: {'eps': 9.31})
    points = asset_page.eps_price('NVDA')['points']
    assert points[-1]['eps'] == 9.31 and points[-1]['price'] == 122.5 and points[-1]['current']


def test_the_free_plan_sees_the_last_two_years_or_three_quarters():
    years = {'rows': [{'end': f'{y}-12-31'} for y in range(2016, 2026)] + [{'end': '2026-09-30', 'ttm': True}], 'pending': False}
    free = asset_page.free_view(years, 'annual')
    assert [r['end'] for r in free['rows']] == ['2024-12-31', '2025-12-31', '2026-09-30'] and free['limited'] == {'shown': 2, 'total': 10}
    quarters = {'rows': [{'end': e} for e in ('2025-09-30', '2025-12-31', '2026-03-31', '2026-06-30', '2026-09-30')]}
    assert [r['end'] for r in asset_page.free_view(quarters, 'quarterly')['rows']] == ['2026-03-31', '2026-06-30', '2026-09-30']
    short = {'rows': [{'end': '2025-12-31'}]}
    assert asset_page.free_view(short, 'annual') is short  # nothing held back, nothing to say
    # What a filing says of a year before that the plan doesn't show stays out with it.
    held = {'rows': [{'end': f'{y}-12-31', 'yearAgo': {'revenue': y}} for y in (2023, 2024, 2025)]}
    assert [r.get('yearAgo') for r in asset_page.free_view(held, 'annual')['rows']] == [None, {'revenue': 2025}]
    # A quarter on another basis says so, without the year before that the plan doesn't show.
    held = {'rows': [{'end': e, 'revenue': 10, **more} for e, more in (('2024-12-31', {}), ('2025-03-31', {}), ('2025-06-30', {}), ('2025-09-30', {}),
                     ('2025-12-31', {'yearAgo': {'revenue': None, 'netIncome': 5}}))]}
    assert [(r.get('yearAgo'), r.get('newBasis')) for r in asset_page.free_view(held, 'quarterly')['rows']] == [(None, None), (None, None), (None, ['revenue'])]


def test_statements_hold_back_only_for_the_free_plan(monkeypatch):
    import asyncio
    table = {'rows': [{'end': f'{y}-12-31'} for y in range(2020, 2026)], 'pending': False}
    monkeypatch.setattr(asset_page, 'statements', lambda symbol, period: table)
    monkeypatch.setattr(asset_page, 'unlimited_analyses', lambda user: False)
    monkeypatch.setattr(asset_page, 'plan_for', lambda user: 'free')
    assert len(asyncio.run(asset_page.statement_table('WEGE3', 'annual', 'u'))['rows']) == 2
    monkeypatch.setattr(asset_page, 'plan_for', lambda user: 'premium')
    assert len(asyncio.run(asset_page.statement_table('WEGE3', 'annual', 'u'))['rows']) == 6
