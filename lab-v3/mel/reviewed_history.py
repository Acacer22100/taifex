"""Immutable reviewed official artifacts; research availability is never backdated."""
import gzip,hashlib,json,re
from datetime import date,datetime
from pathlib import Path

def read_snapshot(root,spec):
    sha=spec['sha256']
    if not re.fullmatch('[0-9a-f]{64}',sha):raise ValueError('invalid evidence checksum')
    # These reviewed artifacts are source inputs. data/ is replaced by each
    # canonical data writer and must not own concurrently published inputs.
    path=Path(root)/'config/reference-evidence'/f'{sha}.gz'
    blob=gzip.decompress(path.read_bytes())
    if hashlib.sha256(blob).hexdigest()!=sha:raise ValueError('reviewed official evidence changed')
    if spec.get('format')=='pdf' and not blob.startswith(b'%PDF-'):raise ValueError('not a reviewed PDF')
    return blob

def load(root,at):
    path=Path(root)/'config/reviewed-history.json'
    if not path.exists():return [],[]
    cutoff=datetime.fromisoformat(at)
    if cutoff.tzinfo is None:raise ValueError('timezone required')
    valid=[];errors=[]
    for spec in json.loads(path.read_text('utf8'))['sources']:
        try:
            observed=datetime.fromisoformat(spec['observed_at'])
            if observed.tzinfo is None:raise ValueError('evidence timezone required')
            if observed>cutoff:continue
            read_snapshot(root,spec)
            for key in ['closed_dates','open_dates']:
                dates=spec.get(key,[])
                if len(dates)!=len(set(dates)):raise ValueError('duplicate evidence dates')
                if any(date.fromisoformat(d).year!=spec['year'] for d in dates):raise ValueError('evidence year mismatch')
            if set(spec.get('closed_dates',[]))&set(spec.get('open_dates',[])):raise ValueError('conflicting evidence dates')
            valid.append(spec)
        except Exception as e:errors.append({'source':spec.get('id'),'error':str(e)})
    return valid,errors

def annual_calendars(sources):
    years={s['year'] for s in sources if s['kind']=='annual_calendar'};out={}
    for year in years:
        used=[s for s in sources if s['year']==year and s['kind'] in ['annual_calendar','calendar_supplement']]
        rows=[]
        for spec in used:
            for key,opened in [('closed_dates',False),('open_dates',True)]:
                for d in spec.get(key,[]):
                    rows.append({'Date':d,'label':'官方證據補行交易日' if opened else '官方證據非交易日','is_open':opened,
                        'notes':[spec['id']],'evidence_sha256':spec['sha256'],'historical_publication_verified':False})
        out[year]={'rows':rows,'sources':used}
    return out

def closure_rows(sources,year,market='TX'):
    rows={}
    for s in sources:
        if s['kind']!='special_closure' or s['year']!=year or market not in s.get('markets',['TX','MTX','TMF','TXO']):continue
        for d in s['closed_dates']:
            row=rows.setdefault(d,{'Date':d,'label':'官方臨時休市公告','is_open':False,'notes':[],
                'supporting_evidence_sha256':[],'historical_publication_verified':False})
            row['notes'].append(s['id']);row['supporting_evidence_sha256'].append(s['sha256'])
    return [rows[d] for d in sorted(rows)]
