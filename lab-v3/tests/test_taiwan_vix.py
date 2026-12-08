"""Isolated format and access-control fixtures; no actual VIX is republished."""
from datetime import datetime
import pytest
from mel.taiwan_vix import parse_daily,rights_reasons,collect,public_state
from mel.calendar import Calendar

AT='2026-12-08T19:00:00+08:00'
TEXT='交易日期\t時間(時/分/秒/毫秒)\t臺指選擇權波動率指數\t收盤前1分鐘平均指數\n--------\t-------------------\t--------------------\t-------------------\n20261208\t13450000\t\t\t20.10\t\t20.20\n'

def grant():
    return {'enabled':True,'collection_authorized':True,'public_redistribution_authorized':True,
            'evidence_reference':'isolated test grant, not real permission','reviewed_at':'2026-12-08T16:00:00+08:00','expires_at':None}

def facts():
    return {'enabled':True,'user_publication_authorized':True,'numeric_observations_only':True,
      'official_url':'https://www.taifex.com.tw/cht/7/vixDaily3MNew',
      'data_use_basis':'public_factual_numeric_observations',
      'review_reference':'https://www.tipo.gov.tw/tw/copyright/692-15747.html','reviewed_at':'2026-12-08T16:00:00+08:00'}


def test_public_numeric_review_is_not_misrepresented_as_provider_licence():
    g=facts();assert not rights_reasons(g,AT)
    ds={'rows':parse_daily(TEXT,AT),'retrieved_at':AT,'metadata':{
      'publication_enabled':True,'data_use_basis':g['data_use_basis'],'review_reference':g['review_reference']}}
    state=public_state(ds,g,AT)
    assert state['value']==20.1 and state['publication_enabled']
    assert 'public_redistribution_authorized' not in state
    g['user_publication_authorized']=False
    assert rights_reasons(g,AT)


def test_factual_review_does_not_accept_an_unverified_source():
    g=facts();g['official_url']='https://example.invalid/unverified'
    assert 'official_source_not_confirmed' in rights_reasons(g,AT)


def test_actual_daily_schema_separates_close_and_average():
    r=parse_daily(TEXT,AT)[0]
    assert r['close']==20.1 and r['one_minute_average']==20.2
    assert r['Date']=='2026-12-08' and r['quote_timestamp']=='2026-12-08T13:45:00+08:00'
    assert not r['historical_publication_verified']


@pytest.mark.parametrize('text',[TEXT.replace('13450000','13440000'),TEXT.replace('20.10','NaN'),TEXT.replace('20.10','-1'),TEXT.replace('20261208','20261209'),TEXT.replace('臺指選擇權波動率指數','其他指數')])
def test_rejects_bad_time_value_future_date_or_wrong_series(text):
    with pytest.raises(ValueError):parse_daily(text,AT)


def test_missing_rights_make_zero_fetches_and_hide_any_prior_values():
    class NeverFetch:
        def get(self,*args,**kwargs):raise AssertionError('unauthorized network request')
    assert collect(None,NeverFetch(),{},AT)['status']=='authorization_required'
    ds={'rows':parse_daily(TEXT,AT),'retrieved_at':AT,'metadata':{'public_redistribution_authorized':True}}
    state=public_state(ds,{},AT)
    assert state['value'] is None and not state['eligible_for_model']


def test_private_only_and_expired_or_future_grants_block_public_pipeline():
    g=grant();g['public_redistribution_authorized']=False
    assert rights_reasons(g,AT)
    g=grant();g['expires_at']='2026-12-08T18:00:00+08:00'
    assert 'authorization_expired' in rights_reasons(g,AT)
    g=grant();g['reviewed_at']='2026-12-09T00:00:00+08:00'
    assert 'authorization_not_yet_reviewed' in rights_reasons(g,AT)


def test_authorized_state_keeps_units_availability_and_stale_flag():
    g=grant();ds={'rows':parse_daily(TEXT,AT),'retrieved_at':AT,
      'metadata':{'public_redistribution_authorized':True,'evidence_reference':g['evidence_reference']}}
    cal=Calendar([{'year':2026,'data':{'stat':'OK','data':[['2026-12-25','holiday','closed']]}}])
    state=public_state(ds,g,AT,cal)
    assert state['status']=='ready' and state['value']==20.1 and state['annualized_volatility']==.201
    assert state['one_minute_average']==20.2 and state['eligible_for_model']
    state=public_state(ds,g,'2026-12-09T19:00:00+08:00',cal)
    assert state['status']=='stale' and not state['eligible_for_model']
    ds['retrieved_at']='2026-12-09T00:00:00+08:00'
    assert public_state(ds,g,AT,cal)['value'] is None
