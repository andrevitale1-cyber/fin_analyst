"""Snapshot chosen saved analyses (historico rows) into data/public-analyses.json for public SEO pages.

Usage:
  DATABASE_URL=... python scripts/export-public-analyses.py 329 330 ...   # read rows from Postgres
  python scripts/export-public-analyses.py --rows rows.json               # rows already exported (same columns)
Re-running replaces entries with the same id and keeps the others.
"""
import json
import os
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / 'data' / 'public-analyses.json'
QUERY = '''SELECT h.id, h.empresa, h.ano, h.trimestre, h.data_criacao, h.resultado_json, d.source_title, d.source_url
           FROM historico h LEFT JOIN analysis_documents d ON d.analysis_id = h.id WHERE h.id = ANY(%s)'''
# Display names for tickers; add one when exporting a new company.
NAMES = {
    'DELL': 'Dell Technologies', 'MDT': 'Medtronic', 'ADI': 'Analog Devices', 'DLTR': 'Dollar Tree',
    'DE': 'Deere & Company', 'LI': 'Li Auto', 'VEEV': 'Veeva Systems', 'VIVA3': 'Vivara',
}


def clean_quarterly(text):
    # Drop the "period confirmation" note and score line; drop the market-reaction block when it has no price table.
    text = re.sub(r'(?m)^\*\*(?:Period confirmation|Confirmação do período):\*\*.*\n*', '', text)
    text = re.sub(r'(?m)^(?:AI Quarter Score|Nota da IA para o trimestre):.*$', '', text)
    market = re.search(r'\*\*(?:Market reaction|Reação do mercado):\*\*\n(.*?)(?=\*\*(?:AI Conclusion|Conclusão da IA):\*\*|\Z)', text, re.S)
    if market and '|' not in market.group(1):
        text = text.replace(market.group(0), '')
    return text.strip()


def clean_call(text):
    # Same trimming the dashboard applies (backend/call_analysis.py: without_key_moments).
    text = re.sub(r"(?im)^[ \t]*(?:Saved|Salv[ao]|Salvei)\b[^\n]*\]\((?:sandbox:)?/(?:workspace|mnt)/[^)]*\)[^\n]*\n*", "", text)
    return re.split(r"(?im)^[ \t]*(?:#{1,6}[ \t]+)?(?:\*\*)?5\.[ \t]+(?:Key moments|Momentos principais)\b", text, maxsplit=1)[0].strip()


def entry(row):
    result = json.loads(row['resultado_json']) if isinstance(row['resultado_json'], str) else row['resultado_json']
    meta, data = result.get('metadata', {}), result.get('data', {})
    is_call = meta.get('tipo') == 'Earnings Call'
    text = clean_call(result.get('analise_completa', '')) if is_call else clean_quarterly(data.get('tese_investimento', ''))
    locale = meta.get('locale') or ('en' if re.search(r'\b(the|and|revenue)\b', text[:2000]) else 'pt')
    ticker = row['empresa'].strip().upper()
    if ticker not in NAMES:
        sys.exit(f'Add a display name for {ticker} to NAMES')
    quarter, year = row['trimestre'].strip().upper()[0], str(row['ano']).strip()
    slug = f"{ticker.lower()}-{'q' + quarter if locale == 'en' else quarter + 't'}-{year}"
    scores = None if is_call else {k: data.get(k) for k in ('nota_geral', 'receita_nota', 'lucro_nota', 'divida_nota', 'rentabilidade_nota')}
    source = {'title': row['source_title'], 'url': row['source_url']} if (row.get('source_url') or '').startswith('https://') else None
    assert text, f"empty analysis text for id {row['id']}"
    return {'id': row['id'], 'kind': 'call' if is_call else 'quarterly', 'ticker': ticker, 'name': NAMES[ticker],
            'quarter': int(quarter), 'year': int(year), 'locale': locale, 'slug': slug,
            'analyzed_at': str(row['data_criacao'])[:10], 'scores': scores, 'source': source, 'text': text}


def main():
    if sys.argv[1:2] == ['--rows']:
        rows = json.load(open(sys.argv[2]))
    else:
        import psycopg2
        import psycopg2.extras
        conn = psycopg2.connect(os.environ['DATABASE_URL'].split('?schema=')[0])
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(QUERY, ([int(i) for i in sys.argv[1:]],))
            rows = cur.fetchall()
    current = {e['id']: e for e in (json.loads(OUT.read_text()) if OUT.exists() else [])}
    for row in rows:
        current[row['id']] = entry(row)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(sorted(current.values(), key=lambda e: -e['id']), ensure_ascii=False, indent=1) + '\n')
    print(f'{len(rows)} exported, {len(current)} total → {OUT}')


if __name__ == '__main__':
    main()
