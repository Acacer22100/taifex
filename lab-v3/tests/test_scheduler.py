"""Scheduler tests use isolated timestamps and fixture forecasts, never market data."""
from datetime import datetime
import pytest
from mel.calendar import Calendar
from mel.scheduler import plan, validate_public, finish


def cal():
    return Calendar([{'year':2026,'data':{'stat':'OK','data':[['2026-12-25','holiday','closed']]}},
                     {'year':2027,'data':{'stat':'OK','data':[['2027-01-01','holiday','closed']]}}])


def public(base='2026-12-08'):
    c=cal()
    return {'generated_at':'2026-12-08T18:30:00+08:00','integrity':{'integrity':'ok','head':'fixture'},
      'latest':{s:{'date':base} for s in ['TAIEX','TAIEX_TR']},
      'forecasts':[{'_id':s+str(h),'symbol':s,'horizon':h,'base_date':base,
        'target_date':c.advance(base,h),'issued_at':base+'T18:29:00+08:00','research_type':'true_forward'}
        for s in ['TAIEX','TAIEX_TR'] for h in [1,5,20]]}


def test_missed_close_is_caught_after_evening_and_research_is_not_lost():
    p=plan(datetime.fromisoformat('2026-12-08T10:30:00+00:00'),{},public(),cal())
    assert p['run'] and p['slot']=='2026-12-08:18:20' and p['research']
    assert p['expected_base_date']=='2026-12-08'


def test_completed_batch_skips_and_missing_forecast_retries():
    at=datetime.fromisoformat('2026-12-08T19:00:00+08:00')
    state={'collections':[{'slot':'2026-12-08:18:20'}],'research_dates':['2026-12-08']}
    assert not plan(at,state,public(),cal())['run']
    broken=public();broken['forecasts'].pop()
    assert plan(at,state,broken,cal())['run']
    with pytest.raises(ValueError,match='missing'):
        finish(state,plan(at,state,broken,cal()),broken,cal(),at)

def test_public_backfill_resumes_after_healthy_forecast_without_repeating_full_collection():
    at=datetime.fromisoformat('2026-12-08T19:00:00+08:00')
    state={'collections':[{'slot':'2026-12-08:18:20'}],'research_dates':['2026-12-08']}
    p=plan(at,state,public(),cal(),public_pending=True)
    assert p['run'] and p['public_only'] and not p['vix_only'] and not p['research']

def test_refresh_keeps_the_original_slot_publication_time():
    at=datetime.fromisoformat('2026-12-08T18:40:00+08:00');data=public();data['generated_at']=at.isoformat()
    p=plan(at,{},data,cal());state=finish({},p,data,cal(),at)
    later=datetime.fromisoformat('2026-12-08T19:00:00+08:00');data['generated_at']=later.isoformat()
    p2=plan(later,state,data,cal(),force=True);state=finish(state,p2,data,cal(),later)
    assert state['collections'][-1]['first_publication_ready_at']==at.isoformat()


def test_same_base_date_from_old_batch_does_not_hide_collection_slot():
    state={'collections':[{'slot':'2026-12-08:16:20'}],'research_dates':['2026-12-08']}
    p=plan(datetime.fromisoformat('2026-12-08T18:40:00+08:00'),state,public(),cal())
    assert p['run'] and not p['research']


def test_success_idempotence_and_research_failure_not_marked_done():
    at=datetime.fromisoformat('2026-12-08T18:40:00+08:00');p=plan(at,{},public(),cal())
    data=public();data['generated_at']='2026-12-08T18:40:00+08:00'
    state=finish({},p,data,cal(),at,research_success=False)
    assert not state['research_dates'] and plan(at,state,public(),cal())['research']
    state=finish(state,p,data,cal(),at,research_success=True)
    state=finish(state,p,data,cal(),at,research_success=True)
    assert len(state['collections'])==1 and state['research_dates']==['2026-12-08']
    assert not plan(at,state,public(),cal())['run']


def test_weekend_and_holiday_expect_previous_official_session():
    p=plan(datetime.fromisoformat('2026-12-26T07:00:00+08:00'),{},None,cal())
    assert p['slot']=='2026-12-25:18:20' and p['expected_base_date']=='2026-12-24'
    assert not p['research']
    p=plan(datetime.fromisoformat('2026-12-08T06:35:00+08:00'),{},None,cal())
    assert p['expected_base_date']=='2026-12-07' and not p['research']


def test_no_backdated_or_late_forecasts_and_naive_clock_rejected():
    data=public();data['forecasts'][0]['issued_at']='2026-12-09T09:01:00+08:00'
    with pytest.raises(ValueError,match='session'):
        validate_public(data,'2026-12-08',cal())
    with pytest.raises(ValueError,match='timezone'):
        plan(datetime(2026,12,8,18),{},None,cal())


def test_stale_output_does_not_complete_and_integrity_failure_rejected():
    data=public();data['integrity']['integrity']='bad'
    with pytest.raises(ValueError,match='integrity'):
        validate_public(data,'2026-12-08',cal())
    at=datetime.fromisoformat('2026-12-08T18:40:00+08:00');p=plan(at,{},public(),cal())
    p['planned_at']='2026-12-08T18:35:00+08:00'
    with pytest.raises(ValueError,match='before'):
        finish({},p,public(),cal(),at)


def test_stale_vix_retries_even_when_formal_forecasts_complete():
    at=datetime.fromisoformat('2026-12-08T19:00:00+08:00')
    state={'collections':[{'slot':'2026-12-08:18:20'}],'research_dates':['2026-12-08']}
    data=public();data['generated_at']=at.isoformat()
    p=plan(at,state,data,cal(),vix_required=True)
    assert p['run'] and p['vix_only'] and not p['research']
    with pytest.raises(ValueError,match='VIX'):
        finish(state,p,data,cal(),at)
    data['taiwan_vix']={'status':'ready','value':20.1,'observation_date':'2026-12-08'}
    assert not plan(at,state,data,cal(),vix_required=True)['run']
