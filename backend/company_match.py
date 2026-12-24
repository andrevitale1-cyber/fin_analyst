"""Whether a company label saved with an analysis or a report names the asset's ticker.

Analyses keep the company as the user typed it ("WEGE3", "WEG", "Petrobras", "Microsoft Corporation (MSFT)"), so the
ticker, its B3 root, a share class or a known company name all count. frontend/lib/reportMatch.ts does the same for reports."""
import re
import unicodedata

# Share classes of one company count as the same company.
CLASSES = {'GOOG': 'GOOGL', 'BRKA': 'BRKB', 'FOX': 'FOXA', 'NWS': 'NWSA'}

# Company names as analyses save them, by a ticker of the company (any class of a B3 company stands for all of them).
NAMES = {
    'MICROSOFT': 'MSFT', 'APPLE': 'AAPL', 'NVIDIA': 'NVDA', 'ALPHABET': 'GOOGL', 'GOOGLE': 'GOOGL', 'AMAZON': 'AMZN',
    'AMAZONCOM': 'AMZN', 'META': 'META', 'METAPLATFORMS': 'META', 'TESLA': 'TSLA', 'MICRON': 'MU', 'MICRONTECHNOLOGY': 'MU',
    'SERVICENOW': 'NOW', 'ADVANCEDMICRODEVICES': 'AMD', 'BROADCOM': 'AVGO', 'COCACOLA': 'KO', 'BERKSHIREHATHAWAY': 'BRKB',
    'JPMORGAN': 'JPM', 'JPMORGANCHASE': 'JPM', 'JOHNSONJOHNSON': 'JNJ', 'ELILILLY': 'LLY', 'WALMART': 'WMT', 'VISA': 'V',
    'MASTERCARD': 'MA', 'COSTCO': 'COST', 'ORACLE': 'ORCL', 'EXXONMOBIL': 'XOM', 'CHEVRON': 'CVX', 'ABBVIE': 'ABBV',
    'BANKOFAMERICA': 'BAC', 'CATERPILLAR': 'CAT', 'LAMRESEARCH': 'LRCX', 'NIKE': 'NKE', 'NETFLIX': 'NFLX',
    'PETROBRAS': 'PETR4', 'PETROLEOBRASILEIRO': 'PETR4', 'VALE': 'VALE3', 'ITAU': 'ITUB4', 'ITAUUNIBANCO': 'ITUB4',
    'BRADESCO': 'BBDC4', 'BANCOBRADESCO': 'BBDC4', 'BANCODOBRASIL': 'BBAS3', 'AMBEV': 'ABEV3', 'WEG': 'WEGE3',
    'SANTANDER': 'SANB11', 'SANTANDERBRASIL': 'SANB11', 'ELETROBRAS': 'ELET3', 'SUZANO': 'SUZB3', 'GERDAU': 'GGBR4',
    'BTGPACTUAL': 'BPAC11', 'LOCALIZA': 'RENT3', 'EMBRAER': 'EMBR3', 'ITAUSA': 'ITSA4', 'RAIADROGASIL': 'RADL3',
    'TAESA': 'TAEE11', 'SABESP': 'SBSP3', 'TIMBRASIL': 'TIMS3', 'TIM': 'TIMS3', 'TELEFONICABRASIL': 'VIVT3', 'VIVO': 'VIVT3',
    'BBSEGURIDADE': 'BBSE3', 'ENGIE': 'EGIE3', 'ENGIEBRASIL': 'EGIE3', 'VIVARA': 'VIVA3',
}

# Legal endings that names carry or drop: "Apple Inc.", "WEG S.A.", "Microsoft Corporation".
ENDINGS = re.compile(r'(INCORPORATED|INC|CORPORATION|CORP|COMPANY|CO|HOLDINGS|HOLDING|GROUP|PLC|LTD|LIMITED|SA|NV|AG|ON|PN|UNT|NM)$')


def _key(value):
    plain = unicodedata.normalize('NFD', value).encode('ascii', 'ignore').decode()
    return re.sub(r'[^A-Z0-9]', '', plain.upper())


def _root(ticker):
    """"PETR4" and "PETR3" are one company; ".SA" goes. B3 roots keep a mark, so "VALE3" and a foreign "VALE" stay apart."""
    plain = _key(re.sub(r'\.SA$', '', ticker.strip(), flags=re.I))
    b3 = re.fullmatch(r'([A-Z]{4}|B3SA)\d{1,2}', plain)
    return f'B3:{b3.group(1)}' if b3 else CLASSES.get(plain, plain)


def _name_root(name):
    plain = _key(name.replace('&', ' '))
    for _ in range(4):  # look the name up before each ending is cut, so "Costco" or "Visa" is not cut to another word
        if plain in NAMES:
            return _root(NAMES[plain])
        shorter = ENDINGS.sub('', plain)
        if shorter == plain or len(shorter) < 2:
            return None
        plain = shorter
    return None


def same_company(label, symbol):
    if not isinstance(label, str) or not label.strip():
        return False
    target = _root(symbol)
    bracket = re.search(r'\(([A-Za-z0-9.\-]{1,12})\)', label)
    if bracket and _root(bracket.group(1)) == target:
        return True
    return _root(label) == target or _name_root(re.sub(r'\(.*?\)', '', label)) == target
