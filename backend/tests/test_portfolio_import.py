from datetime import date
import io
import zipfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import portfolio
import portfolio_import
from account_limits import require_active_user
from test_account_limits import database  # noqa: F401
from test_portfolio import client  # noqa: F401


def xlsx(rows):
    """Smallest workbook Excel writes: text as inline strings, numbers as numbers, a title row above the header."""
    def cell(ref, value):
        if isinstance(value, (int, float)):
            return f'<c r="{ref}"><v>{value}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'
    body = ''.join(f'<row r="{i + 1}">' + ''.join(cell(f'{chr(65 + j)}{i + 1}', v) for j, v in enumerate(row) if v != '') + '</row>'
                   for i, row in enumerate(rows))
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('xl/workbook.xml', f'<workbook {ns} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Mov" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', f'<worksheet {ns}><sheetData>{body}</sheetData></worksheet>')
    return buffer.getvalue()


MOVIMENTACAO = [
    ['Extrato de movimentação'],
    ['Entrada/Saída', 'Data', 'Movimentação', 'Produto', 'Instituição', 'Quantidade', 'Preço unitário', 'Valor da Operação'],
    ['Credito', '03/02/2026', 'Transferência - Liquidação', 'PETR4 - PETROLEO BRASILEIRO S.A. PETROBRAS', 'XP', 100, 30.5, 3050],
    ['Credito', '10/02/2026', 'Dividendo', 'PETR4 - PETROLEO BRASILEIRO S.A. PETROBRAS', 'XP', 100, 0.5, 50],
    ['Debito', '12/03/2026', 'Transferência - Liquidação', 'PETR4 - PETROLEO BRASILEIRO S.A. PETROBRAS', 'XP', 40, 'R$ 35,00', 1400],
    ['Debito', '15/03/2026', 'Transferência - Liquidação', 'VALE3 - VALE S.A.', 'XP', 10, '-', '-'],
    ['Credito', '20/04/2026', 'Desdobro', 'ITSA4 - ITAUSA S.A.', 'XP', 20, '-', '-'],
    ['Credito', '05/05/2026', 'COMPRA / VENDA', 'Tesouro Selic 2029', 'XP', 1, 15000, 15000],
    ['Credito', '06/05/2026', 'Transferência - Liquidação', 'PETR1 - DIREITO', 'XP', 5, 1, 5],
]


def test_movement_statement_keeps_settlements_and_free_shares_and_counts_the_rest():
    kind, rows, skipped = portfolio_import.parse(xlsx(MOVIMENTACAO))
    assert kind == 'movimentacao'
    assert [(r['symbol'], r['side'], r['quantity'], r['price'], r['trade_date']) for r in rows] == [
        ('PETR4', 'buy', 100, 30.5, date(2026, 2, 3)), ('PETR4', 'sell', 40, 35.0, date(2026, 3, 12)),
        ('ITSA4', 'buy', 20, 0.0, date(2026, 4, 20))]
    assert rows[2]['review'] and not rows[0]['review']
    assert skipped == {'Proventos (a carteira calcula sozinha)': 1, 'Aluguel de ações (sem preço)': 1,
                       portfolio_import.OTHER: 2}


def test_trading_statement_drops_the_odd_lot_suffix_and_skips_options():
    sheet = [['Data do Negócio', 'Tipo de Movimentação', 'Mercado', 'Prazo/Vencimento', 'Instituição', 'Código de Negociação', 'Quantidade', 'Preço', 'Valor'],
             [46031.0, 'Compra', 'Mercado Fracionário', '-', 'XP', 'WEGE3F', 7, 40.1, 280.7],
             ['02/01/2026', 'Venda', 'Opção de Compra', '-', 'XP', 'PETRA300', 100, 1.2, 120]]
    kind, rows, skipped = portfolio_import.parse(xlsx(sheet))
    assert kind == 'negociacao'
    assert rows == [{'symbol': 'WEGE3', 'side': 'buy', 'quantity': 7, 'price': 40.1, 'trade_date': date(2026, 1, 9),
                     'note': 'Extrato B3 · Negociação', 'review': False}]
    assert skipped == {'Opções, termo e futuros': 1}


