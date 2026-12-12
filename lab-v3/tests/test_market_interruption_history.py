"""Synthetic boundary exercises: never market events, ticks, or ledger samples."""
import copy
import pytest
from mel.core import ROOT
from mel.reviewed_history import load,closure_rows
from mel.market_interruption_history import actual_seconds,regression_expiry_decision as decide,regression_select_disclosure_ids as select,audit


def sources():
    s,e=load(ROOT,'2100-01-01T00:00:00+08:00');assert not e;return s


def sessions(last='11:10:00'):
    return [{'start':'2015-12-23T09:00:00+08:00','end':'2015-12-23T09:05:00+08:00'},
            {'start':'2015-12-23T11:00:00+08:00','end':'2015-12-23T'+last+'+08:00'}]


def case(**kw):
    x=dict(day='2015-12-23',product='MTX',underlying_market='TWSE',cause='underlying_market_system_failure',sessions=sessions(),next_business_day='2015-12-24',complete_sessions=True,official_suspension=True);x.update(kw);return x


def records(times):return [{'id':'synthetic-'+str(i),'timestamp':'2015-12-23T'+t+'+08:00'} for i,t in enumerate(times)]


def select_args():return dict(anchor_timestamp='2015-12-23T11:10:00+08:00',normal_sample_cap=301,basis='timestamped_index_disclosures',complete_stream=True)


def test_1459_vs_1500_counts_actual_underlying_sessions_not_wall_clock_or_futures():
    before=decide(sources(),**case(sessions=sessions('11:09:59')));at=decide(sources(),**case())
    assert before['actual_underlying_seconds']==899 and before['settlement_day']=='2015-12-24'
    assert at['actual_underlying_seconds']==900 and at['settlement_day']=='2015-12-23'
    assert before['synthetic_only'] and at['synthetic_only'] and not before['actual_market_case']
    assert actual_seconds(sessions('11:09:59.999999'))<900


def test_missing_or_overlapping_intervals_and_wall_clock_basis_do_not_become_trading_time():
    with pytest.raises(ValueError,match='actual underlying'):decide(sources(),**case(sessions=None))
    with pytest.raises(ValueError,match='overlapping'):actual_seconds(sessions()+[sessions()[0]])
    with pytest.raises(ValueError,match='wall-clock'):decide(sources(),**case(basis='first_open_to_last_close'))
    with pytest.raises(ValueError,match='verified actual'):decide(sources(),**case(complete_sessions=False))


def test_effective_dates_split_system_rules_from_individual_stock_material_information():
    assert decide(sources(),**case(day='2015-12-18',next_business_day='2015-12-21'))['status']=='not_yet_effective'
    stock=case(day='2016-01-14',next_business_day='2016-01-15',product='STOCK_FUTURE',cause='individual_stock_material_information',security_id='SYNTHETIC_SECURITY',sessions=None)
    assert decide(sources(),**stock)['status']=='not_yet_effective'
    stock.update(day='2016-01-15',next_business_day='2016-01-18')
    r=decide(sources(),**stock);assert r['status']=='defer_to_next_business_day' and r['actual_underlying_seconds'] is None
    stock['product']='TX';assert decide(sources(),**stock)['status']=='outside_individual_stock_scope'


def test_exchange_market_product_and_trigger_are_not_interchangeable():
    assert decide(sources(),**case(cause='typhoon'))['status']=='separate_exchange_closure_original_required'
    assert decide(sources(),**case(cause='TAIFEX_system_failure'))['status']=='different_exchange_system_rule_unreviewed'
    assert decide(sources(),**case(underlying_market='TPEX'))['status']=='outside_verified_market_product_scope'
    assert decide(sources(),**case(product='NIFTY50'))['status']=='outside_verified_market_product_scope'
    assert decide(sources(),**case(official_suspension=False))['status']=='underlying_exchange_system_notice_required'
    assert decide(sources(),**case(is_expiry=False))['status']=='not_an_expiry_fixture'


