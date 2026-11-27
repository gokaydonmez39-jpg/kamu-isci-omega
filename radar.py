"""Official public notice discovery. Candidates are not verified jobs."""
import argparse, concurrent.futures, datetime as dt, hashlib, io, json, re, sqlite3, unicodedata
from pathlib import Path
from urllib.parse import urlsplit, urljoin, urldefrag, unquote
from zoneinfo import ZoneInfo
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parent
TZ=ZoneInfo('Europe/Istanbul')
MAX_BYTES=12*1024*1024

def stamp(): return dt.datetime.now(TZ).isoformat(timespec='seconds')
def digest(x): return hashlib.sha256(x).hexdigest()
def norm(s):
    s=unicodedata.normalize('NFKD',s.lower().replace('ı','i'))
    return ' '.join(''.join(c for c in s if not unicodedata.combining(c)).split())
def official(url):
    try:
        p=urlsplit(url); h=(p.hostname or '').lower()
        return p.scheme=='https' and not p.username and not p.password and p.port in (None,443) and any(h.endswith('.'+x) or h==x for x in ('gov.tr','bel.tr','edu.tr'))
    except ValueError:return False
def fetch(url):
    with requests.Session() as s:
        s.trust_env=False
        for _ in range(5):
            if not official(url): raise ValueError('Official HTTPS only')
            with s.get(url,timeout=(6,12),stream=True,allow_redirects=False,headers={'User-Agent':'KamuIsciRadar/1.0 (public notices; read-only)'}) as r:
                if r.is_redirect:
                    url=urljoin(url,r.headers['Location']);continue
                r.raise_for_status();out=bytearray()
                for chunk in r.iter_content(65536):
                    out.extend(chunk)
                    if len(out)>MAX_BYTES:raise ValueError('Size limit')
                return url,bytes(out),r.headers.get('Content-Type','')
        raise ValueError('Redirect limit')
POS=re.compile(r'\b(?:isci|personel|eleman|operator|temizlik gorevlisi)\b.{0,65}\b(?:alim|alin|istihdam|ilan|basvuru)\w*|\b(?:alim|alin|istihdam|ilan|basvuru)\w*\b.{0,65}\b(?:isci|personel)\b')
NEG=re.compile(r'kura sonuc|sinav sonuc|sinavina katil|hak kazanan|yedek aday|evrak teslim|belge teslim|goreve basla|yer degisik|gorevde yuksel|unvan degis|ihale|\btyp\b|\biup\b|memur alim|sozlesmeli personel|sahte ilan|nihai liste|aday list|kazananlar|atama sonuc|mulakat sonuc|sinav takvim|basari siralam|basvuru sonuc|kura list')
def classify(title,url):
    t=norm(title+' '+unquote(urlsplit(url).path).replace('-',' ').replace('_',' '))
    if NEG.search(t):return None
    if POS.search(t) or (urlsplit(url).hostname in ('www.iskur.gov.tr','iskur.gov.tr') and '/medya/' in url and urlsplit(url).path.lower().endswith('.pdf')):return 'INCELENECEK'
    return None
def public_candidate(url):
    p=urlsplit(url); path=unquote(p.path)
    # No unreviewed query parameters, email addresses, or long identifier strings in public feed.
    return official(url) and not p.query and not re.search(r'@|(?<!\d)\d{11,}(?!\d)',path)
def html_links(data,base):
    soup=BeautifulSoup(data,'html.parser');result={}
    for a in soup.find_all('a',href=True):
        u=urldefrag(urljoin(base,a['href']))[0]
        if u==base or not public_candidate(u):continue
        title=' '.join(a.stripped_strings) or a.get('title','') or urlsplit(u).path.rsplit('/',1)[-1]
        if classify(title,u):result[u]='INCELENECEK'
    return result
