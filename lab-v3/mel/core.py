from __future__ import annotations
import hashlib, json, sqlite3, gzip, os, zipfile, re
from datetime import datetime, timezone, timedelta
from pathlib import Path

TPE=timezone(timedelta(hours=8))
ROOT=Path(__file__).resolve().parents[1]

def now(): return datetime.now(TPE).isoformat(timespec='microseconds')
def canonical(obj): return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def digest(obj): return hashlib.sha256(canonical(obj).encode()).hexdigest()
def write_json(path,obj):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp'); tmp.write_text(canonical(obj),encoding='utf-8'); os.replace(tmp,path)
def num(x):
    try:
        v=float(str(x).replace(',','').replace('%',''))
        return v if __import__('math').isfinite(v) else None
    except (ValueError,TypeError): return None
def day(s):
    s=str(s).strip().replace('/','-')
    if '-' in s:
        a=s.split('-'); y=int(a[0]); return f'{y+1911 if y<1911 else y:04d}-{int(a[1]):02d}-{int(a[2]):02d}'
    y=int(s[:-4]); return f'{y+1911 if y<1911 else y:04d}-{s[-4:-2]}-{s[-2:]}'

def archive_raw():
    directory=ROOT/'data/raw-archives';directory.mkdir(exist_ok=True)
    manifest=directory/'manifest.json';meta=json.loads(manifest.read_text('utf8')) if manifest.exists() else {'files':{}}
    raw=ROOT/'data/raw';raw.mkdir(exist_ok=True)
    # On clean scheduled checkouts, restore original bytes from durable archives.
    if not any(raw.iterdir()):
        for archive in sorted(directory.glob('*.zip')):
            with zipfile.ZipFile(archive) as z:
                for name in z.namelist():
                    if not re.fullmatch(r'[0-9a-f]{64}\.gz',name):raise ValueError('unsafe raw archive path')
                    b=z.read(name)
                    if hashlib.sha256(gzip.decompress(b)).hexdigest()!=name[:-3]:raise ValueError('raw snapshot checksum mismatch')
                    (raw/name).write_bytes(b)
    fresh=[p for p in raw.glob('*.gz') if p.name not in meta['files']]
    if fresh:
        name=datetime.now(TPE).strftime('%Y%m%d')+'.zip'
        with zipfile.ZipFile(directory/name,'a',compression=zipfile.ZIP_STORED) as z:
            for p in fresh:z.write(p,p.name);meta['files'][p.name]=name
        write_json(manifest,meta)
    return {'files':len(meta['files']),'archives':len(list(directory.glob('*.zip')))}

