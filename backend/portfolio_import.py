"""Import trades from the statements people download: B3 Área do Investidor (Negociação, Movimentação) or a simple CSV.

Nothing is saved on upload: the preview returns the rows, the person unticks what they do not want and the
chosen rows are saved together, or none are.
"""
import asyncio
import csv
from datetime import date, datetime, timedelta
import io
import re
import unicodedata
import zipfile
from xml.etree import ElementTree

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from account_limits import require_active_user
import portfolio

router = APIRouter(prefix='/api/portfolio/import', tags=['Portfolio'], dependencies=[Depends(portfolio.private_response)])
MAX_BYTES, MAX_UNPACKED, MAX_ROWS, MAX_COLUMNS = 2_000_000, 20_000_000, 5000, 60
# B3 codes ending 1, 2, 9, 10, 12-15 are subscription rights and receipts, not the share itself.
RIGHTS = {1, 2, 9, 10, 12, 13, 14, 15}
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def plain(text):
    """Header or label without accents, case or extra spaces, so 'Saída' and 'SAIDA' match."""
    text = unicodedata.normalize('NFKD', str(text or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', text).strip().lower()


def bad_file():
    return HTTPException(422, 'Não consegui ler o arquivo. Envie o Excel (.xlsx) ou CSV baixado da B3. / Could not read the file. Upload the Excel (.xlsx) or CSV from B3.')


def xlsx_rows(content):
    """Rows of every sheet as lists of cell values (str, float), read with the standard library only."""
    try:
        book = zipfile.ZipFile(io.BytesIO(content))
        if sum(i.file_size for i in book.infolist()) > MAX_UNPACKED:
            raise bad_file()

        def xml(name):
            # Parse as UTF-8 text without its declaration, so no other encoding can hide a DOCTYPE or entity.
            text = book.read(name).decode('utf-8-sig')
            text = re.sub(r'^\s*<\?xml[^>]*\?>', '', text)
            if re.search(r'<!\s*(DOCTYPE|ENTITY)', text, re.I):
                raise bad_file()
            return ElementTree.fromstring(text)

        names = set(book.namelist())
        shared = []
        if 'xl/sharedStrings.xml' in names:
            shared = [''.join(t.text or '' for t in si.iter(NS + 't')) for si in xml('xl/sharedStrings.xml').iter(NS + 'si')]
        rels = {r.get('Id'): r.get('Target') for r in xml('xl/_rels/workbook.xml.rels')} if 'xl/_rels/workbook.xml.rels' in names else {}
        sheets = []
        for sheet in xml('xl/workbook.xml').iter(NS + 'sheet'):
            target = (rels.get(sheet.get(REL + 'id')) or '').lstrip('/')
            path = target if target.startswith('xl/') else 'xl/' + target
            if path in names:
                sheets.append(path)
        for path in sheets or sorted(n for n in names if n.startswith('xl/worksheets/sheet')):
            table = []
            for row in xml(path).iter(NS + 'row'):
                cells = []
                for c in row.iter(NS + 'c'):
                    column = re.match(r'[A-Z]{1,3}', c.get('r') or '')
                    if column:  # keep columns in place when empty cells are left out
                        index = 0
                        for ch in column.group():
                            index = index * 26 + ord(ch) - 64
                        if index > MAX_COLUMNS:  # the statements use a dozen columns; never pad far out
                            continue
                        cells.extend([''] * (index - 1 - len(cells)))
                    if len(cells) >= MAX_COLUMNS:
                        continue
                    kind, v = c.get('t'), c.find(NS + 'v')
                    if kind == 's' and v is not None:
                        value = shared[int(v.text)]
                    elif kind == 'inlineStr':
                        value = ''.join(t.text or '' for t in c.iter(NS + 't'))
                    elif v is not None and v.text is not None:
                        value = v.text if kind in ('str', 'e', 'b') else float(v.text)
                    else:
                        value = ''
                    cells.append(value)
                table.append(cells)
            yield table, False
    except HTTPException:
        raise
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, ValueError, IndexError):  # UnicodeDecodeError is a ValueError
        raise bad_file() from None


def csv_rows(content):
    try:
        text = content.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = content.decode('latin-1')
    first = text.split('\n', 1)[0]
    delimiter = max(';,\t', key=first.count)
    # A semicolon CSV is the Brazilian Excel export: comma decimals, so '1.000' is a thousand.
    yield list(csv.reader(io.StringIO(text), delimiter=delimiter)), delimiter == ';'


def number(value, comma_decimal=False):
    """Number from a cell: Excel floats as they are, text like 'R$ 1.234,56', '1,234.56' or '27.14'."""
    if isinstance(value, float):
        return round(value, 10)
    text = re.sub(r'[^\d,.\-]', '', str(value))
    if not re.search(r'\d', text):
        return None
    if ',' in text and '.' in text:
        text = text.replace('.', '').replace(',', '.') if text.rfind(',') > text.rfind('.') else text.replace(',', '')
    elif ',' in text:
        text = text.replace('.', '').replace(',', '.')
    elif text.count('.') > 1 or (comma_decimal and re.fullmatch(r'-?\d{1,3}(\.\d{3})+', text)):
        text = text.replace('.', '')  # '1.234.567', or '1.000' where commas are the decimals
    try:
        return float(text)
    except ValueError:
        return None


def day(value):
    if isinstance(value, float):  # Excel serial, 1900 system
        return date(1899, 12, 30) + timedelta(days=int(value)) if 1 < value < 100000 else None
    text = str(value).strip()[:10]
    for pattern in ('%d/%m/%Y', '%Y-%m-%d', '%d-%m-%Y', '%d/%m/%y'):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            pass
    return None


def ticker(value):
    """B3 code from a cell ('PETR4F', 'PETR4 - PETROBRAS ...'); None for anything that is not a listed share, fund or BDR."""
    code = plain(str(value).split(' - ')[0]).upper().replace(' ', '')
    code = re.sub(r'(?<=\d)F$', '', code)  # odd-lot market trades the same security
    match = re.fullmatch(r'[A-Z]{4}(\d{1,2})', code)
    if match and int(match.group(1)) not in RIGHTS:
        return code
    return None


FORMATS = {
    # name: (required headers, label)
    'negociacao': ({'data do negocio', 'tipo de movimentacao', 'codigo de negociacao', 'quantidade', 'preco'}, 'Extrato B3 · Negociação'),
    'movimentacao': ({'entrada/saida', 'data', 'movimentacao', 'produto', 'quantidade', 'preco unitario'}, 'Extrato B3 · Movimentação'),
    'csv': ({'ticker', 'data', 'tipo', 'quantidade', 'preco'}, 'Planilha importada'),
}
ALIASES = {'ativo': 'ticker', 'codigo': 'ticker', 'symbol': 'ticker', 'date': 'data', 'type': 'tipo', 'operacao': 'tipo',
           'side': 'tipo', 'quantity': 'quantidade', 'qtd': 'quantidade', 'qtde': 'quantidade', 'price': 'preco',
           'preco unitario': 'preco', 'preco medio': 'preco'}


def find_table(table):
    """(format, header index map, data rows) when the header sits in the first 20 rows; else None."""
    for i, row in enumerate(table[:20]):
        headers = [plain(cell) for cell in row]
        for name, (required, _) in FORMATS.items():
            names = headers if name != 'csv' else [ALIASES.get(h, h) for h in headers]
            if required <= set(names):
                return name, {h: names.index(h) for h in required | set(names)}, table[i + 1:]
    return None


OTHER = 'Renda fixa, Tesouro, direitos e outros sem código de ação'


def read_row(name, col, row, comma=False):
    """One parsed row: ({symbol, side, quantity, price, trade_date}, None) or (None, reason for skipping)."""
    num = lambda key: number(get(key), comma)  # noqa: E731
    get = lambda key: row[col[key]] if col.get(key) is not None and col[key] < len(row) else ''  # noqa: E731
    if not any(str(c).strip() for c in row):
        return None, None
    if name == 'negociacao':
        side = plain(get('tipo de movimentacao'))
        market = plain(get('mercado'))
        if market and market not in ('mercado a vista', 'mercado fracionario'):
            return None, 'Opções, termo e futuros'
        symbol, when, price = ticker(get('codigo de negociacao')), day(get('data do negocio')), num('preco')
    elif name == 'movimentacao':
        kind, direction = plain(get('movimentacao')), plain(get('entrada/saida'))
        symbol, when, price = ticker(get('produto')), day(get('data')), num('preco unitario')
        if kind in ('dividendo', 'juros sobre capital proprio', 'rendimento') or 'transferido' in kind:
            return None, 'Proventos (a carteira calcula sozinha)'
        if not symbol:
            return None, OTHER
        if kind == 'transferencia - liquidacao':
            if price is None or price <= 0:
                return None, 'Aluguel de ações (sem preço)'
            side = 'compra' if direction.startswith(('credito', 'entrada')) else 'venda'
        elif kind in ('desdobro', 'bonificacao em ativos') and direction.startswith(('credito', 'entrada')):
            side, price = 'compra', 0.0  # new shares at no cost: the quantity grows and the average price falls
        else:
            label = str(get('movimentacao')).strip() or 'Outros'
            return None, label[:40]
    else:
        side = plain(get('tipo'))
        typed = str(get('ticker')).strip().upper()
        # A B3-shaped code goes through the B3 rules; a code without digits (AAPL, BRK.B) is taken as typed.
        symbol = ticker(typed) or (typed if portfolio.SYMBOL.fullmatch(typed) and not re.search(r'\d', typed) else None)
        when, price = day(get('data')), num('preco')
    quantity = num('quantidade')
    side = 'buy' if side.startswith(('compra', 'buy', 'c')) else 'sell' if side.startswith(('venda', 'sell', 'v')) else None
    if not symbol:
        return None, OTHER
    if not side or not when or not quantity or quantity <= 0 or price is None or price < 0:
        return None, 'Linhas incompletas'
    return {'symbol': symbol, 'side': side, 'quantity': quantity, 'price': price, 'trade_date': when}, None


def parse(content):
    if content.startswith(b'\xd0\xcf\x11\xe0'):  # old binary .xls
        raise HTTPException(422, 'Esse é o formato .xls antigo. Abra no Excel e salve como .xlsx, ou baixe de novo em Excel na B3. / Old .xls format: save it as .xlsx.')
    tables = csv_rows(content) if not content.startswith(b'PK') else xlsx_rows(content)
    rows, skipped, kind = [], {}, None
    for table, comma in tables:
        found = find_table(table)
        if not found:
            continue
        kind, col, data = found
        for raw in data:
            row, reason = read_row(kind, col, raw, comma)
            if row:
                rows.append({**row, 'note': FORMATS[kind][1], 'review': row['price'] == 0})
            elif reason:
                skipped[reason] = skipped.get(reason, 0) + 1
            if len(rows) > MAX_ROWS:
                raise HTTPException(422, f'O arquivo passa de {MAX_ROWS} operações. Exporte um período menor. / More than {MAX_ROWS} trades; export a shorter period.')
    if kind is None:
        raise HTTPException(422, 'Não reconheci as colunas. Use o extrato de Negociação ou de Movimentação da B3, ou uma planilha com Ticker, Data, Tipo, Quantidade e Preço. / Unknown columns.')
    return kind, rows, skipped


def mark(rows, existing, today):
    """Status of each row: ready, review (shares B3 credits at no cost), duplicate (already in the portfolio), oversold or future."""
    existing = portfolio.executed(existing)
    for r in rows:
        r['status'] = 'future' if r['trade_date'] > today else 'review' if r.pop('review') else 'ready'
    # Pair imported rows with saved trades of the same terms (B3 settles two business days after the trade),
    # closest dates first across all pairs, so no row takes a saved trade another row matches better.
    pairs = sorted((abs((t['trade_date'] - r['trade_date']).days), i, j) for i, r in enumerate(rows) if r['status'] != 'future'
                   for j, t in enumerate(existing) if t['symbol'] == r['symbol'] and t['side'] == r['side']
                   and abs(t['quantity'] - r['quantity']) < 1e-9 and abs(t['price'] - r['price']) < 0.005
                   and abs((t['trade_date'] - r['trade_date']).days) <= 7)
    used_rows, used_trades = set(), set()
    for _, i, j in pairs:
        if i not in used_rows and j not in used_trades:
            used_rows.add(i)
            used_trades.add(j)
            rows[i]['status'] = 'duplicate'
    # Replay each ticker in the order save_many checks it (date, saved trades first, then new buys before sales),
    # so a sale is kept only if it leaves every later balance, saved sales included, at zero or above.
    for symbol in {r['symbol'] for r in rows}:
        events = [(t['trade_date'], 0, i, t['quantity'] * (1 if t['side'] == 'buy' else -1), None)
                  for i, t in enumerate(t for t in existing if t['symbol'] == symbol)]
        new = sorted((r for r in rows if r['symbol'] == symbol and r['status'] in ('ready', 'review')), key=order)
        events += [(r['trade_date'], 1, i, r['quantity'] * (1 if r['side'] == 'buy' else -1), r) for i, r in enumerate(new)]
        events.sort(key=lambda e: e[:3])
        sells = [k for k, e in enumerate(events) if e[4] is not None and e[3] < 0]
        pending, balance, running = set(sells), [], 0.0
        for k, e in enumerate(events):
            running += e[3] if k not in pending else 0.0
            balance.append(running)
        for k in sells:
            amount = -events[k][3]
            if min(balance[k:]) + portfolio.EPSILON < amount:
                events[k][4]['status'] = 'oversold'
            else:
                balance[k:] = [b - amount for b in balance[k:]]
    return rows


def order(row):
    return row['trade_date'], row['side'] == 'sell'  # same day: buy first, so a day trade never sells before it buys


@router.post('/preview')
async def preview(file: UploadFile = File(...), user: str = Depends(require_active_user)):
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, 'Arquivo maior que 2 MB. Exporte um período menor. / File over 2 MB.')
    kind, rows, skipped = await asyncio.to_thread(parse, content)
    existing = await asyncio.to_thread(portfolio.load_trades, user)
    rows = mark(rows, existing, date.today())
    rows.sort(key=order, reverse=True)
    return {'format': kind, 'label': FORMATS[kind][1],
            'rows': [{**r, 'trade_date': r['trade_date'].isoformat()} for r in rows],
            'skipped': [{'reason': k, 'count': v} for k, v in sorted(skipped.items(), key=lambda kv: -kv[1])]}


class Batch(BaseModel):
    trades: list[portfolio.Trade] = Field(min_length=1, max_length=portfolio.MAX_TRADES)
    # One id per review screen, so a resent request after a lost response is recognised and saves nothing twice.
    import_id: str = Field(min_length=8, max_length=64, pattern=r'^[A-Za-z0-9-]+$')


@router.post('', status_code=201)
async def import_trades(batch: Batch, user: str = Depends(require_active_user)):
    values = sorted((portfolio.checked(t) for t in batch.trades), key=order)
    added = await asyncio.to_thread(portfolio.save_many, user, values, batch.import_id)
    return {'imported': len(values), 'alreadySaved': added == 0}