def test_csv_with_semicolons_and_brazilian_numbers():
    content = 'Ativo;Data;Tipo;Quantidade;Preço\nbbas3;2026-01-05;Compra;1.000;R$ 27,14\nAAPL;06/01/2026;Venda;2;1.234,50\n'.encode()
    kind, rows, _ = portfolio_import.parse(content)
    assert kind == 'csv'
    assert [(r['symbol'], r['side'], r['quantity'], r['price']) for r in rows] == [('BBAS3', 'buy', 1000.0, 27.14), ('AAPL', 'sell', 2, 1234.5)]


@pytest.mark.parametrize('content', [b'not a spreadsheet', b'PK\x03\x04broken', b'\xd0\xcf\x11\xe0old'])
def test_unreadable_files_are_refused(content):
    with pytest.raises(portfolio_import.HTTPException) as error:
        portfolio_import.parse(content)
    assert error.value.status_code == 422


def test_far_away_column_references_are_ignored_not_padded():
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('xl/workbook.xml', f'<workbook {ns}><sheets/></workbook>')
        z.writestr('xl/worksheets/sheet1.xml', f'<worksheet {ns}><sheetData><row r="1"><c r="AAAAAAA1" t="inlineStr"><is><t>x</t></is></c>'
                   '<c r="B1" t="inlineStr"><is><t>ok</t></is></c></row></sheetData></worksheet>')
    (table, _), = portfolio_import.xlsx_rows(buffer.getvalue())
    assert table == [['', 'ok']]


def test_numbers_read_both_conventions():
    assert [portfolio_import.number(v) for v in ('R$ 1.234,56', '1,234.56', '27.14', '0,018', '-', 12.0)] == [1234.56, 1234.56, 27.14, 0.018, None, 12.0]


def row(symbol, side, quantity, price, day):
    return {'symbol': symbol, 'side': side, 'quantity': quantity, 'price': price, 'trade_date': date.fromisoformat(day),
            'note': '', 'review': False}


def test_rows_already_saved_or_selling_more_than_held_are_flagged():
    existing = [{'id': 1, 'symbol': 'PETR4', 'side': 'buy', 'status': 'executed', 'quantity': 100, 'price': 30.5,
                 'trade_date': date(2026, 1, 30), 'note': ''}]
    rows = portfolio_import.mark([row('PETR4', 'buy', 100, 30.5, '2026-02-03'),  # same trade, settled two days later
                                  row('VALE3', 'sell', 10, 60, '2026-02-03'),
                                  row('ITSA4', 'buy', 5, 10, '2026-02-03'), row('ITSA4', 'sell', 5, 11, '2026-02-03')],
                                 existing, date(2026, 12, 15))
    assert [r['status'] for r in rows] == ['duplicate', 'oversold', 'ready', 'ready']


@pytest.fixture
def api(client):  # noqa: F811
    test_client, user = client
    test_client.app.include_router(portfolio_import.router)
    return test_client, user


def test_preview_then_import_saves_all_rows_or_none(api):
    test_client, user = api
    preview = test_client.post('/api/portfolio/import/preview', files={'file': ('mov.xlsx', xlsx(MOVIMENTACAO))}).json()
    assert preview['format'] == 'movimentacao' and len(preview['rows']) == 3
    trades = [{k: r[k] for k in ('symbol', 'side', 'quantity', 'price', 'trade_date', 'note')} for r in preview['rows']]
    oversell = [t for t in trades if t['side'] == 'sell'] + [{**trades[0], 'side': 'sell', 'quantity': 999}]
    refused = test_client.post('/api/portfolio/import', json={'trades': oversell, 'import_id': 'preview-1'})
    assert refused.status_code == 400 and 'PETR4' in refused.json()['detail']
    assert portfolio.load_trades(user['id']) == []
    assert test_client.post('/api/portfolio/import', json={'trades': trades, 'import_id': 'preview-1'}).json() == {'imported': 3, 'alreadySaved': False}
    assert len(portfolio.load_trades(user['id'])) == 3
    again = test_client.post('/api/portfolio/import/preview', files={'file': ('mov.xlsx', xlsx(MOVIMENTACAO))}).json()
    assert {r['status'] for r in again['rows']} == {'duplicate'}