class Ledger:
    def __init__(self,path=None):
        self.path=Path(path or ROOT/'data/lab.sqlite'); self.path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.path,timeout=30); self.db.row_factory=sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL'); self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE,
          kind TEXT NOT NULL, key TEXT NOT NULL, created_at TEXT NOT NULL, payload TEXT NOT NULL,
          previous_hash TEXT NOT NULL, chain_hash TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS event_lookup ON events(kind,key);
        CREATE TRIGGER IF NOT EXISTS immutable_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'append-only'); END;
        CREATE TRIGGER IF NOT EXISTS immutable_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'append-only'); END;
        ''')
        if not self.db.execute('SELECT 1 FROM events LIMIT 1').fetchone() and self.path==ROOT/'data/lab.sqlite':
            self.restore_archives(ROOT/'data/ledger-parts')
    def append(self,kind,key,payload):
        identity=digest([kind,key,payload]); body=canonical(payload)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            old=self.db.execute('SELECT id FROM events WHERE id=?',(identity,)).fetchone()
            if old:return identity
            prev=self.db.execute('SELECT chain_hash FROM events ORDER BY seq DESC LIMIT 1').fetchone()
            prev=prev[0] if prev else '0'*64; at=now(); chain=digest([identity,kind,key,at,body,prev])
            self.db.execute('INSERT INTO events(id,kind,key,created_at,payload,previous_hash,chain_hash) VALUES(?,?,?,?,?,?,?)',(identity,kind,key,at,body,prev,chain))
        return identity
    def records(self,kind):
        return [dict(json.loads(r['payload']),_id=r['id'],_recorded_at=r['created_at']) for r in self.db.execute('SELECT * FROM events WHERE kind=? ORDER BY seq',(kind,))]
    def has_key(self,kind,key):return self.db.execute('SELECT 1 FROM events WHERE kind=? AND key=?',(kind,key)).fetchone() is not None
    def verify(self):
        prev='0'*64; count=0
        for r in self.db.execute('SELECT * FROM events ORDER BY seq'):
            assert r['previous_hash']==prev
            assert r['id']==digest([r['kind'],r['key'],json.loads(r['payload'])])
            assert r['chain_hash']==digest([r['id'],r['kind'],r['key'],r['created_at'],r['payload'],prev])
            prev=r['chain_hash'];count+=1
        assert self.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        return {'events':count,'head':prev,'integrity':'ok','tamper_resistance':'local hash chain; privileged operators can rewrite; external checkpoint recommended'}
    def backup(self,path):
        dest=sqlite3.connect(path)
        with dest:self.db.backup(dest)
        dest.close()
    def export_archives(self,directory,max_bytes=8_000_000):
        directory=Path(directory);directory.mkdir(parents=True,exist_ok=True);chunks=[];buf=[];size=0;start=0
        def save():
            if not buf:return
            path=directory/f'part-{start:010d}.jsonl.gz';b=gzip.compress(b''.join(buf),mtime=0)
            if not path.exists() or path.read_bytes()!=b:path.write_bytes(b)
            chunks.append({'file':path.name,'bytes':len(b),'sha256':hashlib.sha256(b).hexdigest()})
        for row in self.db.execute('SELECT * FROM events ORDER BY seq'):
            b=(canonical(dict(row))+'\n').encode('utf8')
            if buf and size+len(b)>max_bytes:save();buf=[];size=0
            if not buf:start=row['seq']
            buf.append(b);size+=len(b)
        save();write_json(directory/'manifest.json',{'parts':chunks,'head':self.verify()['head']});return chunks
    def restore_archives(self,directory):
        directory=Path(directory);manifest=directory/'manifest.json'
        if not manifest.exists():return
        meta=json.loads(manifest.read_text('utf8'))
        for part in meta['parts']:
            b=(directory/part['file']).read_bytes()
            if hashlib.sha256(b).hexdigest()!=part['sha256']:raise ValueError('archive checksum mismatch')
            with self.db:
                for line in gzip.decompress(b).splitlines():
                    r=json.loads(line)
                    self.db.execute('INSERT INTO events(seq,id,kind,key,created_at,payload,previous_hash,chain_hash) VALUES(?,?,?,?,?,?,?,?)',tuple(r[k] for k in ['seq','id','kind','key','created_at','payload','previous_hash','chain_hash']))
        if self.verify()['head']!=meta['head']:raise ValueError('archive head mismatch')

class Fetcher:
    def __init__(self,ledger,max_requests=300):self.ledger=ledger;self.count=0;self.max_requests=max_requests
    def get(self,url,key,cache=False,json_data=True,method='GET',body=None,max_attempts=3,encoding=None):
        import requests,time
        cachekey=url if method=='GET' else canonical([url,body])
        cachefile=ROOT/'data/cache'/f'{hashlib.sha256(cachekey.encode()).hexdigest()}.json'
        if cache and cachefile.exists():return json.loads(cachefile.read_text('utf8'))
        if self.count>=self.max_requests:raise RuntimeError('request budget exhausted')
        error=None
        for attempt in range(max(1,min(3,max_attempts))):
            try:
                if self.count>=self.max_requests:raise RuntimeError('request budget exhausted')
                self.count+=1
                r=requests.request(method,url,json=body,timeout=(10,35),headers={'User-Agent':'MarketEvolutionLab/3.1 public-data research; limited requests'})
                r.raise_for_status(); b=r.content
                if encoding:r.encoding=encoding
                if len(b)>30_000_000:raise ValueError('response size exceeds 30MB')
                value=r.json() if json_data else r.text
                sha=hashlib.sha256(b).hexdigest(); raw=ROOT/'data/raw'/f'{sha}.gz';raw.parent.mkdir(parents=True,exist_ok=True)
                if not raw.exists():raw.write_bytes(gzip.compress(b,mtime=0))
                self.ledger.append('snapshot',key,{'source':key,'url':url,'method':method,'request_body':body,'retrieved_at':now(),'sha256':sha,'bytes':len(b),'path':str(raw.relative_to(ROOT)).replace('\\','/'),'publication_time':None,'status':'ok'})
                if cache:write_json(cachefile,value)
                return value
            except Exception as e:error=str(e);time.sleep(attempt+1)
        self.ledger.append('source_failure',key,{'source':key,'at':now(),'error':error,'url':url})
        raise RuntimeError(f'{key}: {error}')