def inspect_source(source,limit):
    result={'source':source,'state':'ERROR','links':{},'documents':[],'detail':''}
    try:
        url,data,ct=fetch(source['url'])
        if data.startswith(b'%PDF') or 'application/pdf' in ct:raise ValueError('Expected HTML archive')
        if 'html' not in ct.lower() and b'<html' not in data[:2048].lower():raise ValueError('Not HTML')
        links=html_links(data,url);result['links']=links;result['state']='PARTIAL'
        result['detail']='First page only; identity, freshness, pagination and filters not certified.'
        for u in list(links)[:limit]:
            doc={'url':u,'state':'ERROR','hash':None}
            try:
                final,raw,ct=fetch(u);doc['hash']=digest(raw)
                if raw.startswith(b'%PDF') or 'application/pdf' in ct:
                    reader=PdfReader(io.BytesIO(raw))
                    text=' '.join((p.extract_text() or '') for p in reader.pages)
                    doc['state']='REVIEW_TEXT' if len(text.strip())>=60 else 'REVIEW_IMAGE'
                else:doc['state']='REVIEW_HTML'
            except Exception:pass
            result['documents'].append(doc)
        if len(links)>limit:result['detail']+=f' {len(links)-limit} document(s) deferred.'
        if source['group']=='iskur':result['detail']+=' Dynamic filter not certified.'
    except Exception as e:
        result['detail']=type(e).__name__+(' HTTP '+str(e.response.status_code) if isinstance(e,requests.HTTPError) and e.response is not None else '')
    return result
SCHEMA='''CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY,started TEXT,ended TEXT);
CREATE TABLE IF NOT EXISTS observations(run INTEGER,source TEXT,url TEXT,state TEXT,detail TEXT,seen TEXT,PRIMARY KEY(run,url));
CREATE TABLE IF NOT EXISTS candidates(url TEXT PRIMARY KEY,classification TEXT,first_seen TEXT,last_seen TEXT,document_hash TEXT,document_state TEXT);
CREATE TABLE IF NOT EXISTS candidate_changes(id INTEGER PRIMARY KEY,url TEXT,kind TEXT,hash TEXT,seen TEXT,UNIQUE(url,kind,hash));
CREATE TABLE IF NOT EXISTS verified_jobs(id TEXT PRIMARY KEY,payload TEXT,version TEXT,reviewed_at TEXT);
CREATE TABLE IF NOT EXISTS job_revisions(id TEXT,version TEXT,payload TEXT,reviewed_at TEXT,PRIMARY KEY(id,version));'''
def connect(path):
    db=sqlite3.connect(path);db.executescript(SCHEMA);return db
def save(db,run,result):
    s=result['source'];now=stamp()
    db.execute('INSERT OR REPLACE INTO observations VALUES(?,?,?,?,?,?)',(run,s['name'],s['url'],result['state'],result['detail'],now))
    for u,k in result['links'].items():
        db.execute('''INSERT INTO candidates(url,classification,first_seen,last_seen) VALUES(?,?,?,?) ON CONFLICT(url) DO UPDATE SET classification=excluded.classification,last_seen=excluded.last_seen''',(u,k,now,now))
    for d in result['documents']:
        old=db.execute('SELECT document_hash FROM candidates WHERE url=?',(d['url'],)).fetchone()
        if d['hash'] and (not old or old[0]!=d['hash']):db.execute('INSERT OR IGNORE INTO candidate_changes(url,kind,hash,seen) VALUES(?,?,?,?)',(d['url'],'DOCUMENT_OBSERVED',d['hash'],now))
        db.execute('UPDATE candidates SET document_hash=COALESCE(?,document_hash),document_state=? WHERE url=?',(d['hash'],d['state'],d['url']))
    db.commit()
def import_jobs(db,path):
    rows=json.loads(Path(path).read_text(encoding='utf8'))
    for j in rows:
        for key in ['id','employer','role','province','district','count','start','end','method','conditions','source','reviewed_at']:
            if key not in j:raise ValueError('Missing field: '+key)
        if not official(j['source']) or type(j['count'])!=int or j['count']<1:raise ValueError('Invalid source or count')
        if dt.date.fromisoformat(j['start'])>dt.date.fromisoformat(j['end']):raise ValueError('Invalid date order')
        version=digest(json.dumps({k:v for k,v in j.items() if k!='reviewed_at'},sort_keys=True,ensure_ascii=False).encode())
        p=json.dumps(j,ensure_ascii=False)
        db.execute('INSERT OR IGNORE INTO job_revisions VALUES(?,?,?,?)',(j['id'],version,p,j['reviewed_at']))
        db.execute('INSERT INTO verified_jobs VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,version=excluded.version,reviewed_at=excluded.reviewed_at',(j['id'],p,version,j['reviewed_at']))
    db.commit()
