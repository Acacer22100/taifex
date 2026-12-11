"""Read-only, offline verification of the pinned seven-engineering delivery.

Restores a disposable SQLite copy; never calls issue(), build(), collectors or
the broker. Run from lab-v3 with the saved ledger partitions and public JSON.
"""
import argparse,json,math,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from mel.core import Ledger,digest
from mel.full_audit import compare_day,source_keys,current_archives

def record(row):
    value=json.loads(row['payload']);value.update(_id=row['id'],_recorded_at=row['created_at']);return value

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--archives',type=Path,default=ROOT/'data/ledger-parts')
    ap.add_argument('--public',type=Path,default=ROOT/'data/public.json');ap.add_argument('--prior-public',type=Path)
    args=ap.parse_args();checkpoint=json.loads((ROOT/'docs/seven-baseline-checkpoint.json').read_text('utf8'))
    d=json.loads(args.public.read_text('utf8'))
    with tempfile.TemporaryDirectory(prefix='mel-seven-readonly-') as tmp:
        db=Ledger(Path(tmp)/'verify.sqlite');db.restore_archives(args.archives);integrity=db.verify()
        assert integrity['integrity']=='ok'
        prefix=db.db.execute('SELECT chain_hash FROM events WHERE seq=?',(checkpoint['event_count'],)).fetchone()
        assert prefix and prefix[0]==checkpoint['head'],'baseline ledger prefix changed'
        forecasts={r['_id']:r for r in db.records('forecast')}
        assert all(digest(forecasts[r['id']])==r['canonical_record_sha256'] for r in checkpoint['forecast_records'])
        prefix=db.db.execute('SELECT chain_hash FROM events WHERE seq=?',(d['integrity']['events'],)).fetchone()
        assert prefix and prefix[0]==d['integrity']['head']
        assert len(d['forecasts'])==6 and len({r['_id'] for r in d['forecasts']})==6
        assert all(r==forecasts[r['_id']] for r in d['forecasts']) and d['live_trading'] is False
        before={}
        for row in db.db.execute("SELECT * FROM events WHERE kind='intraday_archive' AND seq<=? ORDER BY seq",(checkpoint['event_count'],)):
            r=record(row);before[(r['family'],r['trade_date'])]=r
        after=current_archives(db);dates=sorted({d for family,d in before});counts={'before_series':0,'after_series':0,'before_review':0,'after_review':0,'volume_differences':0}
        for date in dates:
            old=[r for (family,d),r in before.items() if d==date]
            new=[]
            for r in old:
                candidate=after[(r['family'],date)] if r['family']=='futures' else r
                assert candidate['raw_sha256']==r['raw_sha256'],'paired replay source bytes changed'
                new.append(candidate)
            ds=[db.latest_record('dataset',k) for k in source_keys(date)];assert all(ds),'dated audit source missing'
            official=[dict(r,source_record_id=s['_id']) for s in ds[:4] for r in s['rows']]
            for name,archives in [('before',old),('after',new)]:
                ticks=[dict(s,family=r['family'],trade_date=date) for r in archives for s in r['summary']]
                rows=compare_day(ticks,official,ds[4]['rows'],date)
                counts[name+'_series']+=len(rows);counts[name+'_review']+=sum(r['review_required'] for r in rows)
                if name=='after':counts['volume_differences']+=sum(r['volume_status'] not in ['matched','matched_after_block_exclusion','official_zero_regular_volume'] for r in rows)
        assert len(dates)==31 and counts=={'before_series':204805,'after_series':204805,'before_review':99,'after_review':11,'volume_differences':0},counts
        errors=[]
        for r in d['options']['chain']:
            s=r.get('observed_rate_scenario',{})
            if not s.get('iv'):continue
            f=s['forward'];k=r['strike'];v=s['iv']*math.sqrt(s['t_years']);a=(math.log(f/k)+.5*v*v)/v;b=a-v
            N=lambda x:.5*math.erfc(-x/math.sqrt(2))
            price=s['discount_factor']*(f*N(a)-k*N(b)) if r['kind']=='C' else s['discount_factor']*(k*N(-b)-f*N(-a))
            errors.append(abs(price-(r['bid']+r['ask'])/2))
        assert errors and max(errors)<1e-5
        curves={(x['date'],x['contract'],x['session']):x for x in d['surface_research']['curves']};tail_errors=[];tail_count=0;minimum_probability=1.
        for row in d['tail_scenarios']['slices']:
            if row['status']!='hypothetical_scenarios_validated':continue
            c=curves[(row['date'],row['contract'],row['session'])]
            for s in row['scenarios']:
                x=s['support'];p=s['probabilities'];minimum_probability=min(minimum_probability,min(p))
                assert min(p)>=-1e-10 and min(x)>=-1e-10 and abs(sum(p)-1)<1e-10
                assert abs(sum(a*b for a,b in zip(x,p))-row['forward'])<1e-5
                tail_errors.extend(abs(row['discount_factor']*sum(max(a-k,0)*b for a,b in zip(x,p))-price) for k,price in zip(c['strikes'],c['fitted_calls']))
                tail_count+=1
        assert tail_errors and max(tail_errors)<1e-5
        out={'integrity':integrity,'baseline_prefix_verified':True,'unchanged_original_forecasts':len(checkpoint['forecast_records']),
          'formal_forecasts':len(forecasts),'paired_days':len(dates),'paired_replay':counts,'rate_iv_rows':len(errors),
          'independent_black76_max_error':max(errors),'tail_scenarios':tail_count,'tail_node_max_error':max(tail_errors),
          'tail_minimum_probability':minimum_probability,'probability_roundoff_tolerance':1e-10,'browser_visual_verified':False,'live_trading':False}
        if args.prior_public:
            previous=json.loads(args.prior_public.read_text('utf8'));keys=['date','contract','session','strike','kind']
            prior={tuple(r.get(k) for k in keys):r for r in previous['options']['chain']};n=0
            for r in d['options']['chain']:
                old=prior.get(tuple(r.get(k) for k in keys))
                if old and all(old.get(k)==r.get(k) for k in ['bid','ask','volume','close']):
                    assert all(old.get(k)==r.get(k) for k in ['iv','greeks','forward_scenario']);n+=1
            assert previous['guard_hashes']==d['guard_hashes'] and previous['champion']==d['champion']
            out['same_input_zero_rate_rows_unchanged']=n
        db.db.close();print(json.dumps(out,ensure_ascii=False))

if __name__=='__main__':main()
