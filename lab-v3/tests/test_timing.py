"""Scheduler recovery decisions use isolated clocks and synthetic publications."""
from datetime import datetime
from mel.calendar import Calendar
from mel.timing import recovery_decision,latency_report

def fixture():
    cal=Calendar([{'year':2026,'data':{'stat':'OK','data':[['2026-12-25','holiday']]}},{'year':2027,'data':{'stat':'OK','data':[['2027-01-01','holiday']]}}])
    data={'integrity':{'integrity':'ok'},'latest':{s:{'date':'2026-12-10'} for s in ['TAIEX','TAIEX_TR']},
      'forecasts':[{'_id':s+str(h),'symbol':s,'horizon':h,'base_date':'2026-12-10','target_date':cal.advance('2026-12-10',h),
        'issued_at':'2026-12-10T16:25:00+08:00','research_type':'true_forward'} for s in ['TAIEX','TAIEX_TR'] for h in [1,5,20]],
      'taiwan_vix':{'status':'ready','observation_date':'2026-12-10','value':40.6}}
    return cal,data

def test_recovery_grace_dedup_and_active_job_prevent_duplicate_writes():
    cal,data=fixture();at=datetime.fromisoformat('2026-12-10T16:31:00+08:00')
    args=(at,{},data,cal)
    assert recovery_decision(*args)['request_allowed']
    assert not recovery_decision(datetime.fromisoformat('2026-12-10T16:29:59+08:00'),{},data,cal)['request_allowed']
    assert not recovery_decision(*args,active=True)['request_allowed']
    old={'expected_slot':'2026-12-10:16:20','requested_at':'2026-12-10T16:25:00+08:00'}
    assert recovery_decision(*args,last_request=old)['reason']=='duplicate_request_window'

def test_source_pending_retries_use_last_observation_and_integrity_failure_stops_writes():
    cal,data=fixture();at=datetime.fromisoformat('2026-12-10T16:55:00+08:00')
    state={'collections':[{'slot':'2026-12-10:16:20'}],'research_dates':['2026-12-10']}
    pending={'base_date':'2026-12-10','status':'backfill_pending','at':'2026-12-10T16:50:00+08:00'}
    assert recovery_decision(at,state,data,cal,intraday=pending)['reason']=='source_retry_grace'
    pending['at']='2026-12-10T16:40:00+08:00'
    assert recovery_decision(at,state,data,cal,intraday=pending)['reason']=='public_backfill_pending'
    data['integrity']['integrity']='failed'
    assert recovery_decision(at,state,data,cal,intraday=pending)['reason']=='integrity_stop'

def test_latency_measures_first_publication_instead_of_later_refresh():
    state={'collections':[{'slot':'2026-12-10:16:20','completed_at':'2026-12-10T17:00:00+08:00','first_publication_ready_at':'2026-12-10T16:28:00+08:00'}]}
    r=latency_report(state,'2026-12-10T17:01:00+08:00')
    assert r['batches'][0]['ready_delay_minutes']==8
    assert not r['guaranteed_timing']
