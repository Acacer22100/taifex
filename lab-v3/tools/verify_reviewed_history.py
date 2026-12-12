"""Offline reviewed-calendar replay against a restored read-only canonical ledger."""
import argparse,json,sqlite3,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mel.core import ROOT,now
from mel.reviewed_history import load,annual_calendars,closure_rows
from mel.institution_audit import calendar_check
from mel.historical_rules import planned_calendar_audit,settlement_reform_2008
from mel.historical_costs import boundary_audit
from mel.index_sampling_history import audit as sampling_audit
from mel.market_interruption_history import audit as interruption_audit
from mel.sampling_transition_history import audit as transition_audit
from mel.settlement_rounding_history import audit as rounding_audit

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ledger',type=Path,required=True,help='Already restored SQLite ledger; opened mode=ro')
    parser.add_argument('--output',type=Path,required=True,help='Separate verification JSON; cannot be the ledger')
    args=parser.parse_args()
    if args.output.resolve()==args.ledger.resolve():raise ValueError('output must not overwrite ledger')
    db=sqlite3.connect(args.ledger.resolve().as_uri()+'?mode=ro',uri=True)
    sources,errors=load(ROOT,now())
    if errors:raise ValueError(errors)
    datasets={};settlement_datasets={}
    for identity,payload in db.execute("SELECT id,payload FROM events WHERE kind='dataset' ORDER BY seq"):
        d=json.loads(payload);d['_id']=identity
        if d['source'].startswith('calendar_audit_'):datasets[int(d['source'].rsplit('_',1)[1])]=d['rows']
        if d['source'] in ['future_final_history','option_final_history']:settlement_datasets[d['source']]=d
    datasets.update({y:d['rows'] for y,d in annual_calendars(sources).items()})
    dates={p:set() for p in ['TAIEX','TX','MTX','TMF']}
    for (payload,) in db.execute("SELECT payload FROM events WHERE kind='price' AND key LIKE 'TAIEX:%'"):
        dates['TAIEX'].add(json.loads(payload)['date'])
    native_contract_dates={};months={}
    for identity,payload in db.execute("SELECT id,payload FROM events WHERE kind='futures_history_month' ORDER BY seq"):
        d=json.loads(payload);months[(d['product'],d['year'],d['month'])]=(identity,d)
    for identity,d in months.values():
        if d['product'] in dates:dates[d['product']].update(r['date'] for r in d['rows'] if r['session']=='一般' and (r.get('volume') or 0)>0)
        for r in d['rows']:
            if r['session']=='一般' and (r.get('volume') or 0)>0:native_contract_dates.setdefault((d['product'],r['contract']),set()).add(r['date'])
    results=[]
    for year,rows in sorted(datasets.items()):
        for product,actual in dates.items():
            if not any(d.startswith(str(year)) for d in actual):continue
            before=calendar_check(year,rows,actual)
            after=calendar_check(year,rows+closure_rows(sources,year,product),actual)
            results.append({'product':product,'year':year,'before':before,'after':after})
    out={'at':now(),'ledger_events':db.execute('SELECT COUNT(*) FROM events').fetchone()[0],
        'source_count':len(sources),'results':results,'formal_ledger_read_only':True,'full_historical_audit_passed':False}
    out['planned_calendar_audit']=planned_calendar_audit(sources,dates)
    out['settlement_reform_2008']=settlement_reform_2008(sources,settlement_datasets,dates,native_contract_dates)
    out['historical_cost_boundary']=boundary_audit(sources,months)
    out['index_sampling_history']=sampling_audit(sources,settlement_datasets,native_contract_dates)
    out['market_interruption_history']=interruption_audit(sources)
    out['sampling_transition_history']=transition_audit(sources,settlement_datasets,native_contract_dates)
    out['settlement_rounding_history']=rounding_audit(sources)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'source_count':len(sources),'comparisons':len(results),'matched':sum(r['after']['status']=='observed_date_range_matches' for r in results),'full_historical_audit_passed':False}))

if __name__=='__main__':main()
