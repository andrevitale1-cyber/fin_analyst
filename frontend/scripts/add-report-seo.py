"""Add search/social metadata to published report HTML. Safe to re-run."""
from pathlib import Path
from bs4 import BeautifulSoup

SITE = 'https://finanalyser.com.br'
REPORTS = Path(__file__).resolve().parents[1] / 'public' / 'published-reports'
NAMES = {'aapl': 'Apple', 'nvda': 'NVIDIA'}


def summary(text, limit=155):
    text = ' '.join(text.replace(' ,', ',').split())
    return text if len(text) <= limit else text[:limit].rsplit(' ', 1)[0].rstrip(',;:') + '…'


def apply(path):
    stem = path.stem
    en = stem.endswith('-en')
    base = stem.removesuffix('-en')
    ticker = base.split('-')[0]
    pt_url, en_url = f'{SITE}/published-reports/{base}.html', f'{SITE}/published-reports/{base}-en.html'
    soup = BeautifulSoup(path.read_text(encoding='utf-8'), 'html.parser')
    head = soup.head
    for tag in head.select('meta[name=description], meta[property^="og:"], meta[name^="twitter:"], link[rel=canonical], link[rel=alternate]'):
        tag.decompose()
    title = (f'{NAMES[ticker]} ({ticker.upper()}) stock analysis and investment thesis | FinAnalyser' if en
             else f'{NAMES[ticker]} ({ticker.upper()}): análise da ação e tese de investimento | FinAnalyser')
    head.title.string = title
    desc = summary(soup.select_one('#investment_thesis p').get_text(' ', strip=True))
    image = f'{SITE}/{"en" if en else "pt"}/opengraph-image'
    tags = [
        ('meta', {'name': 'description', 'content': desc}),
        ('link', {'rel': 'canonical', 'href': en_url if en else pt_url}),
        ('link', {'rel': 'alternate', 'hreflang': 'pt-BR', 'href': pt_url}),
        ('link', {'rel': 'alternate', 'hreflang': 'en', 'href': en_url}),
        ('link', {'rel': 'alternate', 'hreflang': 'x-default', 'href': pt_url}),
        ('meta', {'property': 'og:type', 'content': 'article'}),
        ('meta', {'property': 'og:site_name', 'content': 'FinAnalyser'}),
        ('meta', {'property': 'og:locale', 'content': 'en_US' if en else 'pt_BR'}),
        ('meta', {'property': 'og:title', 'content': title}),
        ('meta', {'property': 'og:description', 'content': desc}),
        ('meta', {'property': 'og:url', 'content': en_url if en else pt_url}),
        ('meta', {'property': 'og:image', 'content': image}),
        ('meta', {'name': 'twitter:card', 'content': 'summary_large_image'}),
    ]
    anchor = head.title
    for name, attrs in tags:
        tag = soup.new_tag(name, attrs=attrs)
        anchor.insert_after(tag)
        anchor = tag
    locale = 'en' if en else 'pt'
    back = soup.select_one('a.back-to-reports')
    if back:  # was the login-gated dashboard list
        back['href'] = f'/{locale}/relatorios'
    if not soup.select_one('a.report-cta'):
        cta = soup.new_tag('a', attrs={'class': 'back-to-reports report-cta', 'href': f'/{locale}/dashboard'})
        cta.string = 'Analyze any company free' if en else 'Analise qualquer empresa grátis'
        back.insert_after(cta)
    path.write_text(str(soup), encoding='utf-8')


if __name__ == '__main__':
    for path in sorted(REPORTS.glob('*.html')):
        apply(path)
        print('ok', path.name)
