"""Idempotent catch-up scheduling and explicit publication postconditions (stdlib only)."""
from __future__ import annotations
import argparse,json,os
from datetime import datetime,timedelta
from .core import ROOT,TPE,Ledger,write_json,digest
from .calendar import Calendar

SLOTS=((6,20),(16,20),(18,20))


def aware(at):
    if at.tzinfo is None:raise ValueError('timezone required')
    return at.astimezone(TPE)


def latest_slot(at):
    for offset in range(8):
        d=at.date()-timedelta(days=offset)
        if d.weekday()>4:continue
        for h,m in reversed(SLOTS):
            tick=datetime(d.year,d.month,d.day,h,m,tzinfo=TPE)
            if tick<=at:return tick
    raise ValueError('no scheduling slot found')


def validate_public(data,base,cal):
    if not data or data.get('integrity',{}).get('integrity')!='ok':
        raise ValueError('public integrity missing or failed')
    found=[]
    for symbol in ['TAIEX','TAIEX_TR']:
        if data.get('latest',{}).get(symbol,{}).get('date','')<base:
            raise ValueError('latest official close is missing: '+symbol)
        for horizon in [1,5,20]:
            rows=[r for r in data.get('forecasts',[]) if r.get('symbol')==symbol
                  and r.get('horizon')==horizon and r.get('base_date')==base]
            if len(rows)!=1:raise ValueError(f'missing or duplicate formal forecast: {symbol} T{horizon} {base}')
            r=rows[0];issued=aware(datetime.fromisoformat(r['issued_at']))
            target=cal.advance(base,horizon)
            if r.get('target_date')!=target or issued>=datetime.fromisoformat(target+'T09:00:00+08:00'):
                raise ValueError('forecast target session already started or calendar mismatch')
            if r.get('research_type')!='true_forward':raise ValueError('not a true forward forecast')
            found.append(r['_id'])
    return found


def vix_healthy(data,base):
    import math
    v=(data or {}).get('taiwan_vix') or {}
    return (v.get('status')=='ready' and v.get('observation_date')==base
            and isinstance(v.get('value'),(int,float)) and math.isfinite(v['value']) and v['value']>0)


def plan(at,state,data,cal,force=False,vix_required=False,public_pending=False):
    at=aware(at);slot=latest_slot(at);key=slot.strftime('%Y-%m-%d:%H:%M')
    base=cal.expected_close_date(at)
    try:validate_public(data,base,cal);healthy=True
    except (ValueError,KeyError,TypeError):healthy=False
    completed=any(r.get('slot')==key for r in state.get('collections',[]))
    # A missed close research cycle is also caught up by an evening retry.
    research=cal.is_open(at.date()) and at.hour>=16 and base not in state.get('research_dates',[])
    vix_ok=not vix_required or vix_healthy(data,base)
    return {'version':1,'planned_at':at.isoformat(),'slot':key,'expected_base_date':base,
            'run':bool(force or not completed or not healthy or research or not vix_ok or public_pending),'research':research,
            'vix_required':vix_required,'vix_postconditions_passed_before_run':vix_ok,
            'vix_only':bool(not force and completed and healthy and not research and not vix_ok and not public_pending),
            'public_pending':public_pending,'public_only':bool(not force and completed and healthy and not research and vix_ok and public_pending),
            'forecast_postconditions_passed_before_run':healthy,'force':force,
            'schedule_guaranteed':False,'slots_taipei':['06:20','16:20','18:20']}


def finish(state,p,data,cal,at,research_success=False):
    at=aware(at);ids=validate_public(data,p['expected_base_date'],cal)
    if p.get('vix_required') and not vix_healthy(data,p['expected_base_date']):
        raise ValueError('official VIX missing or stale; retry on next scheduled check')
    generated=aware(datetime.fromisoformat(data['generated_at']))
    if generated<aware(datetime.fromisoformat(p['planned_at'])):
        raise ValueError('public output generated before this attempt')
    if generated>at+timedelta(minutes=1):raise ValueError('public output from future clock')
    out=dict(state);out['version']=1;out['last_success_at']=at.isoformat()
    prior=next((r for r in state.get('collections',[]) if r['slot']==p['slot']),{})
    rows=[r for r in state.get('collections',[]) if r['slot']!=p['slot']]
    rows.append({'slot':p['slot'],'completed_at':at.isoformat(),'base_date':p['expected_base_date'],
                 'first_publication_ready_at':prior.get('first_publication_ready_at') or prior.get('completed_at') or at.isoformat(),
                 'forecast_ids':ids,'public_generated_at':data['generated_at'],'ledger_head':data['integrity']['head']})
    out['collections']=rows[-42:]
    dates=set(state.get('research_dates',[]))
    if p['research'] and research_success:dates.add(p['expected_base_date'])
    out['research_dates']=sorted(dates)[-30:]
    return out


