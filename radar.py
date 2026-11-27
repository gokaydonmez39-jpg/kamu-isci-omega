"""Official public notice discovery. Candidates are not verified jobs."""
import argparse, concurrent.futures, datetime as dt, hashlib, io, json, re, sqlite3, unicodedata
from pathlib import Path
from urllib.parse import urlsplit, urljoin, urldefrag, unquote, parse_qs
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
DISCOVERY_HOSTS={'kariyeragaci.com','www.kariyeragaci.com'}
def allowed_discovery(url):
    try:
        p=urlsplit(url)
        return p.scheme=='https' and p.hostname in DISCOVERY_HOSTS and not p.username and not p.password and p.port in (None,443) and p.path.startswith('/kamu-isci-alimi/')
    except ValueError:return False
def iskur_pdf(url):
    p=urlsplit(url)
    return official(url) and p.hostname in ('www.iskur.gov.tr','iskur.gov.tr','media.iskur.gov.tr') and p.path.lower().endswith('.pdf') and ('/medya/' in p.path or p.hostname=='media.iskur.gov.tr')
def rg_pdf(url):
    p=urlsplit(url)
    return official(url) and p.hostname in ('www.resmigazete.gov.tr','resmigazete.gov.tr') and bool(re.fullmatch(r'/ilanlar/eskiilanlar/\d{4}/\d{2}/\d{8}-4-\d+\.pdf',p.path,re.I))
def rg_index(day,host='www.resmigazete.gov.tr'):
    return f'https://{host}/ilanlar/eskiilanlar/{day:%Y/%m/%Y%m%d}-4.htm'
def source_plan(sources,day):
    out=list(sources)
    for offset in (0,1):
        d=day-dt.timedelta(days=offset)
        out.append({'group':'rg_index','name':f'RG Çeşitli İlanlar {d.isoformat()}','url':rg_index(d)})
    return out
def fetch(url,discovery=False):
    with requests.Session() as s:
        s.trust_env=False
        for _ in range(5):
            if not (official(url) or (discovery and allowed_discovery(url))): raise ValueError('Allowed HTTPS only')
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
# Clear process/administrative notices, not genuine application adverts.
PROCESS=re.compile(r'\b(?:kesin sonuc\w*|nihai sonuc\w*|itiraz sonuc\w*|yerlestirme sonuc\w*|sonuc ilani|yedek alim\w*|yedek basvuru\w*|yedek aday\w*|sozlu sinav\w*|sinav duyuru\w*|mulakat duyuru\w*|mulakat durum\w*|adaylarin dikkatine|adaylari icin|adaylari listeleri|atamaya esas|evrak inceleme|tayin ilan\w*|naklen atama|personel atama|kimlik karti|kamu gorevlisi olup|aile sagligi calisani|gorevlendiri\w*|gorevlendirme|isci kiyafeti|basvuru rehberi|hizmet alim\w*)\b')
def classify(title,url):
    t=norm(title+' '+unquote(urlsplit(url).path).replace('-',' ').replace('_',' '))
    if NEG.search(t) or PROCESS.search(t) or re.search(r'\b(?:sozlu mulakat|mulakat sinav|sinava cagri|kura neticesi|kura sonucu\w*|yerlestirilen aday|basvuru evrak\w*)\b',t):return None
    if re.search(r'\b(?:alim kurasi|alimi kurasi|noter kurasi)\b',t) and not re.search(r'\bbasvuru\w*\b',t):return None
    years=[int(y) for y in re.findall(r'\b20[0-9]{2}\b',t)]
    if years and max(years)<dt.datetime.now(TZ).year and not iskur_pdf(url):return None
    if POS.search(t) or iskur_pdf(url):return 'INCELENECEK'
    return None
def public_candidate(url):
    p=urlsplit(url); path=unquote(p.path)
    # No unreviewed query parameters, email addresses, or long identifier strings in public feed.
    scanner=iskur_pdf(url) and bool(re.fullmatch(r'/medya/[a-zA-Z0-9]+/doc[0-9]{12,20}\.pdf',path,re.I))
    # Edirne's published UUID notice link is a public record identifier, not an applicant number.
    query_ok=not p.query or (p.hostname in ('edirne.bel.tr','www.edirne.bel.tr') and p.path.lower()=='/gundem/duyurudetay' and bool(re.fullmatch(r'duyuruid=[0-9a-fA-F-]{36}',p.query)))
    return official(url) and query_ok and '@' not in path and (scanner or not re.search(r'(?<!\d)\d{11,}(?!\d)',path))
