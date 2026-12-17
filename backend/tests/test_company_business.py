import company_business


def test_business_section_skips_the_table_of_contents():
    text = ('Table of contents\nItem 1. Business 3\nItem 1A. Risk Factors 12\n'
            'PART I\nItem 1. Business\n' + 'Microsoft develops software and cloud services. ' * 40 +
            '\nItem 1A. Risk Factors\nRisks here.')
    section = company_business.business_section(company_business._text_of(text))
    assert section.startswith('Microsoft develops') and 'Risks here' not in section


def test_html_becomes_plain_text():
    assert company_business._text_of('<p>A&amp;B</p><script>x()</script><div>C</div>') == 'A&B\n C'


def test_clean_drops_markdown_citations_and_short_answers():
    long = 'A empresa faz motores elétricos (motores, geradores) e tintas. ' * 3
    assert company_business._clean('**' + long + '** [weg.net](https://ri.weg.net/x)') == long.strip()
    assert company_business._clean('curto') is None


def test_description_writes_once_in_the_background(monkeypatch):
    started = []
    monkeypatch.setattr(company_business, '_memory', {})
    monkeypatch.setattr(company_business, '_running', set())
    monkeypatch.setattr(company_business, '_today', {'day': None, 'count': 0})
    monkeypatch.setattr(company_business, '_stored', lambda symbol, lang: None)
    monkeypatch.setattr(company_business.threading, 'Thread', lambda target, args, **k: type('T', (), {'start': lambda self: started.append(args)})())
    assert company_business.description('WEGE3', 'pt', 'WEG') == (None, True)
    assert company_business.description('WEGE3', 'pt', 'WEG') == (None, True)  # already being written
    assert len(started) == 1
    saved, ready = [], []
    monkeypatch.setattr(company_business, 'generate', lambda symbol, lang, name: {'text': 'x' * 130, 'source': {'name': 'n', 'url': None}})
    monkeypatch.setattr(company_business, '_save', lambda symbol, lang, found: saved.append(symbol))
    company_business._work('WEGE3', 'pt', 'WEG', ready.append)
    assert saved == ['WEGE3'] and ready == ['WEGE3']
    assert company_business.description('WEGE3', 'pt', 'WEG')[0]['text'] == 'x' * 130


def test_unknown_companies_and_the_limits_start_nothing(monkeypatch):
    started = []
    monkeypatch.setattr(company_business, '_memory', {})
    monkeypatch.setattr(company_business, '_running', set())
    monkeypatch.setattr(company_business, '_stored', lambda symbol, lang: None)
    monkeypatch.setattr(company_business.threading, 'Thread', lambda target, args, **k: type('T', (), {'start': lambda self: started.append(args)})())
    assert company_business.description('ZZZZ3', 'pt', 'ZZZZ3', known=False) == (None, False)
    monkeypatch.setattr(company_business, '_today', {'day': None, 'count': 0})
    monkeypatch.setattr(company_business, 'MAX_RUNNING', 1)
    assert company_business.description('WEGE3', 'pt', 'WEG') == (None, True)
    assert company_business.description('PETR4', 'pt', 'Petrobras') == (None, False)  # one at a time
    company_business._running.clear()
    monkeypatch.setattr(company_business, 'DAILY_LIMIT', 1)
    assert company_business.description('VALE3', 'pt', 'Vale') == (None, False)  # the day's limit is used up
    assert len(started) == 1
