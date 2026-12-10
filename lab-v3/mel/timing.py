"""Bounded recovery decisions and readiness latency; no claim of queue guarantees."""
from datetime import datetime,timedelta
from .core import TPE,now
from .scheduler import latest_slot,validate_public,vix_healthy,aware

def pending(report,base):
    return bool(report is not None and (report.get('status')!='ready' or report.get('base_date')!=base))

def recovery_decision(at,state,data,cal,active=False,last_request=None,intraday=None,audit=None,grace_minutes=10,dedup_minutes=20):
    at=aware(at);slot=latest_slot(at);key=slot.strftime('%Y-%m-%d:%H:%M');base=cal.expected_close_date(at)
    result={'request_allowed':False,'expected_slot':key,'expected_base_date':base,'reason':'healthy'}
    if not data or data.get('integrity',{}).get('integrity')!='ok':return dict(result,reason='integrity_stop')
    if active:return dict(result,reason='active_workflow')
    try:validate_public(data,base,cal);forecast_ok=True
    except (ValueError,KeyError,TypeError):forecast_ok=False
    completed=any(r.get('slot')==key for r in state.get('collections',[]))
    sources=pending(intraday,base) or pending(audit,base)
    if completed and forecast_ok and vix_healthy(data,base) and not sources:return result
    if at-slot<timedelta(minutes=grace_minutes):return dict(result,reason='slot_grace')
    if last_request and last_request.get('expected_slot')==key:
        try:
            age=at-aware(datetime.fromisoformat(last_request['requested_at']))
            if age<timedelta(minutes=dedup_minutes):return dict(result,reason='duplicate_request_window')
        except (ValueError,TypeError,KeyError):return dict(result,reason='invalid_previous_request_time')
    if completed and forecast_ok and vix_healthy(data,base) and sources:
        dates=[r.get('at') for r in [intraday,audit] if r and r.get('at')]
        try:last=max((aware(datetime.fromisoformat(s)) for s in dates),default=slot)
        except (ValueError,TypeError):return dict(result,reason='invalid_source_check_time')
        if at-last<timedelta(minutes=grace_minutes):return dict(result,reason='source_retry_grace')
        return dict(result,request_allowed=True,reason='public_backfill_pending')
    return dict(result,request_allowed=True,reason='scheduler_overdue')

def latency_report(state,at=None,target_minutes=20):
    rows=[]
    for r in state.get('collections',[]):
        try:
            slot=datetime.strptime(r['slot'],'%Y-%m-%d:%H:%M').replace(tzinfo=TPE)
            ready=aware(datetime.fromisoformat(r.get('first_publication_ready_at') or r['completed_at']))
            complete=aware(datetime.fromisoformat(r['completed_at']))
        except (KeyError,ValueError,TypeError):continue
        delay=max(0.,(ready-slot).total_seconds()/60)
        rows.append({'slot':r['slot'],'base_date':r.get('base_date'),'first_publication_ready_at':ready.isoformat(),
          'ready_delay_minutes':delay,'latest_completion_delay_minutes':max(0.,(complete-slot).total_seconds()/60),
          'within_readiness_target':delay<=target_minutes,'historical_ready_time_exact':'first_publication_ready_at' in r})
    return {'at':at or now(),'batches':rows[-42:],'target_ready_delay_minutes':target_minutes,'guaranteed_timing':False,
      'website_confirmation_at':None,'interpretation':'postconditions ready before Git push; Pages delivery and queue latency require separate HTTP confirmation'}
