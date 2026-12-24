"""Official SEC documents (public) of the listed companies: earnings releases as text, and the numbers of each 10-Q/10-K."""
import json,re,io,os,sys,tarfile,threading,time,urllib.request,urllib.error,gzip
from concurrent.futures import ThreadPoolExecutor
from lxml import html,etree
UA={'User-Agent':'FinAnalyser contact@finanalyser.com.br','Accept-Encoding':'gzip'}
SINCE='2024-07-10'; lock=threading.Lock(); nxt=[0.]
def get(u,tries=5):
    for i in range(tries):
        with lock:
            w=max(0,nxt[0]-time.time()); nxt[0]=max(nxt[0],time.time())+.125
        time.sleep(w)
        try:
            with urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=90) as r:
                b=r.read(); return gzip.decompress(b) if r.headers.get('Content-Encoding')=='gzip' else b
        except urllib.error.HTTPError as e:
            if e.code==404: return None
            err=e
        except Exception as e: err=e
        time.sleep(3*(i+1))
    print('FALHOU',u,err,flush=True); return None
def text(b):
    try: t=html.fromstring(b)
    except Exception: return b.decode('utf8','ignore')
    for x in t.xpath('//script|//style|//comment()'):
        if x.getparent() is not None: x.drop_tree()
    for tr in reversed(t.xpath('//tr')):
        cells=[re.sub(r'\s+',' ',td.text_content()).strip() for td in tr.xpath('./td|./th')]
        row=' | '.join(c for c in cells if c)
        row=re.sub(r'\| ([)%]+)(?= \||$)',r'\1',re.sub(r'([$(]) \| ',r'\1',row))
        tail=tr.tail; tr.clear(); p=etree.SubElement(tr,'td'); p.text='\n'+row; tr.tail=tail
    for x in t.xpath('//p|//div|//br|//li|//h1|//h2|//h3|//h4|//table'): x.tail='\n'+(x.tail or '')
    return re.sub(r'\n\s*\n+','\n',re.sub(r'[ \t\xa0]+',' ',t.text_content())).strip()
tick={v['ticker']:v['cik_str'] for v in json.loads(get('https://www.sec.gov/files/company_tickers.json')).values()}
EXTRA={'TECH':[842023],'XOM':[34088],'SYY':[96021]}
SY=json.load(open('symbols.json')); os.makedirs('saida',exist_ok=True)
def add(tf,name,b):
    with lock: i=tarfile.TarInfo(name); i.size=len(b); tf.addfile(i,io.BytesIO(b))
R=tarfile.open('saida/releases.tar','w'); X=tarfile.open('saida/xbrl.tar','w'); META={}
AX=re.compile(r'StatementBusinessSegmentsAxis|ProductOrServiceAxis|StatementGeographicalAxis|ConsolidationItemsAxis|SubsegmentsAxis|LegalEntityAxis')
def instance(b,period):
    ns='{http://www.xbrl.org/2003/instance}'; root=etree.fromstring(b,etree.XMLParser(huge_tree=True,recover=True)); C={}
    for c in root.iter(ns+'context'):
        dims=[(m.get('dimension'),(m.text or '').strip()) for m in c.iter('{http://xbrl.org/2006/xbrldi}explicitMember')]
        if len(list(c.iter('{http://xbrl.org/2006/xbrldi}typedMember'))) or len(dims)>2 or any(not AX.search(a) for a,_ in dims): continue
        g=lambda n:next((x.text.strip() for x in c.iter(ns+n)),None)
        C[c.get('id')]=(g('startDate'),g('endDate') or g('instant'),dims)
    out=set()
    for e in root:
        c=C.get(e.get('contextRef')) if isinstance(e.tag,str) else None
        if not c or not e.text or not e.get('unitRef'): continue
        v=e.text.strip()
        if not re.fullmatch(r'-?[\d.]+(E-?\d+)?',v): continue
        q=etree.QName(e.tag); p=[k for k,u in root.nsmap.items() if u==q.namespace]
        out.add('\t'.join([(p[0] or '') +':'+q.localname,c[0] or '',c[1] or '',';'.join(f"{a.split(':')[-1]}={m}" for a,m in c[2]),v,e.get('unitRef')]))
    return '\n'.join(sorted(out)).encode()
def one(s):
    ciks=[c for c in [tick.get(s.replace('.','-'))]+EXTRA.get(s,[]) if c]; M=META[s]={'ciks':ciks,'rel':[],'per':[]}
    for c in ciks:
        b=get(f'https://data.sec.gov/submissions/CIK{c:010d}.json')
        if not b: continue
        d=json.loads(b); M.update(name=d['name'],sic=d['sicDescription'],fye=d['fiscalYearEnd']); L=[d['filings']['recent']]
        for f in d['filings']['files']:
            if f['filingTo']>=SINCE:
                b=get('https://data.sec.gov/submissions/'+f['name']); b and L.append(json.loads(b))
        for r in L:
            for form,items,date,per,acc,doc in zip(r['form'],r['items'],r['filingDate'],r['reportDate'],r['accessionNumber'],r['primaryDocument']):
                if date<SINCE: continue
                a=acc.replace('-',''); base=f'https://www.sec.gov/Archives/edgar/data/{c}/{a}/'
                if form in('8-K','8-K/A') and '2.02' in items:
                    ix=get(base+acc+'-index.htm')
                    if not ix: continue
                    for tr in html.fromstring(ix).xpath('//table[@class="tableFile"]//tr[td]'):
                        td=[x.text_content().strip() for x in tr.xpath('./td')]
                        if len(td)>3 and td[3].upper().startswith('EX-99') and re.search(r'\.(htm|html|txt)$',td[2].split(' ')[0]):
                            n=td[2].split(' ')[0]; b=get(base+n)
                            if b and len(b)<60e6: add(R,f'{s}/{date}_{td[3]}_{n}.txt',(base+n+'\n'+text(b)).encode()); M['rel'].append([date,per,td[3],base+n])
                elif form in('10-Q','10-K','10-Q/A','10-K/A','10-KT','10-QT'):
                    M['per'].append([form,date,per,base+doc])
                    b=get(base+re.sub(r'\.htm$','_htm.xml',doc))
                    if b: add(X,f'{s}/{per}_{form.replace("/","")}_{acc}.tsv',instance(b,per))
def safe(s):
    try: one(s)
    except Exception as e: print('ERRO',s,repr(e),flush=True)
if len(sys.argv)>1: SY=sys.argv[1:]
with ThreadPoolExecutor(12) as ex:
    for i,_ in enumerate(ex.map(safe,SY)): i%20==0 and print(i,time.strftime('%X'),flush=True)
add(R,'meta.json',json.dumps(META).encode()); R.close(); X.close()
print(sum(len(m['rel']) for m in META.values()),sum(len(m['per']) for m in META.values()))
