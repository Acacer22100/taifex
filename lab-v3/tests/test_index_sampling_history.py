"""Synthetic arithmetic fixtures never enter the formal ledger or price audit."""
from datetime import datetime,timedelta
from decimal import Decimal
import pytest
from mel.core import ROOT
from mel.reviewed_history import load,closure_rows
from mel.index_sampling_history import regression_sample_values as sample,regression_nearest_tick_mean as rounded,audit


def sources():
    valid,errors=load(ROOT,'2100-01-01T00:00:00+08:00');assert not errors;return valid


def stream(step,day='2014-02-26'):
    start=datetime.fromisoformat(day+'T13:00:00+08:00')
    return [{'timestamp':(start+timedelta(seconds=i)).isoformat(),'value':'100'} for i in range(0,1501,step)]


def close(stamp='2014-02-26T13:30:00+08:00',value='101'):
    return {'timestamp':stamp,'value':value,'official_closing_index':True}


def args():return {'basis':'timestamped_index_disclosures','complete_stream':True}


def test_fixed_fifteen_second_grid_excludes_1300_includes_1325_and_adds_official_close():
    rows=stream(15);rows[0]['value']='9999';rows[-1]['value']='105'
    rows.append({'timestamp':'2014-02-26T13:07:03+08:00','value':'8888'})
    values=sample('sampling2012',rows,close(),**args())
    assert len(values)==101 and values[-2:]==[Decimal('105'),Decimal('101')]
    assert Decimal('9999') not in values and Decimal('8888') not in values
    with pytest.raises(ValueError,match='incomplete'):
        sample('sampling2012',rows[2:],close(),**args())


def test_2014_every_disclosure_does_not_reuse_fixed_fifteen_or_backfill_five_seconds():
    rows=stream(10);rows.append({'timestamp':'2014-02-26T13:07:03+08:00','value':'102'})
    assert len(sample('sampling2014',rows,close(),**args()))==152  #150 ten-second disclosures + irregular actual event + close.
    definition=next(s for s in sources() if s['id']=='sampling2014')['sampling_definition']
    assert definition['fixed_seconds'] is None and definition['rollout_disclosure_seconds_stated']==10
    assert definition['later_5_seconds_anticipated_only']


def test_extended_closing_auction_uses_explicit_later_closing_index_not_extra_regular_samples():
    rows=stream(15)+[{'timestamp':'2014-02-26T13:31:00+08:00','value':'9999'}]
    values=sample('sampling2012',rows,close('2014-02-26T13:33:00+08:00','107'),delayed=True,**args())
    assert len(values)==101 and values[-1]==Decimal('107') and Decimal('9999') not in values
    with pytest.raises(ValueError,match='closing event'):sample('sampling2012',rows,close(),delayed=True,**args())
    with pytest.raises(ValueError,match='closing event'):sample('sampling2012',rows,close('2014-02-26T13:33:00+08:00'),**args())


def test_minute_ohlc_incomplete_stream_and_missing_closing_index_are_not_price_evidence():
    with pytest.raises(ValueError,match='no minute OHLC'):sample('sampling2014',stream(60),close(),basis='minute_ohlc',complete_stream=True)
    with pytest.raises(ValueError,match='complete'):sample('sampling2014',stream(10),close(),basis='timestamped_index_disclosures',complete_stream=False)
    with pytest.raises(ValueError,match='explicit official'):sample('sampling2014',stream(10),None,**args())
    with pytest.raises(ValueError,match='timezone'):sample('sampling2014',stream(10),close('2014-02-26T13:30:00'),**args())


def test_duplicate_or_mixed_date_disclosures_and_unreviewed_rule_fail_closed():
    rows=stream(15)
    with pytest.raises(ValueError,match='duplicate'):sample('sampling2012',rows+[rows[1]],close(),**args())
    with pytest.raises(ValueError,match='mixed'):sample('sampling2012',stream(15,'2014-02-25'),close(),**args())
    with pytest.raises(ValueError,match='unreviewed'):sample('sampling2019_lead',rows,close(),**args())


def test_nearest_tick_midpoint_up_is_not_2008_floor_and_tick_is_never_inferred():
    assert rounded(['1234','1235'],'1')==Decimal('1235')
    assert rounded(['1234.49'],'1')==Decimal('1234')
    assert rounded(['1','1.25'],'.25')==Decimal('1.25')
    with pytest.raises(ValueError):rounded(['1'],'0')
    with pytest.raises(ValueError):rounded(['NaN'],'1')


def test_notice_effective_and_first_expiry_are_separate_and_pre2012_sampling_stays_unknown():
    r=audit(sources(),{},{});rules={s['id']:s for s in r['rules']}
    assert rules['sampling2012']['publication_date']=='2011-10-13' and rules['sampling2012']['effective_date']=='2012-02-20'
    assert rules['sampling2012']['first_expiry_explicit_in_notice'] is None
    assert rules['sampling2012']['first_observed_post_monthly_cohort']['contract']=='201203'
    definition=rules['sampling2012']['definition']
    assert definition['mode']=='fixed_15_second' and definition['fixed_seconds']==15
    assert definition['official_closing_index_required'] and not definition['first_introduction_of_15_seconds_verified']
    assert all(x['sampling_mode']=='prior_sampling_not_certified' for x in r['boundary_rows'] if x['revision_year']==2012 and x['phase']=='before')
    first=rules['sampling2014']['first_expiry_explicit_in_notice']
    assert rules['sampling2014']['publication_date']=='2014-02-05' and rules['sampling2014']['effective_date']=='2014-02-24'
    assert first=={'products':['MTX','TXO'],'contract':'201402W4','date':'2014-02-26'}
    assert not any(x['product']=='TX' and x['contract']=='201402W4' for x in r['boundary_rows'])


def test_actual_date_fixture_keeps_all_twelve_rows_but_never_certifies_prices():
    r=audit(sources(),{},{});dates={x['contract']:x['expected_contract_settlement_date'] for x in r['boundary_rows']}
    datasets={key:{'_id':key,'rows':[{'contract':c,'Date':d,'product':product,'final_settlement':None} for c,d in dates.items()]} for key,product in [('future_final_history','TAIEX_future_index'),('option_final_history','TXO')]}
    native={(x['product'],x['contract']):{x['expected_contract_settlement_date']} for x in r['boundary_rows'] if x['product']!='TXO'}
    r=audit(sources(),datasets,native)
    assert len(r['boundary_rows'])==r['contract_dates_matched']==12 and r['native_last_days_matched']==8
    assert all(not x['price_recomputed'] and not x['index_timestamp_records_obtained'] for x in r['boundary_rows'])
    assert not r['price_recalculation_certified'] and not r['all_historical_versions_certified']
    assert audit([],datasets,native)['contract_dates_matched']==0


def test_2019_legal_revision_is_not_a_typhoon_closure_or_verified_attachment():
    s=next(s for s in sources() if s['id']=='sampling2019_lead')
    assert s['effective_date']=='2019-09-30' and not s['attachment_reviewed']
    assert closure_rows([s],2019,'TAIEX')==closure_rows([s],2019,'TX')==[]
    r=audit(sources(),{},{});assert not r['later_revision_lead']['attachment_verified'] and not r['later_revision_lead']['is_closure_evidence']
