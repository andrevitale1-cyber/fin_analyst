import asyncio

import pytest
from fastapi import HTTPException

import asset_page
import company_profile


class Reply:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(company_profile, '_sectors', {})
    monkeypatch.setattr(company_profile, '_profiles', {})


def test_sectors_from_b3_classification_and_sec_codes():
    assert company_profile.b3_sector('Financeiro / Intermediários Financeiros / Bancos') == 'financeiro'
    assert company_profile.b3_sector('Consumo não Cíclico / Alimentos Processados / Carnes') == 'nao_ciclico'
    assert company_profile.b3_sector('Consumo Cíclico / Comércio / Tecidos') == 'ciclico'
    assert company_profile.b3_sector('Petróleo, Gás e Biocombustíveis / Petróleo') == 'petroleo'
    assert company_profile.b3_sector('') is None
    assert company_profile.sic_sector('7372') == 'tecnologia'
    assert company_profile.sic_sector(3674) == 'tecnologia'
    assert company_profile.sic_sector('2834') == 'saude'
    assert company_profile.sic_sector('6022') == 'financeiro'
    assert company_profile.sic_sector('3711') == 'ciclico'
    assert company_profile.sic_sector(None) is None


def test_wikipedia_takes_the_first_article_about_the_company(monkeypatch):
    pages = {'query': {'pages': {
        '1': {'index': 1, 'extract': 'Pine é uma árvore conífera do gênero Pinus, comum no hemisfério norte e muito usada na indústria madeireira.' * 2},
        '2': {'index': 2, 'fullurl': 'https://pt.wikipedia.org/wiki/Banco_Pine',
              'extract': 'O Banco Pine é um banco brasileiro fundado em 1997, com foco em crédito para empresas de grande porte. ' * 3}}}}
    seen = {}
    def fake_get(url, headers=None, timeout=None, params=None):
        seen.update(params)
        return Reply(pages)
    monkeypatch.setattr(company_profile.requests, 'get', fake_get)
    text, url, item = company_profile.wikipedia(['BANCO PINE S.A.'], 'pt')
    assert url == 'https://pt.wikipedia.org/wiki/Banco_Pine' and text.startswith('O Banco Pine é um banco brasileiro')
    assert seen['gsrsearch'] == 'BANCO PINE'


def test_wikipedia_rejects_articles_about_something_else(monkeypatch):
    pages = {'query': {'pages': {'1': {'index': 1, 'extract': 'Microsoft Flight Simulator é um jogo de simulação de voo lançado em 2020 para computadores.' * 2}}}}
    monkeypatch.setattr(company_profile.requests, 'get', lambda *a, **k: Reply(pages))
    assert company_profile.wikipedia(['MICROSOFT CORP'], 'pt') == (None, None, None)


def test_profile_falls_back_to_b3_activity_and_caches(monkeypatch):
    calls = []
    def detail(symbol):
        calls.append(symbol)
        return {'name': 'PINE', 'classification': 'Financeiro / Intermediários Financeiros / Bancos', 'activity': 'Banco múltiplo.',
                'sector': 'financeiro', 'industry': 'Bancos', 'website': 'www.pine.com'}
    monkeypatch.setattr(company_profile, '_detail', detail)
    monkeypatch.setattr(company_profile, 'wikipedia', lambda names, lang: (None, None, None))
    import company_business
    monkeypatch.setattr(company_business, 'description', lambda symbol, lang, name, on_ready=None, known=True: (None, False))
    found = company_profile.profile('PINE4', 'pt')
    assert found['about'] == 'Banco múltiplo.' and found['source'] == {'name': 'B3', 'url': None}
    assert found['sector'] == 'Financeiro' and found['website'] == 'https://www.pine.com'
    assert company_profile.profile('PINE4', 'pt') == found and calls == ['PINE4']
    assert company_profile.sectors(['PINE4', 'XYZW11'], 'en') == {'PINE4': {'key': 'financeiro', 'label': 'Financials'},
                                                                  'XYZW11': {'key': 'financeiro', 'label': 'Financials'}}


