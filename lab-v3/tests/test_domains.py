"""Isolated synthetic fixtures; never market observations."""
import pytest
from mel.factors import select_as_of,technical_values

def test_revision_is_unavailable_before_first_observation():
    rows=[{'factor_id':'cpi','value':100,'observation_date':'2020-01-01','available_at':'2026-12-08T10:00:00+08:00'},
          {'factor_id':'cpi','value':101,'observation_date':'2020-01-01','available_at':'2026-12-09T10:00:00+08:00'}]
    assert select_as_of(rows,'2020-03-01T18:00:00+08:00')=={}
    assert select_as_of(rows,'2026-12-08T18:00:00+08:00')['cpi']['value']==100
    assert select_as_of(rows,'2026-12-09T18:00:00+08:00')['cpi']['value']==101

def test_missing_feature_is_not_zero_or_neutral():
    assert technical_values([100,101],[None,None])['rsi14'] is None

def test_technical_indicator_units_and_real_flat_rsi():
    assert technical_values(list(range(100,180)),[100]*80)['rsi14']==100
    flat=technical_values([100]*80,[100]*80)
    assert flat['rsi14']==50 and flat['volume_ratio20']==1
    assert flat['vol20_annualized']==0

def test_timezone_and_future_observation_guards():
    row={'factor_id':'rate','value':4,'observation_date':'2026-12-08','available_at':'2026-12-08T02:00:00+00:00'}
    assert select_as_of([row],'2026-12-08T09:00:00+08:00')=={}
    assert select_as_of([row],'2026-12-08T11:00:00+08:00')['rate']['value']==4
    with pytest.raises(ValueError):select_as_of([row],'2026-12-08T12:00:00')
    row=dict(row,available_at='2026-12-08T06:00:00+08:00')
    assert select_as_of([row],'2026-12-07T23:00:00+00:00')['rate']['value']==4

def test_treasury_nulls_are_not_zero():
    from mel.domains import parse_treasury
    xml='''<feed xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata" xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"><m:properties><d:NEW_DATE>2026-12-07T00:00:00</d:NEW_DATE><d:BC_2YEAR m:null="true"/><d:BC_10YEAR>4.25</d:BC_10YEAR></m:properties></feed>'''
    r=parse_treasury(xml,'2026-12-08T10:00:00+08:00')[0]
    assert r['BC_2YEAR'] is None and r['BC_10YEAR']==4.25
    assert not r['historical_publication_verified']

def test_bls_missing_and_annual_average_handling():
    from mel.domains import parse_bls
    j={'status':'REQUEST_SUCCEEDED','Results':{'series':[{'seriesID':'LNS14000000','data':[
      {'year':'2026','period':'M10','value':'-','footnotes':[{'text':'not released'}]},
      {'year':'2026','period':'M11','value':'4.0'}, {'year':'2026','period':'M13','value':'4.1'}]}]}}
    rows=parse_bls(j,'2026-12-08T12:00:00+08:00')
    assert len(rows)==2 and rows[0]['value'] is None and rows[1]['value']==4
    with pytest.raises(ValueError):parse_bls({'status':'REQUEST_FAILED'},'2026-12-08T12:00:00+08:00')

def test_ten_domains_and_stale_values_are_explicit(tmp_path):
    import pandas as pd
    from mel.core import Ledger
    from mel.factors import compute
    from mel.calendar import Calendar
    db=Ledger(tmp_path/'fixture.sqlite')
    datasets={'breadth':{'_id':'fixture','retrieved_at':'2026-12-08T10:00:00+08:00','rows':[{'出表日期':'1150605','類型':'整體市場','上漲':'10','下跌':'20'}]}}
    report=compute(db,datasets,{},Calendar([]),cutoff='2026-12-08T12:00:00+08:00')
    assert len(report['domains'])==10
    breadth=next(r for r in report['factors'] if r['factor_id']=='advance_decline_fraction')
    assert breadth['value']==pytest.approx(-1/3)
    assert not breadth['eligible_for_model'] and 'stale_observation' in breadth['quality_reasons']
    assert not report['all_ten_domains_fully_validated']

def test_domain_training_excludes_future_labels_and_cross_publication_hours():
    from mel.domain_models import training_rows
    prices=[{'date':'2026-12-07','close':100,'retrieved_at':'2026-12-07T18:00:00+08:00'},
      {'date':'2026-12-08','close':101,'retrieved_at':'2026-12-08T18:00:00+08:00'}]
    snapshot={'base_date':'2026-12-07','cutoff':'2026-12-07T18:20:00+08:00','factors':[
      {'factor_id':'x','value':1,'observation_date':'2026-12-07','available_at':'2026-12-07T18:00:00+08:00'}]}
    assert training_rows([snapshot],prices,1,'2026-12-08T12:00:00+08:00','Taipei-18h')==[]
    assert training_rows([snapshot],prices,1,'2026-12-09T12:00:00+08:00','Taipei-16h')==[]
    rows=training_rows([snapshot],prices,1,'2026-12-09T12:00:00+08:00','Taipei-18h')
    assert len(rows)==1 and rows[0]['label']==pytest.approx(.01)

def test_domain_training_cannot_start_after_first_session_of_multiday_target():
    from mel.domain_models import training_rows
    prices=[{'date':d,'close':100+i,'retrieved_at':'2026-12-10T18:00:00+08:00'} for i,d in enumerate(['2026-12-07','2026-12-08','2026-12-09'])]
    snapshot={'base_date':'2026-12-07','cutoff':'2026-12-08T12:00:00+08:00','factors':[
      {'factor_id':'x','value':1,'observation_date':'2026-12-08','available_at':'2026-12-08T11:00:00+08:00'}]}
    assert training_rows([snapshot],prices,2,'2026-12-11T12:00:00+08:00','Taipei-12h')==[]