def read(path,default):
    return json.loads(path.read_text('utf8')) if path.exists() else default


def main():
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['plan','finish','public-check'])
    parser.add_argument('--event',default='schedule');parser.add_argument('--research-success',action='store_true')
    args=parser.parse_args();at=datetime.now(TPE)
    state=read(ROOT/'reports/scheduler-state.json',{});data=read(ROOT/'data/public.json',None)
    if args.command=='public-check':
        p=read(ROOT/'reports/scheduler-plan.json',{});archive=read(ROOT/'reports/intraday-collection.json',{})
        pending=archive.get('status')!='ready' or archive.get('base_date')!=p.get('expected_base_date')
        config=read(ROOT/'config/engineering.json',{})
        if config.get('full_audit_enabled'):
            audit=read(ROOT/'reports/intraday-full-audit.json',{})
            pending=pending or audit.get('status')!='ready' or audit.get('base_date')!=p.get('expected_base_date')
        if output:=os.environ.get('GITHUB_OUTPUT'):
            with open(output,'a',encoding='utf8') as handle:handle.write(f"pending={str(pending).lower()}\n")
        print(json.dumps({'pending':pending}));return
    checkpoint=read(ROOT/'reports/calendar-checkpoint.json',{})
    if args.command=='plan' and checkpoint.get('records') and data and digest(checkpoint['records'])==data.get('calendar_checkpoint_hash'):
        ledger=None;cal=Calendar(checkpoint['records'])
    else:ledger=Ledger();cal=Calendar(ledger.records('calendar'))
    if args.command=='plan':
        from .taiwan_vix import configuration,rights_reasons
        grant=configuration();vix_required=grant.get('enabled') is True and not rights_reasons(grant,at.isoformat())
        archive=read(ROOT/'reports/intraday-collection.json',{})
        pending=not archive or archive.get('status')!='ready' or archive.get('base_date')!=cal.expected_close_date(at)
        if read(ROOT/'config/engineering.json',{}).get('full_audit_enabled'):
            audit=read(ROOT/'reports/intraday-full-audit.json',{})
            pending=pending or audit.get('status')!='ready' or audit.get('base_date')!=cal.expected_close_date(at)
        p=plan(at,state,data,cal,force=args.event in ['push','workflow_dispatch'],vix_required=vix_required,public_pending=pending)
        write_json(ROOT/'reports/scheduler-plan.json',p)
        if output:=os.environ.get('GITHUB_OUTPUT'):
            with open(output,'a',encoding='utf8') as handle:
                handle.write(f"run={str(p['run']).lower()}\nresearch={str(p['research']).lower()}\nvix_only={str(p['vix_only']).lower()}\npublic_only={str(p['public_only']).lower()}\n")
        print(json.dumps(p));return
    p=read(ROOT/'reports/scheduler-plan.json',{})
    verified=ledger.verify()
    # Reporting may append metadata after the public snapshot. Verify its exact prefix,
    # rather than incorrectly demanding that publication include subsequent metadata.
    prefix=ledger.db.execute('SELECT chain_hash FROM events WHERE seq=?',
                             (data['integrity']['events'],)).fetchone()
    if verified['integrity']!='ok' or not prefix or prefix[0]!=data['integrity']['head']:
        raise ValueError('formal ledger and published public integrity differ')
    recorded={r['_id']:r for r in ledger.records('forecast')}
    for r in data['forecasts']:
        if recorded.get(r['_id'])!=r:raise ValueError('public forecast differs from immutable ledger')
    out=finish(state,p,data,cal,at,args.research_success)
    write_json(ROOT/'reports/scheduler-state.json',out)
    from .timing import latency_report
    write_json(ROOT/'reports/scheduler-latency.json',latency_report(out,at.isoformat()))
    print(json.dumps({'status':'verified','slot':p['slot'],'forecast_ids':out['collections'][-1]['forecast_ids']}))


if __name__=='__main__':main()