def html_links(data,base,discovery=False):
    soup=BeautifulSoup(data,'html.parser');result={}
    for a in soup.find_all('a',href=True):
        u=urldefrag(urljoin(base,a['href']))[0]
        if u==base or not public_candidate(u):continue
        title=' '.join(a.stripped_strings) or a.get('title','') or urlsplit(u).path.rsplit('/',1)[-1]
        if discovery:
            if iskur_pdf(u):result[u]='ISKUR_PDF_REVIEW'
        elif classify(title,u):result[u]='INCELENECEK'
    return result
def page_links(data,base):
    """Only explicit same-archive numeric pagination links, never guessed form fields."""
    p=urlsplit(base)
    found=[]
    for a in BeautifulSoup(data,'html.parser').find_all('a',href=True):
        u=urldefrag(urljoin(base,a['href']))[0]; q=urlsplit(u)
        if q.hostname!=p.hostname or q.path.rstrip('/')!=p.path.rstrip('/') or not official(u) or u==base:continue
        params=parse_qs(q.query)
        if not params or not any(k.lower() in ('page','sayfa','s','p') for k in params):continue
        if any(len(v)!=1 for v in params.values()):continue
        prior=parse_qs(p.query)
        if any(k.lower() not in ('page','sayfa','s','p') and prior.get(k)!=v for k,v in params.items()):continue
        if any(not v[0].isdigit() or not 1<=int(v[0])<=5 for k,v in params.items() if k.lower() in ('page','sayfa','s','p')):continue
        if u not in found:found.append(u)
    return found[:2]
def rg_links(data,base):
    result={}
    expected=urlsplit(base).path.rsplit('/',1)[-1].replace('-4.htm','')
    for a in BeautifulSoup(data,'html.parser').find_all('a',href=True):
        u=urldefrag(urljoin(base,a['href']))[0]
        if rg_pdf(u) and urlsplit(u).path.rsplit('/',1)[-1].startswith(expected+'-4-'):result[u]='RG_PDF_REVIEW'
    return result
def inspect_source(source,limit,checked):
    result={'source':source,'state':'ERROR','links':{},'documents':[],'detail':''}
    try:
        discovery=source['group']=='discovery'
        rg=source['group']=='rg_index'
        try:
            url,data,ct=fetch(source['url'],discovery=discovery)
        except (requests.RequestException,ValueError):
            if not rg:raise
            url,data,ct=fetch(source['url'].replace('https://www.resmigazete.gov.tr/','https://resmigazete.gov.tr/',1))
            result['detail']='RG alternate official hostname used. '
        if data.startswith(b'%PDF') or 'application/pdf' in ct:raise ValueError('Expected HTML archive')
        if 'html' not in ct.lower() and b'<html' not in data[:2048].lower():raise ValueError('Not HTML')
        links=rg_links(data,url) if rg else html_links(data,url,discovery=discovery)
        extra_pages=0; page_errors=0
        if not rg and not discovery:
            for page in page_links(data,url):
                try:
                    page_url,raw,ct2=fetch(page);links.update(html_links(raw,page_url));extra_pages+=1
                except (requests.RequestException,ValueError):page_errors+=1
        result['links']=links;result['state']='PARTIAL'
        result['detail']+=f'Archive pages read: {1+extra_pages}; pagination errors: {page_errors}; identity/freshness/full coverage not certified.'
        if rg:
            result['detail']+=f' RG linked PDFs: {len(links)}; official index only, not full gazette.'
            limit=max(limit,24)
        if discovery:
            result['detail']='Third-party link discovery only; official PDF required. No deadline copied.'
            limit=max(limit,48 if source['name'].startswith('Kariyer Ağacı —') else 12)
        ordered=sorted(links,key=lambda u:(checked.get(u,''),not iskur_pdf(u)))
        for u in ordered[:limit]:
            doc={'url':u,'state':'ERROR','hash':None}
            try:
                final,raw,ct=fetch(u);doc['hash']=digest(raw)
                if raw.startswith(b'%PDF') or 'application/pdf' in ct:
                    reader=PdfReader(io.BytesIO(raw))
                    text=' '.join((p.extract_text() or '') for p in reader.pages)
                    doc['state']='REVIEW_TEXT' if len(text.strip())>=60 else 'REVIEW_IMAGE'
                    if rg and doc['state']=='REVIEW_TEXT':
                        t=norm(text)
                        if re.search(r'\b(?:surekli isci|gecici isci|daimi isci|4857|isci alimi)\b',t):
                            doc['state']='RG_WORKER_HINT'
                        else:doc['state']='RG_NO_WORKER_TEXT_HINT'
                else:doc['state']='REVIEW_HTML'
            except Exception:pass
            result['documents'].append(doc)
        if len(links)>limit:result['detail']+=f' {len(links)-limit} document(s) deferred.'
        if source['group']=='iskur':result['detail']+=' Dynamic filter not certified.'
    except Exception as e:
        result['detail']=type(e).__name__+(' HTTP '+str(e.response.status_code) if isinstance(e,requests.HTTPError) and e.response is not None else (': '+str(e)[:100] if isinstance(e,ValueError) else ''))
    return result
