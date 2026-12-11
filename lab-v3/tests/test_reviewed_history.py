import gzip,hashlib,json
import pytest
from mel.reviewed_history import load,read_snapshot,annual_calendars,closure_rows
from mel.institution_audit import calendar_check

def test_reviewed_calendar_preserves_open_saturday_and_no_trade_settlement_days():
    sources=[{'id':'annual','year':2018,'kind':'annual_calendar','sha256':'a'*64,'closed_dates':['2018-04-06'],'open_dates':['2018-03-31']},
             {'id':'supplement','year':2018,'kind':'calendar_supplement','sha256':'b'*64,'closed_dates':['2018-02-13','2018-02-14']}]
    rows=annual_calendars(sources)[2018]['rows']
    r=calendar_check(2018,rows,['2018-03-30','2018-03-31','2018-04-02'])
    assert r['status']=='observed_date_range_matches'
    r=calendar_check(2018,rows,['2018-02-12','2018-02-15'])
    assert r['status']=='observed_date_range_matches'
    assert all(not r['historical_publication_verified'] for r in rows)

def test_annual_missing_date_is_retained_separately_from_verified_closure():
    rows=[{'Date':'2023-01-02','label':'開始交易日'}]
    actual=['2023-08-02','2023-08-04']
    before=calendar_check(2023,rows,actual)
    after=calendar_check(2023,rows+[{'Date':'2023-08-03','label':'official closure','is_open':False}],actual)
    assert before['calendar_only_dates']==['2023-08-03']
    assert after['calendar_only_dates']==[] and not after['special_closures_certified']

def test_evidence_corruption_and_future_observation_fail_closed(tmp_path):
    blob=b'%PDF-1.7 immutable';sha=hashlib.sha256(blob).hexdigest()
    raw=tmp_path/'config/reference-evidence';raw.mkdir(parents=True);p=raw/f'{sha}.gz';p.write_bytes(gzip.compress(blob))
    cfg=tmp_path/'config'
    spec={'id':'fixture','sha256':sha,'format':'pdf','observed_at':'2026-12-12T01:00:00+08:00','year':2018,'closed_dates':['2018-02-13']}
    (cfg/'reviewed-history.json').write_text(json.dumps({'sources':[spec]}))
    assert load(tmp_path,'2026-12-12T00:59:00+08:00')==([],[])
    valid,errors=load(tmp_path,'2026-12-12T01:01:00+08:00');assert len(valid)==1 and not errors
    p.write_bytes(gzip.compress(blob+b'changed'))
    with pytest.raises(ValueError,match='changed'):read_snapshot(tmp_path,spec)
    valid,errors=load(tmp_path,'2026-12-12T01:01:00+08:00');assert not valid and errors

def test_official_open_closed_conflict_is_not_silently_overridden():
    with pytest.raises(ValueError,match='conflicting'):
        calendar_check(2018,[{'Date':'2018-03-31','label':'open','is_open':True},{'Date':'2018-03-31','label':'closed','is_open':False}],['2018-03-30','2018-04-02'])

def test_exchange_notice_is_not_reused_as_other_markets_official_proof():
    spec={'id':'twse','kind':'special_closure','year':2024,'closed_dates':['2024-07-25'],'markets':['TAIEX'],'sha256':'a'*64}
    assert len(closure_rows([spec],2024,'TAIEX'))==1
    assert closure_rows([spec],2024,'TX')==[]

def test_committed_registry_resolves_every_immutable_source_artifact():
    from mel.core import ROOT
    registry=json.loads((ROOT/'config/reviewed-history.json').read_text('utf8'))
    valid,errors=load(ROOT,'2100-01-01T00:00:00+08:00')
    assert not errors,errors
    assert len(valid)==len(registry['sources'])
    assert {2017,2018}<=set(annual_calendars(valid))

def test_followup_notice_preserves_both_versions_without_double_counting_days():
    base={'kind':'special_closure','year':2024,'markets':['TX']}
    old=dict(base,id='first',closed_dates=['2024-07-24'],sha256='a'*64)
    new=dict(base,id='followup',closed_dates=['2024-07-24','2024-07-25'],sha256='b'*64)
    rows=closure_rows([old,new],2024,'TX')
    assert len(rows)==2 and rows[0]['notes']==['first','followup']
    assert rows[0]['supporting_evidence_sha256']==['a'*64,'b'*64]