def status(j,day):
    if j.get('cancelled'):return 'IPTAL'
    if day>dt.date.fromisoformat(j['end']):return 'KAPALI'
    if day<dt.date.fromisoformat(j['start']):return 'PLANLI'
    if day==dt.date.fromisoformat(j['end']):return 'SON GUN - saat teyitsiz'
    return 'BELGEYE GORE BASVURU DONEMI - fiili saat/iptal kontrolu gerekli'
def report(db,out,day):
    last=db.execute('SELECT id,started,ended FROM runs ORDER BY id DESC LIMIT 1').fetchone()
    rows=[] if not last else db.execute('SELECT source,url,state,detail,seen FROM observations WHERE run=? ORDER BY source',(last[0],)).fetchall()
    stats={}
    for row in rows:stats[row[2]]=stats.get(row[2],0)+1
    jobs=[]
    for (p,) in db.execute('SELECT payload FROM verified_jobs ORDER BY id'):
        j=json.loads(p);j['status']=status(j,day);jobs.append(j)
    keys=['url','classification','first_seen','last_seen','document_state','document_hash']
    candidates=[dict(zip(keys,r)) for r in db.execute('SELECT url,classification,first_seen,last_seen,document_state,document_hash FROM candidates ORDER BY first_seen DESC,last_seen DESC LIMIT 200')]
    events=[dict(zip(['url','kind','hash','seen'],r)) for r in db.execute('SELECT url,kind,hash,seen FROM candidate_changes ORDER BY id DESC LIMIT 100')]
    data={'date':day.isoformat(),'generated_at':stamp(),'last_run':last,'source_results':stats,'source_target':len(json.loads((ROOT/'sources.json').read_text(encoding='utf8'))),'observations':[dict(zip(['source','url','state','detail','seen'],r)) for r in rows],'jobs':jobs,'candidates':candidates,'candidate_changes':events,'scan_complete':bool(last and last[2]),'warning':'Candidate discovery only; no complete coverage or automatic verification. Seed jobs require fresh official cancellation and deadline checks.'}
    Path(out).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'output':str(out),'reviewed_jobs':len(jobs),'candidate_count':len(candidates),'source_results':stats},ensure_ascii=False))
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--db',default=str(ROOT/'radar.sqlite'));sub=ap.add_subparsers(dest='command',required=True)
    i=sub.add_parser('import-reviewed');i.add_argument('file')
    s=sub.add_parser('scan');s.add_argument('--sources',default=str(ROOT/'sources.json'));s.add_argument('--workers',type=int,default=6);s.add_argument('--max-docs',type=int,default=1);s.add_argument('--max-sources',type=int,default=0)
    r=sub.add_parser('report');r.add_argument('--out',default=str(ROOT/'current.json'));r.add_argument('--date',default=dt.datetime.now(TZ).date().isoformat())
    a=ap.parse_args();db=connect(a.db)
    if a.command=='import-reviewed':import_jobs(db,a.file)
    elif a.command=='report':report(db,a.out,dt.date.fromisoformat(a.date))
    else:
        sources=json.loads(Path(a.sources).read_text(encoding='utf8'));sources=sources[:a.max_sources] if a.max_sources>0 else sources
        run=db.execute('INSERT INTO runs(started) VALUES(?)',(stamp(),)).lastrowid;db.commit()
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,min(a.workers,6))) as pool:
            fs=[pool.submit(inspect_source,s,max(0,min(a.max_docs,10))) for s in sources]
            for f in concurrent.futures.as_completed(fs):save(db,run,f.result())
        db.execute('UPDATE runs SET ended=? WHERE id=?',(stamp(),run));db.commit()
        print('Scan recorded:',run,'target:',len(sources))
    db.close()
if __name__=='__main__':main()