def test_funds_and_bdrs_without_b3_detail(monkeypatch):
    monkeypatch.setattr(company_profile, '_b3_detail', lambda symbol: {})
    assert company_profile._detail('HGLG11')['sector'] == 'fundos'
    assert company_profile._detail('AAPL34')['sector'] == 'bdrs'


def test_sector_route_checks_tickers():
    with pytest.raises(HTTPException):
        asyncio.run(asset_page.sectors(symbols='PETR4,../x', lang='pt', user='u'))


def test_release_route_returns_the_cached_release_without_a_search(monkeypatch):
    monkeypatch.setattr(asset_page, 'released', lambda symbol: {(2026, 3): 'https://ri.example.com/3T26.pdf'})
    monkeypatch.setattr(asset_page, 'claim_live_search', lambda *a: pytest.fail('no search for a cached release'))
    assert asyncio.run(asset_page.release('PINE4', 2026, 3, user='u')) == {'url': 'https://ri.example.com/3T26.pdf'}


def test_release_route_remembers_a_miss(monkeypatch):
    import release_pipeline
    monkeypatch.setattr(asset_page, 'released', lambda symbol: {})
    monkeypatch.setattr(asset_page, '_misses', {})
    monkeypatch.setattr(asset_page, 'claim_live_search', lambda *a: True)
    tries = []
    def fetch(*a, **k):
        tries.append(a)
        raise release_pipeline.ReleaseError('not_found')
    monkeypatch.setattr(release_pipeline, 'fetch_release', fetch)
    for _ in range(2):
        with pytest.raises(HTTPException) as caught:
            asyncio.run(asset_page.release('PINE4', 2026, 1, user='u'))
        assert caught.value.status_code == 404
    assert len(tries) == 1


def test_release_route_does_not_remember_a_search_outage(monkeypatch):
    import release_pipeline
    monkeypatch.setattr(asset_page, 'released', lambda symbol: {})
    monkeypatch.setattr(asset_page, '_misses', {})
    monkeypatch.setattr(asset_page, 'claim_live_search', lambda *a: True)
    calls = []
    def fetch(*a, **k):
        calls.append(k)
        raise release_pipeline.ReleaseError('search_unavailable')
    monkeypatch.setattr(release_pipeline, 'fetch_release', fetch)
    for _ in range(2):
        with pytest.raises(HTTPException) as caught:
            asyncio.run(asset_page.release('JBSS3', 2026, 1, user='u'))
        assert caught.value.status_code == 502
    assert len(calls) == 2 and 'market' not in calls[0]


def test_wikidata_gives_founding_headquarters_and_people(monkeypatch):
    entity = {'entities': {'Q1': {'claims': {
        'P571': [{'mainsnak': {'datavalue': {'value': {'time': '+1953-10-03T00:00:00Z'}}}}],
        'P1128': [{'mainsnak': {'datavalue': {'value': {'amount': '+41721'}}}}],
        'P159': [{'mainsnak': {'datavalue': {'value': {'id': 'Q8678'}}}}],
        'P169': [{'mainsnak': {'datavalue': {'value': {'id': 'Q99'}}}}]}}}}
    labels = {'entities': {'Q8678': {'labels': {'pt': {'value': 'Rio de Janeiro'}}}, 'Q99': {'labels': {'en': {'value': 'Ana Silva'}}}}}
    monkeypatch.setattr(company_profile.requests, 'get', lambda url, **k: Reply(entity if 'EntityData' in url else labels))
    assert company_profile.wikidata('Q1', 'pt') == {'founded': 1953, 'employees': 41721, 'headquarters': 'Rio de Janeiro', 'ceo': 'Ana Silva'}
    assert company_profile.wikidata('../x', 'pt') == {}


