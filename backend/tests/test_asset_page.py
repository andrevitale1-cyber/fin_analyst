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
    assert asset_page.recent_quarters('PETR4', set(), today) == [(2026, 3), (2026, 2), (2026, 1), (2025, 4)]
    assert asset_page.recent_quarters('PETR4', {(2025, 2)}, today)[0] == (2026, 3)
    assert asset_page.recent_quarters('NVDA', {(2027, 3), (2027, 2)}, today) == [(2027, 3), (2027, 2), (2027, 1), (2026, 4)]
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


def test_highlights_follow_the_newest_analysis_and_fall_back_after_a_deletion():
    import json
    import sqlite3
    db = sqlite3.connect(':memory:')
    db.executescript('''CREATE TABLE historico(id INTEGER PRIMARY KEY,empresa TEXT,ano TEXT,trimestre TEXT,resultado_json TEXT,user_id TEXT);
        CREATE TABLE asset_highlights(user_id TEXT,symbol TEXT,fiscal_year INTEGER,fiscal_quarter INTEGER,kind TEXT,analysis_id INTEGER,
            highlights TEXT,created_at TEXT,PRIMARY KEY(user_id,symbol,fiscal_year,fiscal_quarter,kind));''')

    class Cursor:
        def execute(self, sql, params=()):
            self.rows = db.execute(sql.replace('%%', '%').replace('%s', '?').replace('::jsonb', '').replace('NOW()', 'CURRENT_TIMESTAMP'), params)
        def fetchall(self): return self.rows.fetchall()
        def fetchone(self): return self.rows.fetchone()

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