def test_only_actual_eligible_disclosures_are_selected_without_halt_ticks_or_padding():
    rows=records(['09:00:00','09:04:00','10:00:00','11:00:00','11:10:00'])
    assert select(rows,sessions(),**select_args())==['synthetic-0','synthetic-1','synthetic-3','synthetic-4']
    args=select_args();args['normal_sample_cap']=2
    assert select(rows,sessions(),**args)==['synthetic-3','synthetic-4']


def test_thirty_minutes_is_actual_time_across_halts_and_exact_left_endpoint_is_not_guessed():
    seg=[{'start':'2015-12-23T09:00:00+08:00','end':'2015-12-23T09:20:00+08:00'},
         {'start':'2015-12-23T11:00:00+08:00','end':'2015-12-23T11:20:00+08:00'}]
    args=select_args();args['anchor_timestamp']='2015-12-23T11:20:00+08:00'
    assert select(records(['09:05:00','09:11:00','10:00:00','11:10:00','11:20:00']),seg,**args)==['synthetic-1','synthetic-3','synthetic-4']
    with pytest.raises(ValueError,match='left thirty-minute'):
        select(records(['09:10:00','11:20:00']),seg,**args)


def test_minute_bars_missing_caps_anchors_and_duplicate_timestamps_fail_closed():
    r=records(['09:00:00','11:10:00']);args=select_args()
    with pytest.raises(ValueError,match='no minute OHLC'):select(r,sessions(),**dict(args,basis='minute_ohlc'))
    with pytest.raises(ValueError,match='complete'):select(r,sessions(),**dict(args,complete_stream=False))
    with pytest.raises(ValueError,match='cap'):select(r,sessions(),**dict(args,normal_sample_cap=0))
    with pytest.raises(ValueError,match='explicit last'):select(r,sessions(),**dict(args,anchor_timestamp='2015-12-23T11:09:00+08:00'))
    with pytest.raises(ValueError,match='duplicate'):select(r+r,sessions(),**args)
    with pytest.raises(ValueError,match='defer'):select(r,sessions('11:09:59'),**args)


def test_2019_review_is_domestic_clause_comparison_not_full_attachment_or_closure():
    s=sources();r=audit(s);c=r['domestic_formula_comparison']
    assert len(c['clauses'])==8 and c['reviewed_clauses_match']
    assert not c['full_attachment_verified'] and not c['immediately_prior_2019_version_verified'] and not c['is_TWSE_closure_evidence']
    nifty=next(x for x in r['versions'] if x['id']=='nifty2016_amendment');assert nifty['publication_date']=='2016-09-29' and nifty['effective_date'] is None
    assert closure_rows([x for x in s if x['id']=='revision2019_attachment'],2019,'TAIEX')==[]
    assert r['coverage_observations']['domestic_legal_basis_lists_differ'] and not r['coverage_observations']['other_addition_removal_effective_dates_verified']


def test_metadata_mismatch_or_missing_original_never_certifies_domestic_clauses():
    s=copy.deepcopy(sources());next(x for x in s if x['id']=='revision2019_attachment')['domestic_calculation_signature']['window']='changed'
    assert not audit(s)['domestic_formula_comparison']['reviewed_clauses_match']
    assert not audit([])['domestic_formula_comparison']['reviewed_clauses_match']
    assert not audit([])['synthetic_boundary_examples']


def test_no_observed_outage_or_price_cases_are_created_by_successful_regressions():
    r=audit(sources());assert r['threshold_rule_evidence_complete']
    assert r['observed_outage_cases']==r['observed_individual_halt_cases']==r['market_prices_recomputed']==0
    assert all(x['synthetic_only'] for x in r['synthetic_boundary_examples'])
    assert not r['price_recalculation_certified'] and not r['full_historical_version_chain_certified']
    assert decide([],**case())['status']=='rule_evidence_missing'
