import io
import zipfile

import cvm_registry
import release_pipeline


def form(year):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr(f'fca_cia_aberta_valor_mobiliario_{year}.csv',
                   'CNPJ_Companhia;Data_Referencia;Versao;Codigo_Negociacao;Data_Fim_Negociacao;Data_Inicio_Negociacao\n'
                   '84.429.695/0001-11;2025-01-01;1;WEGE3;\n'
                   '84.429.695/0001-11;2026-01-01;2;WEGE3;\n'
                   '11.111.111/0001-11;2026-01-01;1;OLDX3;2020-01-01\n'
                   '22.222.222/0001-22;2025-01-01;1;GONE3;\n'
                   '22.222.222/0001-22;2026-01-01;2;GONE3;2026-06-30\n'
                   '33.333.333/0001-33;2026-01-01;1;LIVE3;\n'
                   '33.333.333/0001-33;2026-01-01;1;LIVE3;2019-01-01\n'
                   '45.242.914/0001-05;2026-01-01;1;CEAB3;2019-10-28;2019-10-28\n'.encode('latin-1'))
        z.writestr(f'fca_cia_aberta_geral_{year}.csv',
                   'CNPJ_Companhia;Data_Referencia;Versao;Codigo_CVM;Nome_Empresarial\n'
                   '84.429.695/0001-11;2026-01-01;2;005410;WEG S.A.\n'.encode('latin-1'))
    buffer.seek(0)
    return zipfile.ZipFile(buffer)


def test_reference_form_maps_trading_codes_to_the_company():
    index = cvm_registry.parse(form(2026), 2026)
    assert index['WEGE3'] == {'cnpj': '84.429.695/0001-11', 'cvm': '5410', 'name': 'WEG S.A.'}
    assert 'OLDX3' not in index and 'GONE3' not in index  # no longer traded, as the latest form says
    assert index['LIVE3']['cnpj'] == '33.333.333/0001-33'  # an ended row beside an open one in the same form
    assert 'CEAB3' in index  # an "end" on the day trading began


def test_identity_falls_back_to_last_years_form(monkeypatch):
    monkeypatch.setattr(cvm_registry, '_index', {})
    monkeypatch.setattr(cvm_registry, '_download', lambda year: form(year) if year == 2025 else None)
    assert cvm_registry.identity('WEGE3', today=__import__('datetime').date(2026, 2, 1))['cvm'] == '5410'


def test_issuer_identity_uses_cvm_when_b3_is_down(monkeypatch):
    def down(*a, **k):
        raise release_pipeline.requests.ConnectionError('b3 down')
    monkeypatch.setattr(release_pipeline, '_issuers', {})
    monkeypatch.setattr(release_pipeline.requests, 'get', down)
    monkeypatch.setattr(cvm_registry, 'identity', lambda symbol: {'cnpj': '84.429.695/0001-11', 'cvm': '5410', 'name': 'WEG S.A.'})
    found = release_pipeline.issuer_identity('WEGE3')
    assert found['cvm'] == '5410' and found['cnpj'] == '84.429.695/0001-11' and found['market'] == 'B3'
