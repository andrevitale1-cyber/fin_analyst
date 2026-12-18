"""Downloadable PDF of an earnings-call transcript, with each speaker's turn set apart."""
from html import escape
from io import BytesIO
import os
import re

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from call_analysis import transcript_for_model

ROLE = re.compile(
    r"(?i)^(?:analyst|ceo|cfo|coo|cto|president|chief|vice|vp|svp|evp|director|head|founder|chair|managing|senior|executive|"
    r"investor|corporate|treasurer|general counsel|diretor|presidente|gerente|analista|head de|vice-presidente)\b|,")
NAME = re.compile(r"^[A-ZÀ-Ý][\w'’.-]*(?:\s+(?:[A-ZÀ-Ý][\w'’.-]*|de|da|do|dos|das|van|von|der|di|del|la|le|bin)){0,4}$")
OPERATOR = re.compile(r"(?i)^(?:operator|operadora?|moderator|moderador[a]?)$")
PART = re.compile(r"^-{2,}\s*(.+?)\s*-{2,}$")
SENTENCES_PER_PARAGRAPH = 6
LOGO = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'brand-logo.png')


def _plain(text):
    # Built-in PDF fonts cover Latin-1 and the usual typographic marks; anything else would print as a box.
    text = str(text).translate(str.maketrans({'\u2011': '-', '\u2212': '-', '\u2192': '->', '\u00a0': ' '}))
    text = re.sub(r'Â(?=[\u00a0-\u00bf])', '', text)  # mojibake left by some archive pages ("Â·")
    return escape(text.encode('cp1252', 'replace').decode('cp1252'))


def turns(text):
    """Split a transcript into an intro and (speaker, role, paragraphs) turns; part markers become ('', part, [])."""
    lines = [line.strip() for line in transcript_for_model(text).splitlines() if line.strip()]
    intro, result, current = [], [], None
    i = 0
    while i < len(lines):
        line, nxt = lines[i], lines[i + 1] if i + 1 < len(lines) else ''
        part = PART.match(line)
        if part:
            result.append(('', part[1], []))
            current = None
            i += 1
            continue
        if OPERATOR.match(line):
            current = (line, '', [])
            result.append(current)
            i += 1
            continue
        if len(line) <= 45 and NAME.match(line) and nxt and len(nxt) <= 140 and ROLE.search(nxt) and not nxt.endswith(('.', '?', '!')):
            current = (line, nxt, [])
            result.append(current)
            i += 2
            continue
        if current is None:
            intro.append(line)
        else:
            current[2].append(line)
        i += 1
    shaped = []
    for speaker, role, said in result:
        paragraphs = [' '.join(said[k:k + SENTENCES_PER_PARAGRAPH]) for k in range(0, len(said), SENTENCES_PER_PARAGRAPH)]
        shaped.append((speaker, role, paragraphs))
    return intro, shaped


def generate_transcript_pdf(text, company, period, source='', url='', locale='pt'):
    en = locale == 'en'
    title = 'Earnings call transcript' if en else 'Transcrição da call de resultados'
    stream = BytesIO()
    doc = SimpleDocTemplate(stream, pagesize=A4, rightMargin=20*mm, leftMargin=20*mm, topMargin=22*mm, bottomMargin=22*mm,
                            title=f'{company} - {title} {period}', author='FinAnalyser')
    base = getSampleStyleSheet()
    body = ParagraphStyle('Body', fontName='Helvetica', fontSize=10, leading=15, textColor=colors.HexColor('#334155'),
                          spaceAfter=7, splitLongWords=True)
    styles = {
        'company': ParagraphStyle('Company', parent=base['Title'], alignment=0, fontSize=24, leading=29,
                                  textColor=colors.HexColor('#0f172a'), spaceAfter=6),
        'meta': ParagraphStyle('Meta', parent=body, textColor=colors.HexColor('#64748b'), fontSize=9, leading=13, spaceAfter=3),
        'speaker': ParagraphStyle('Speaker', parent=body, fontName='Helvetica-Bold', textColor=colors.HexColor('#0f172a'),
                                  spaceBefore=10, spaceAfter=1, keepWithNext=1),
        'role': ParagraphStyle('Role', parent=body, fontSize=8.5, leading=12, textColor=colors.HexColor('#0369a1'),
                               spaceAfter=5, keepWithNext=1),
        'part': ParagraphStyle('Part', parent=base['Heading2'], textColor=colors.HexColor('#0369a1'), fontSize=13,
                               leading=18, spaceBefore=16, spaceAfter=8),
        'body': body,
    }
    intro, spoken = turns(text)
    story = [Paragraph(_plain(company), styles['company']), Paragraph(_plain(f'{title} | {period}'), styles['meta'])]
    for line in intro[:6]:
        story.append(Paragraph(_plain(line), styles['meta']))
    if source or url:
        label = 'Source' if en else 'Fonte'
        story.append(Paragraph(_plain(f'{label}: {source}' + (f' ({url})' if url else '')), styles['meta']))
    story.append(Spacer(1, 6*mm))
    if not spoken:  # no speaker labels found: keep the text readable, paragraph by paragraph
        story.extend(Paragraph(_plain(line), body) for line in intro[6:])
    for speaker, role, paragraphs in spoken:
        if not speaker:
            story.append(Paragraph(_plain(role), styles['part']))
            continue
        story.append(Paragraph(_plain(speaker), styles['speaker']))
        if role:
            story.append(Paragraph(_plain(role), styles['role']))
        story.extend(Paragraph(_plain(paragraph), body) for paragraph in paragraphs)

    def decorate(canvas, document):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor('#64748b'))
        canvas.setFont('Helvetica', 8)
        if os.path.exists(LOGO):  # the site's logo beside its name, top left
            canvas.drawImage(LOGO, 20*mm, A4[1]-15.6*mm, width=5*mm, height=5*mm, mask='auto')
            canvas.drawString(26.5*mm, A4[1]-14*mm, 'FinAnalyser | finanalyser.com.br')
        else:
            canvas.drawString(20*mm, A4[1]-14*mm, 'FinAnalyser | finanalyser.com.br')
        canvas.drawRightString(A4[0]-20*mm, 12*mm, f'{"Page" if en else "Página"} {document.page}')
        canvas.restoreState()

    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return stream.getvalue()
