"""Ticker to company, from CVM's own reference form (FCA): the trading codes each company declares, its CVM code,
CNPJ and name. It backs up B3's listed-companies service, so the statements still load when that service is down."""
import csv
from datetime import date
import io
import logging
from pathlib import Path
import tempfile
import threading
import time
import zipfile

import requests

BASE = 'https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/FCA/DADOS'
LIMIT = 48_000_000
logger = logging.getLogger('uvicorn.error')
_lock = threading.Lock()
_index = {}  # year -> (expires, {ticker: {'cnpj', 'cvm', 'name'}})


def _field(row, *names):
    """A column by any of its names, ignoring case: CVM's headers have changed spelling over the years."""
    lowered = {k.lower().strip(): v for k, v in row.items() if k}
    for name in names:
        value = lowered.get(name.lower())
        if value is not None:
            return value.strip()
    return ''


def _download(year):
    cache = Path(tempfile.gettempdir()) / 'finanalyzer-cvm'
    cache.mkdir(exist_ok=True)
    target = cache / f'fca-{year}-{date.today().isoformat()}.zip'
    if not target.exists():
        with requests.get(f'{BASE}/fca_cia_aberta_{year}.zip', timeout=(4, 35), stream=True, allow_redirects=False) as response:
            if response.status_code == 404:
                return None
            response.raise_for_status()
            if response.status_code != 200:
                raise ValueError('CVM reference form unavailable')
            with tempfile.NamedTemporaryFile(dir=cache, suffix='.part', delete=False) as handle:
                pending = Path(handle.name)
                try:
                    size = 0
                    for chunk in response.iter_content(65536):
                        size += len(chunk)
                        if size > LIMIT:
                            raise ValueError('CVM reference form exceeds limit')
                        handle.write(chunk)
                except Exception:
                    handle.close()
                    pending.unlink(missing_ok=True)
                    raise
        pending.replace(target)
        for stale in cache.glob(f'fca-{year}-*.zip'):
            if stale != target:
                stale.unlink(missing_ok=True)
    return zipfile.ZipFile(target)


def _rows(zipped, name):
    member = next((n for n in zipped.namelist() if n.lower() == name.lower()), None)
    if not member or zipped.getinfo(member).file_size > 250_000_000:
        return
    raw = zipped.read(member)
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('latin-1')  # CVM's older files are in ISO-8859-1
    yield from csv.DictReader(io.StringIO(text), delimiter=';')


def parse(zipped, year):
    """{ticker: {'cnpj', 'cvm', 'name'}} from one year's forms, each company's latest version winning."""
    latest, tickers = {}, {}
    for row in _rows(zipped, f'fca_cia_aberta_valor_mobiliario_{year}.csv'):
        code = _field(row, 'Codigo_Negociacao').upper()
        cnpj = _field(row, 'CNPJ_Companhia')
        if not code or not cnpj:
            continue
        version = (_field(row, 'Data_Referencia'), int(_field(row, 'Versao') or 0))
        seen = latest.get(code, ('', -1))
        # The latest form decides, so a code it marks as no longer traded drops out even if an older one listed it.
        # One form can list a code twice (an ended segment beside the open one): any open row keeps it.
        # An end on the very day trading began is a slip of the form (C&A), unless the listing ended too.
        ended = _field(row, 'Data_Fim_Negociacao')
        slip = ended and ended == _field(row, 'Data_Inicio_Negociacao') and not _field(row, 'Data_Fim_Listagem')
        open_row = None if ended and not slip else cnpj
        if version > seen:
            latest[code], tickers[code] = version, open_row
        elif version == seen and open_row:
            tickers[code] = open_row
    tickers = {code: cnpj for code, cnpj in tickers.items() if cnpj}
    companies, seen = {}, {}
    for row in _rows(zipped, f'fca_cia_aberta_geral_{year}.csv'):
        cnpj = _field(row, 'CNPJ_Companhia')
        version = (_field(row, 'Data_Referencia'), int(_field(row, 'Versao') or 0))
        if cnpj and version >= seen.get(cnpj, ('', -1)):
            seen[cnpj] = version
            companies[cnpj] = {'cvm': _field(row, 'Codigo_CVM').lstrip('0') or None, 'name': _field(row, 'Nome_Empresarial')}
    return {code: {'cnpj': cnpj, **companies.get(cnpj, {'cvm': None, 'name': ''})} for code, cnpj in tickers.items()}


def _year_index(year):
    with _lock:
        hit = _index.get(year)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    zipped = _download(year)
    found = parse(zipped, year) if zipped else {}
    with _lock:
        _index[year] = (time.monotonic() + 86400, found)
    return found


def identity(symbol, today=None):
    """{'cnpj', 'cvm', 'name'} for a B3 ticker, or None. This year's forms first, then last year's."""
    year = (today or date.today()).year
    for y in (year, year - 1):
        try:
            hit = _year_index(y).get(symbol.upper())
        except (requests.RequestException, ValueError, zipfile.BadZipFile, OSError):
            logger.info('cvm_registry year=%s outcome=unavailable', y)
            continue
        if hit:
            return hit
    return None