def test_wikidata_prefers_current_claims(monkeypatch):
    entity = {'entities': {'Q1': {'claims': {
        'P1128': [{'rank': 'normal', 'mainsnak': {'datavalue': {'value': {'amount': '+50000'}}},
                   'qualifiers': {'P585': [{'datavalue': {'value': {'time': '+2024-12-31T00:00:00Z'}}}]}},
                  {'rank': 'normal', 'mainsnak': {'datavalue': {'value': {'amount': '+30000'}}},
                   'qualifiers': {'P585': [{'datavalue': {'value': {'time': '+2019-12-31T00:00:00Z'}}}]}}],
        'P169': [{'rank': 'normal', 'mainsnak': {'datavalue': {'value': {'id': 'Q98'}}},
                  'qualifiers': {'P582': [{'datavalue': {'value': {'time': '+2020-01-01T00:00:00Z'}}}]}},
                 {'rank': 'normal', 'mainsnak': {'datavalue': {'value': {'id': 'Q99'}}}}]}}}}
    labels = {'entities': {'Q99': {'labels': {'pt': {'value': 'Ana Silva'}}}, 'Q98': {'labels': {'pt': {'value': 'Ex Chefe'}}}}}
    monkeypatch.setattr(company_profile.requests, 'get', lambda url, **k: Reply(entity if 'EntityData' in url else labels))
    assert company_profile.wikidata('Q1', 'pt') == {'employees': 50000, 'ceo': 'Ana Silva'}


def test_the_ai_summary_replaces_wikipedia_once_written(monkeypatch):
    import company_business
    monkeypatch.setattr(company_profile, '_profiles', {})
    monkeypatch.setattr(company_profile, 'sector_of', lambda symbol: {'name': 'Microsoft', 'sector': 'tecnologia'})
    monkeypatch.setattr(company_profile, 'wikipedia', lambda names, lang: ('Texto da Wikipedia.', 'https://pt.wikipedia.org/wiki/Microsoft', None))
    state = {'written': None, 'writing': True}
    monkeypatch.setattr(company_business, 'description', lambda symbol, lang, name, on_ready=None, known=True: (state['written'], state['writing']))
    first = company_profile.profile('MSFT', 'pt')
    assert first['about'] == 'Texto da Wikipedia.' and first['aboutPending'] is True
    state.update(written={'text': 'A Microsoft desenvolve software.', 'source': {'name': 'SEC', 'url': None}}, writing=False)
    company_profile.forget('MSFT')
    second = company_profile.profile('MSFT', 'pt')
    assert second['about'] == 'A Microsoft desenvolve software.' and second['aboutPending'] is False


def test_a_failed_b3_detail_is_not_a_fund_and_is_kept_briefly(monkeypatch):
    import release_pipeline
    monkeypatch.setattr(release_pipeline, 'issuer_identity', lambda symbol: {'cvm': '1', 'name': 'TAESA'})
    def down(*a, **k):
        raise company_profile.requests.ConnectionError('b3 down')
    monkeypatch.setattr(company_profile.requests, 'get', down)
    detail = company_profile._detail('TAEE11')
    assert detail['name'] == 'TAESA' and detail['sector'] is None and detail['partial']


def test_bdrs_get_no_brazilian_country(monkeypatch):
    import company_business
    monkeypatch.setattr(company_profile, '_profiles', {})
    monkeypatch.setattr(company_profile, 'sector_of', lambda symbol: {'name': 'X', 'sector': 'bdrs'})
    monkeypatch.setattr(company_profile, 'wikipedia', lambda names, lang: (None, None, None))
    monkeypatch.setattr(company_business, 'description', lambda symbol, lang, name, on_ready=None, known=True: (None, False))
    assert company_profile.profile('AAPL34', 'pt')['country'] is None
    assert company_profile.profile('WEGE3', 'pt')['country'] == 'Brasil'
