"""Reading CVM's open-data CSV files.

CVM writes its DFP and ITR files in ISO-8859-1, not UTF-8. Read as UTF-8, every accented letter became a replacement
character, so "Patrimônio Líquido" or "Empréstimos e Financiamentos" no longer matched the account names they were
looked up by, and "Sócios Não Controladores" lost the "NAO" that told it apart from the parent company's share of
earnings. Each line is read as UTF-8 when it is valid UTF-8 and as ISO-8859-1 otherwise, so a file in either works."""
import csv


def _lines(stream):
    first = True
    for raw in stream:
        try:
            line = raw.decode('utf-8')
        except UnicodeDecodeError:
            line = raw.decode('latin-1')
        if first:
            line, first = line.lstrip('\ufeff'), False
        yield line


def dict_rows(stream):
    """csv.DictReader over a binary stream of one of CVM's ';'-separated files."""
    return csv.DictReader(_lines(stream), delimiter=';')