SCHEMA='''CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY,started TEXT,ended TEXT);
CREATE TABLE IF NOT EXISTS observations(run INTEGER,source TEXT,url TEXT,state TEXT,detail TEXT,seen TEXT,PRIMARY KEY(run,url));
CREATE TABLE IF NOT EXISTS candidates(url TEXT PRIMARY KEY,classification TEXT,first_seen TEXT,last_seen TEXT,document_hash TEXT,document_state TEXT);
CREATE TABLE IF NOT EXISTS candidate_changes(id INTEGER PRIMARY KEY,url TEXT,kind TEXT,hash TEXT,seen TEXT,UNIQUE(url,kind,hash));
CREATE TABLE IF NOT EXISTS run_targets(run INTEGER PRIMARY KEY,target INTEGER);
CREATE TABLE IF NOT EXISTS job_events(event_key TEXT PRIMARY KEY,job_id TEXT,kind TEXT,version TEXT,observed_at TEXT);
CREATE TABLE IF NOT EXISTS document_checks(url TEXT PRIMARY KEY,checked_at TEXT);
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
        db.execute('INSERT OR REPLACE INTO document_checks VALUES(?,?)',(d['url'],now))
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
        db.execute('INSERT INTO verified_jobs VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,version=excluded.version,reviewed_at=excluded.reviewed_at WHERE excluded.reviewed_at>=verified_jobs.reviewed_at',(j['id'],p,version,j['reviewed_at']))
    db.commit()
def status(j,day):
    if j.get('cancelled'):return 'IPTAL'
    if day>dt.date.fromisoformat(j['end']):return 'KAPALI'
    if day<dt.date.fromisoformat(j['start']):return 'PLANLI'
    if day==dt.date.fromisoformat(j['end']):return 'SON GUN - saat teyitsiz'
    return 'BELGEYE GORE BASVURU DONEMI - fiili saat/iptal kontrolu gerekli'
def job_events(db,day):
    """Persistent review-required events; NOT a notification delivery ledger."""
    now=dt.datetime.now(TZ)
    for jid,p,version in db.execute('SELECT id,payload,version FROM verified_jobs').fetchall():
        j=json.loads(p)
        start,end=dt.date.fromisoformat(j['start']),dt.date.fromisoformat(j['end'])
        if j.get('cancelled') or day>end:continue
        kinds=[]
        if day==start:kinds.append(('APPLICATION_DAY',j['start']))
        if day==end:kinds.append(('LAST_CALENDAR_DAY',j['end']))
        # Only explicitly verified timezone-aware closing time, not date-only guesses.
        if j.get('deadline_at') and j.get('deadline_verified') is True:
            try:
                deadline=dt.datetime.fromisoformat(j['deadline_at'])
                if deadline.tzinfo is not None and deadline.astimezone(TZ).date()==end and day>=start:
                    seconds=(deadline-now).total_seconds()
                    if 0<seconds<=72*3600:kinds.append(('WITHIN_72H',deadline.astimezone(TZ).isoformat()))
                    if 0<seconds<=24*3600:kinds.append(('WITHIN_24H',deadline.astimezone(TZ).isoformat()))
            except (ValueError,TypeError):pass
        for kind,period in kinds:
            key=digest((jid+'|'+kind+'|'+period).encode())
            db.execute('INSERT OR IGNORE INTO job_events VALUES(?,?,?,?,?)',(key,jid,kind,version,stamp()))
    db.commit()
def report(db,out,day):
    last=db.execute('SELECT id,started,ended FROM runs ORDER BY id DESC LIMIT 1').fetchone()
    rows=[] if not last else db.execute('SELECT source,url,state,detail,seen FROM observations WHERE run=? ORDER BY source',(last[0],)).fetchall()
    target_row=db.execute('SELECT target FROM run_targets WHERE run=?',(last[0],)).fetchone() if last else None
    target=target_row[0] if target_row else len(source_plan(json.loads((ROOT/'sources.json').read_text(encoding='utf8')),day))
    job_events(db,day)
    stats={}
    for row in rows:stats[row[2]]=stats.get(row[2],0)+1
    jobs=[]
    for (p,) in db.execute('SELECT payload FROM verified_jobs ORDER BY id'):
        j=json.loads(p);j['status']=status(j,day);jobs.append(j)
    keys=['url','classification','first_seen','last_seen','document_state','document_hash']
    active=[] if not last else db.execute('SELECT url,classification,first_seen,last_seen,document_state,document_hash FROM candidates WHERE last_seen>=? ORDER BY first_seen DESC,last_seen DESC',(last[1],)).fetchall()
    active=[r for r in active if (r[1] in ('ISKUR_PDF_REVIEW','RG_PDF_REVIEW') or classify('',r[0])) and r[4]!='RG_NO_WORKER_TEXT_HINT']
    active.sort(key=lambda r: (r[4]!='RG_WORKER_HINT',not iskur_pdf(r[0]),r[4] is None))
    candidates=[dict(zip(keys,r)) for r in active[:300]]
    active_urls={r[0] for r in active}
    events=[dict(zip(['url','kind','hash','seen'],r)) for r in db.execute('SELECT url,kind,hash,seen FROM candidate_changes ORDER BY id DESC LIMIT 500') if r[0] in active_urls][:100]
    data={'date':day.isoformat(),'generated_at':stamp(),'last_run':last,'source_results':stats,'source_target':target,'observations':[dict(zip(['source','url','state','detail','seen'],r)) for r in rows],'jobs':jobs,'candidates':candidates,'candidate_changes':events,'candidate_total_current':len(active),'candidate_export_limit':300,'historical_candidates':db.execute('SELECT COUNT(*) FROM candidates').fetchone()[0],'scan_complete':bool(last and last[2] and len(rows)==target),'job_events_review_required':[dict(zip(['event_key','job_id','kind','version','observed_at'],r)) for r in db.execute('SELECT event_key,job_id,kind,version,observed_at FROM job_events ORDER BY observed_at DESC LIMIT 100')],'warning':'Candidate discovery only; no complete coverage or automatic verification. Seed jobs require fresh official cancellation and deadline checks.'}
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
        sources=source_plan(json.loads(Path(a.sources).read_text(encoding='utf8')),dt.datetime.now(TZ).date());sources=sources[:a.max_sources] if a.max_sources>0 else sources
        run=db.execute('INSERT INTO runs(started) VALUES(?)',(stamp(),)).lastrowid
        db.execute('INSERT INTO run_targets VALUES(?,?)',(run,len(sources)));db.commit()
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,min(a.workers,6))) as pool:
            checked=dict(db.execute('SELECT url,checked_at FROM document_checks'))
            fs=[pool.submit(inspect_source,s,max(0,min(a.max_docs,10)),checked) for s in sources]
            for f in concurrent.futures.as_completed(fs):save(db,run,f.result())
        db.execute('UPDATE runs SET ended=? WHERE id=?',(stamp(),run));db.commit()
        print('Scan recorded:',run,'target:',len(sources))
    db.close()
if __name__=='__main__':main()
