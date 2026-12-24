import asyncio
import io

from pypdf import PdfReader

import asset_page
from transcript_pdf import generate_transcript_pdf, turns

SAMPLE = """Micron Technology, Inc. (MU)
NASDAQ: MU Â· Real-Time Price Â· USD
859.81
+58.02 (7.24%)
At close:
Dec 17, 2026, 4:00 PM EST
Earnings Call: Q1 2027
Dec 17, 2026
Download Transcript
Summary
The site's own summary.
Satya Kumar
Corporate VP of Investor Relations, Micron Technology
Fiscal first quarter 2027 post-earnings analyst call.
We can now open the call up for Q&A.
Operator
Your first question comes from the line of Timothy Arcuri from UBS.
Timothy Arcuri
Analyst, UBS
Why would CapEx be just a smidge less this year?
Mark Murphy
CFO, Micron Technology
I would say it's just timing in the first half.

--- Post-earnings analyst call ---

Operator
Welcome back."""


def test_turns_split_speakers_roles_and_parts_without_the_site_header():
    intro, spoken = turns(SAMPLE)
    assert intro == ['Micron Technology, Inc. (MU)', 'Earnings Call: Q1 2027', 'Dec 17, 2026']
    assert [(s, r) for s, r, _ in spoken] == [
        ('Satya Kumar', 'Corporate VP of Investor Relations, Micron Technology'), ('Operator', ''),
        ('Timothy Arcuri', 'Analyst, UBS'), ('Mark Murphy', 'CFO, Micron Technology'),
        ('', 'Post-earnings analyst call'), ('Operator', '')]
    assert spoken[0][2] == ['Fiscal first quarter 2027 post-earnings analyst call. We can now open the call up for Q&A.']


def test_pdf_holds_the_transcript_and_its_source():
    pdf = generate_transcript_pdf(SAMPLE, 'MU', '1T2027', 'Earnings Call Transcript', 'https://stockanalysis.com/stocks/mu/transcripts/1/')
    text = ' '.join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
    assert 'Transcrição da call de resultados' in text and 'Mark Murphy' in text and 'just timing in the first half' in text
    assert 'stockanalysis.com' in text and '859.81' not in text and "site's own summary" not in text


def test_text_without_speaker_labels_and_odd_characters_still_prints():
    pdf = generate_transcript_pdf('Teleconferência 3T26\nBoa tarde a todos → começamos. 日本\nSegunda linha.', 'WEGE3', '3T2026', locale='pt')
    text = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    assert 'Boa tarde a todos' in text and 'Segunda linha.' in text


def test_transcript_route_returns_a_pdf_when_asked(monkeypatch):
    monkeypatch.setattr(asset_page, 'stored_transcript', lambda user, symbol, period: (SAMPLE, 'Earnings Call Transcript', 'https://stockanalysis.com/x/'))
    pdf = asyncio.run(asset_page.transcript('MU', 2027, 1, format='pdf', locale='en', user='u'))
    assert pdf.media_type == 'application/pdf' and pdf.body.startswith(b'%PDF')
    assert 'MU-1T27-transcript.pdf' in pdf.headers['content-disposition']
    txt = asyncio.run(asset_page.transcript('MU', 2027, 1, format='txt', locale='pt', user='u'))
    assert txt.body.decode().startswith('Earnings Call Transcript')


def test_pdf_header_carries_the_site_logo():
    pdf = generate_transcript_pdf(SAMPLE, 'MU', '1T2027')
    assert PdfReader(io.BytesIO(pdf)).pages[0].images, 'the logo should be drawn beside the site name'
