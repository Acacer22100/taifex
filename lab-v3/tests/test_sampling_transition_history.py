import json,copy
from decimal import Decimal
import pytest
from mel.core import ROOT
from mel.reviewed_history import load,read_snapshot,closure_rows
from mel.sampling_transition_history import audit,inspect_day_payload,regression_floor_tick_mean
from mel.index_sampling_history import regression_nearest_tick_mean


def sources():
    s,e=load(ROOT,'2100-01-01T00:00:00+08:00');assert not e;return s


def payloads():
    s={x['id']:x for x in sources()}
    return [json.loads(read_snapshot(ROOT,s[k])) for k in ['twse_20110119_disclosures','twse_20110119_close']]


def test_announcement_effective_rollout_and_first_expiry_are_four_distinct_dates():
    r=audit(sources(),{},{});assert [r[k] for k in ['publication_date','effective_date','disclosure_rollout_date','first_expiry_date']]==['2010-12-15','2010-12-16','2011-01-17','2011-01-19']
    d=r['definition'];assert d['affected_contract_count']==11 and d['expected_samples']==101 and d['stock_sample_count']==221
    assert len(d['already_15_second'])==3 and d['rounding']=='floor_to_applicable_futures_tick'
    assert not r['intervening_rounding_version_chain_verified']
    specs={s['id']:s for s in sources()}
    assert specs['sampling2011_taifex_rollout']['first_expiry_date']=='2011-01-19'
    assert 'first_expiry_date' not in specs['sampling2011_twse_annual']


def test_december_before_january_after_has_six_dates_but_only_four_native_future_days():
    ds={};native={}
    for key,product in [('future_final_history','TAIEX_future_index'),('option_final_history','TXO')]:
        ds[key]={'_id':'synthetic-official-shape','rows':[{'contract':c,'product':product,'Date':d,'final_settlement':v} for c,d,v in [('201012','2010-12-15',8727),('201101','2011-01-19',9083)]]}
    for p in ['TX','MTX']:
        native[(p,'201012')]={'2010-12-14','2010-12-15'};native[(p,'201101')]={'2011-01-18','2011-01-19'}
    r=audit(sources(),ds,native);assert r['contract_dates_matched']==6 and r['native_last_days_matched']==4
    assert {x['sampling_mode'] for x in r['boundary_rows'] if x['contract']=='201012'}=={'minute_26_floor'}
    assert all(not x['price_recomputed'] for x in r['boundary_rows'])


def test_real_captured_historical_date_has1081_native_rows100_samples_and_independent_close():
    r=inspect_day_payload(*payloads());assert not r['errors'] and r['timestamp_rows_obtained']==1081 and r['eligible_regular_rows']==100 and r['closing_rows']==1
    assert r['independent_closing_index']=='9086.02' and r['native_interval_seconds']==15
    assert not r['historical_tick_verified'] and r['price_recomputed_cases']==0 and not r['original_archive_independently_verified']


def test_today_or_wrong_day_never_satisfies_historical_probe():
    a,b=payloads();a['date']='20261211';r=inspect_day_payload(a,b);assert r['errors'] and r['timestamp_rows_obtained']==0
    a,b=payloads();b['date']='20110118';assert inspect_day_payload(a,b)['errors']


def test_current_five_second_title_is_rejected_even_if_values_look_plausible():
    a,b=payloads();a['title']=a['title'].replace('每15秒','每5秒');assert 'five-second' in inspect_day_payload(a,b)['errors'][0]


def test_missing_row_paging_and_duplicate_timestamp_cannot_be_filled():
    a,b=payloads();a['data'].pop(1);assert inspect_day_payload(a,b)['errors']
    a['total']=len(a['data']);assert 'missing/extra' in inspect_day_payload(a,b)['errors'][0]
    a,b=payloads();a['data'][1]=copy.deepcopy(a['data'][0]);assert 'duplicate' in inspect_day_payload(a,b)['errors'][0]


def test_independent_close_is_not_self_validated_from_same_stream():
    a,b=payloads();x=next(x for x in b['data'] if x[0]=='100/01/19');x[b['fields'].index('發行量加權股價指數')]='9086.03'
    assert 'differs' in inspect_day_payload(a,b)['errors'][0]
    a,b=payloads();b['data']=[x for x in b['data'] if x[0]!='100/01/19'];assert inspect_day_payload(a,b)['errors']


def test_bad_index_values_or_ambiguous_columns_are_rejected():
    a,b=payloads();a['data'][0][1]='NaN';assert inspect_day_payload(a,b)['errors']
    a,b=payloads();a['fields'][2]=a['fields'][1];assert inspect_day_payload(a,b)['errors']


def test_synthetic100_75_exposes_floor_vs_nearest_without_proving_historical_tick():
    assert regression_floor_tick_mean(['100.50','101.00'],1)==Decimal('100')
    assert regression_nearest_tick_mean(['100.50','101.00'],1)==Decimal('101')
    for values,tick in [([],1),(['NaN'],1),(['-1'],1),([1],0)]:
        with pytest.raises(ValueError):regression_floor_tick_mean(values,tick)


def test_no_market_prices_or_closure_proof_created_and_missing_sources_remain_pending():
    r=audit(sources(),{},{});assert r['day_probe']['timestamp_rows_obtained']==1081 and r['market_prices_recomputed']==0
    assert r['synthetic_rounding_divergence']['synthetic_only'] and not r['synthetic_rounding_divergence']['historical_tick_proof']
    assert closure_rows([s for s in sources() if s['id']=='sampling2010'],2010,'TX')==[]
    r=audit([],{},{});assert not r['rule_evidence_complete'] and r['day_probe']['status']=='official_data_missing' and not r['boundary_rows']
