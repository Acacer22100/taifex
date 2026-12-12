import copy,json,hashlib
from decimal import Decimal
from fractions import Fraction
import pytest
from mel.core import ROOT,digest
from mel.reviewed_history import load,read_snapshot
from mel.settlement_rounding_history import REQUIRED,audit,reprice_locked,sample_day,regression_nearest


def inputs():
    sources,errors=load(ROOT,'2100-01-01T00:00:00+08:00');assert not errors
    specs={x['id']:x for x in sources};raw={k:read_snapshot(ROOT,specs[k]) for k in REQUIRED}
    return json.loads(raw['replay20110518_lock']),raw,specs,sources


def test_real_locked_case_matches_both_products_but_counts_only_one_market_date():
    lock,raw,specs,sources=inputs();r=audit(sources)
    assert r['limited_case_verified'] and r['unique_market_dates_recomputed']==r['unique_market_dates_matched']==1 and r['product_result_checks']==2
    assert {x['product'] for x in r['checks']}=={'TX','TXO'} and all(Decimal(x['computed'])==Decimal(x['official'])==8934 for x in r['checks'])
    assert r['sample_count']==101 and r['regular_sample_count']==100 and r['closing_sample_count']==1
    assert not r['actual_case_discriminates_floor_vs_nearest'] and not r['full_historical_price_certified']


def test_exact_decimal_and_independent_fraction_arithmetic_agree_on_unrounded_mean():
    lock,raw,specs,_=inputs();r=reprice_locked(lock,raw,specs)
    exact=sum(Fraction(x['value']) for x in lock['samples'])/101
    assert exact==Fraction(90234861,10100) and Decimal(r['sum'])==Decimal('902348.61')
    assert r['decimal_integer_agree'] and r['integer_rounded']==8934 and r['integer_remainder']==1461
    assert Decimal(r['mean_decimal'])>Decimal('8934.14') and Decimal(r['mean_decimal'])<Decimal('8934.15')


def test_fourth_may_notice_effective18th_and_month_only_presentation_not_may2():
    _,_,specs,sources=inputs();r=audit(sources)
    assert r['publication_date']=='2011-05-04' and r['effective_date']=='2011-05-18'
    assert r['presentation_month']=='2011-05' and not r['presentation_day_verified']
    assert specs['rounding2011_presentation']['stated_publication_date'] is None


def test_scoped_settlement_ticks_never_become_mtx_or_option_premium_ticks():
    lock,raw,specs,_=inputs();assert lock['tick_evidence']['by_product']=={'TX':'1','TXO':'1'}
    specs=copy.deepcopy(specs);specs['rounding2011_presentation']['settlement_ticks']['MTX']='1'
    with pytest.raises(ValueError,match='coverage'):reprice_locked(lock,raw,specs)


def test_january_and_april_not_backfilled_or_used_as_fallback_dates():
    lock,raw,specs,sources=inputs()
    for date in ['2011-01-19','2011-04-20']:
        change=copy.deepcopy(lock);change['date']=date
        with pytest.raises(ValueError,match='scope'):reprice_locked(change,raw,specs)
    r=audit(sources);assert not r['january_tick_retroactively_certified'] and not r['april_recomputed'] and not r['MTX_recomputed']


def test_wrong_response_day_modern_grid_and_incomplete_page_are_rejected():
    _,raw,_,_=inputs();a=json.loads(raw['twse_20110518_disclosures']);b=json.loads(raw['twse_20110518_close'])
    bad=copy.deepcopy(a);bad['date']='20261211'
    with pytest.raises(ValueError,match='wrong day'):sample_day(bad,b)
    bad=copy.deepcopy(a);bad['title']=bad['title'].replace('每15秒','每5秒')
    with pytest.raises(ValueError,match='native15'):sample_day(bad,b)
    bad=copy.deepcopy(a);bad['total']=1082
    with pytest.raises(ValueError,match='paged'):sample_day(bad,b)


def test_timestamp_order_duplicates_and_close_data_do_not_get_silently_repaired():
    _,raw,_,_=inputs();a=json.loads(raw['twse_20110518_disclosures']);b=json.loads(raw['twse_20110518_close'])
    a['data'][0],a['data'][1]=a['data'][1],a['data'][0]
    with pytest.raises(ValueError,match='order/grid'):sample_day(a,b)
    a=json.loads(raw['twse_20110518_disclosures']);a['data'][1]=a['data'][0]
    with pytest.raises(ValueError,match='duplicate'):sample_day(a,b)
    a=json.loads(raw['twse_20110518_disclosures']);next(x for x in b['data'] if x[0]=='100/05/18')[4]='8944.85'
    with pytest.raises(ValueError,match='close differs'):sample_day(a,b)


def test_sample_lock_order_value_hash_and_original_bytes_cannot_be_changed():
    lock,raw,specs,_=inputs();changed=copy.deepcopy(lock);changed['samples'][0]['value']='9999'
    with pytest.raises(ValueError,match='locked 100'):reprice_locked(changed,raw,specs)
    bad=dict(raw);bad['twse_20110518_disclosures']+=b' '
    with pytest.raises(ValueError,match='source SHA'):reprice_locked(lock,bad,specs)
    assert digest(lock['samples'])==lock['samples_sha256']


def test_synthetic_midpoint_rule_is_half_up_and_not_bankers_or_floor():
    assert regression_nearest(['8719.5'],1)==Decimal('8720')
    assert regression_nearest(['8718.5'],1)==Decimal('8719')
    assert regression_nearest(['987.30'],'.2')==Decimal('987.4')
    for values,tick in [([],1),(['NaN'],1),([-1],1),([1],0)]:
        with pytest.raises(ValueError):regression_nearest(values,tick)


def test_official_result_difference_is_reported_without_parameter_tuning():
    lock,raw,specs,_=inputs();lock=copy.deepcopy(lock);raw=dict(raw);specs=copy.deepcopy(specs)
    # Controlled negative fixture: change both official reference and its lock,
    # preserving source hashes, to ensure a mismatch stays a mismatch.
    key='official_201105_TX';raw[key]=raw[key].replace(b'8934',b'8935');sha=hashlib.sha256(raw[key]).hexdigest();specs[key]['sha256']=sha
    next(x for x in lock['raw_sources'] if x['id']==key)['sha256']=sha
    next(x for x in lock['official_results'] if x['product']=='TX')['official_value']='8935'
    next(x for x in lock['official_results'] if x['product']=='TX')['raw_sha256']=sha
    r=reprice_locked(lock,raw,specs);assert r['status']=='single_date_mismatch' and not r['limited_case_verified']
    assert r['unique_market_dates_recomputed']==1 and r['unique_market_dates_matched']==0
    assert next(x for x in r['checks'] if x['product']=='TX')['computed']=='8934'


def test_missing_evidence_keeps_rule_identification_separate_from_price_acceptance():
    _,_,_,s=inputs();r=audit([x for x in s if x['id']!='replay20110518_lock'])
    assert r['rounding_change_identified'] and not r['limited_case_verified'] and r['unique_market_dates_recomputed']==0
    assert audit([])['status']=='missing_evidence'


def test_replay_does_not_certify_full_history_or_contemporaneous_availability():
    _,_,_,s=inputs();r=audit(s)
    assert not r['complete_intervening_version_chain_certified'] and not r['historical_publication_vintage_verified'] and not r['original_archive_independently_verified']
    assert next(x for x in r['sources'] if x['id']=='replay20110518_lock')['official_source'] is False