def test_import_respects_the_ticker_limit(api, monkeypatch):
    test_client, _ = api
    monkeypatch.setattr(portfolio, 'MAX_SYMBOLS', 1)
    trades = [{'symbol': s, 'side': 'buy', 'quantity': 1, 'price': 10, 'trade_date': '2026-01-05'} for s in ('PETR4', 'VALE3')]
    assert test_client.post('/api/portfolio/import', json={'trades': trades, 'import_id': 'preview-2'}).status_code == 400


def saved(id, symbol, side, quantity, price, day):
    return {'id': id, 'symbol': symbol, 'side': side, 'status': 'executed', 'quantity': quantity, 'price': price,
            'trade_date': date.fromisoformat(day), 'note': ''}


def test_a_sale_before_a_later_saved_purchase_is_oversold():
    rows = portfolio_import.mark([row('PETR4', 'sell', 10, 30, '2026-01-10')], [saved(1, 'PETR4', 'buy', 10, 30, '2026-02-01')], date(2026, 12, 15))
    assert rows[0]['status'] == 'oversold'


def test_a_sale_that_leaves_a_later_saved_sale_short_is_oversold():
    existing = [saved(1, 'PETR4', 'buy', 100, 30, '2026-01-02'), saved(2, 'PETR4', 'sell', 100, 35, '2026-03-02')]
    rows = portfolio_import.mark([row('PETR4', 'sell', 50, 32, '2026-02-02')], existing, date(2026, 12, 15))
    assert rows[0]['status'] == 'oversold'


def test_duplicates_match_the_nearest_trade_and_future_rows_reserve_nothing():
    existing = [saved(1, 'PETR4', 'buy', 10, 30, '2026-01-02'), saved(2, 'PETR4', 'buy', 10, 30, '2026-01-07')]
    rows = portfolio_import.mark([row('PETR4', 'buy', 10, 30, '2026-01-07'), row('PETR4', 'buy', 10, 30, '2026-01-04')], existing, date(2026, 12, 15))
    assert [r['status'] for r in rows] == ['duplicate', 'duplicate']
    rows = portfolio_import.mark([row('VALE3', 'buy', 1, 60, '2026-12-20'), row('VALE3', 'buy', 1, 60, '2026-12-14')],
                                 [saved(3, 'VALE3', 'buy', 1, 60, '2026-12-15')], date(2026, 12, 15))
    assert [r['status'] for r in rows] == ['future', 'duplicate']


def test_semicolon_csv_keeps_dot_decimals():
    assert [portfolio_import.number(v, True) for v in ('35.20', '1.5', '1.000', '1.234.567', '1.234,5')] == [35.2, 1.5, 1000.0, 1234567.0, 1234.5]


def test_xml_declared_in_another_encoding_is_refused():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('xl/workbook.xml', '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "b">]><workbook/>'.encode('utf-16'))
    with pytest.raises(portfolio_import.HTTPException):
        list(portfolio_import.xlsx_rows(buffer.getvalue()))


def test_a_retried_import_saves_nothing_twice_but_a_new_one_with_the_same_trades_does(api):
    test_client, user = api
    trades = [{'symbol': 'PETR4', 'side': 'buy', 'quantity': 10, 'price': 30, 'trade_date': '2026-01-05', 'note': 'Extrato B3 · Negociação'}]
    send = lambda key: test_client.post('/api/portfolio/import', json={'trades': trades, 'import_id': key}).json()  # noqa: E731
    assert send('screen-one') == {'imported': 1, 'alreadySaved': False}
    assert send('screen-one') == {'imported': 1, 'alreadySaved': True}
    assert send('screen-two') == {'imported': 1, 'alreadySaved': False}  # a second identical fill is the person's call
    assert len(portfolio.load_trades(user['id'])) == 2


def test_an_earlier_row_does_not_take_a_closer_match_from_a_later_row():
    rows = portfolio_import.mark([row('PETR4', 'buy', 10, 30, '2026-01-02'), row('PETR4', 'buy', 10, 30, '2026-01-07')],
                                 [saved(1, 'PETR4', 'buy', 10, 30, '2026-01-07')], date(2026, 12, 15))
    assert [r['status'] for r in rows] == ['ready', 'duplicate']
