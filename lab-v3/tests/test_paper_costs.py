import copy
from decimal import Decimal
import pytest
from mel.paper_costs import per_contract_tax,position_costs,SNAPSHOT,VERSION,validation_report
from mel.paper import settle_position,mark_to_market,check_entry


def position(qty=3,kind='C',strike=8650):
    return {'product':'TXO','legs':[{'contract':'202612','expiry':'2026-12-16','strike':strike,'kind':kind,'quantity':qty,'premium':175}],
      'multiplier':50,'fee_per_contract':0,'tax_rate':.001,'slippage_points':0,'settlement_fee_per_contract':0,'settlement_tax_rate':.00002,
      'opened_at':'2026-12-12T10:00:00+08:00','cost_rule_snapshot':SNAPSHOT}


def quotes(p,bid=215,ask=215):
    return {(x['contract'],x['strike'],x['kind']):{'bid':bid,'ask':ask,'quote_timestamp':'2026-12-12T10:00:20+08:00','received_at':'2026-12-12T10:00:21+08:00'} for x in p['legs']}


def final_rows(value='8750',contract='202612',day='20261216'):
    return [{'Contract':'TXO','ContractDeliveryMonth':contract,'TheFinalSettlementDay':day,'TheFinalSettlementPrice':value}]


def test_three_contracts_are_rounded_before_multiplication_and_each_side_separate():
    entry=per_contract_tax('437500','.00002',3);exit=per_contract_tax('537500','.00002',3)
    assert Decimal(entry['total'])==27 and Decimal(exit['total'])==33
    assert Decimal(entry['total'])+Decimal(exit['total'])==60
    assert Decimal(entry['unrounded_per_contract'])*3==Decimal('26.25')


@pytest.mark.parametrize('qty,expected',[(3,5940),(-3,-6060)])
def test_premium_exit_long_and_short_tax_each_event_without_netting(qty,expected):
    p=position(qty);r=mark_to_market(p,quotes(p),'2026-12-12T10:00:30+08:00')
    assert r['net_pnl']==expected and Decimal(r['cost_breakdown']['tax_total'])==60
    assert [Decimal(x['total']) for x in r['cost_breakdown']['tax_events']]==[27,33]
    assert not r['mark_is_execution'] and not r['actual_tax_paid_known']


@pytest.mark.parametrize('qty,expected',[(3,-11304),(-3,11196)])
@pytest.mark.parametrize('kind,strike',[('C',8650),('P',8850)])
def test_itm_cash_tax_uses_full_final_contract_amount_not_intrinsic(qty,expected,kind,strike):
    p=position(qty,kind,strike);r=settle_position(p,final_rows())
    assert r['status']=='settled' and r['net_pnl']==expected and Decimal(r['cost_breakdown']['tax_total'])==54
    tax=r['cost_breakdown']['tax_events'][1]
    assert Decimal(tax['amount_per_contract'])==437500 and Decimal(tax['total'])==27
    assert tax['event']=='cash_settlement_contract_amount' and r['cost_model_version']==VERSION


def test_otm_and_atm_do_not_invent_an_exercise_tax():
    for strike in [8750,8850]:
        r=settle_position(position(strike=strike),final_rows())
        assert r['net_pnl']==-26277 and r['cost_breakdown']['tax_events'][1]['status']=='not_exercised_nonpositive_intrinsic'
        assert Decimal(r['cost_breakdown']['tax_total'])==27


def test_opposite_legs_do_not_cancel_taxable_contracts_or_sides():
    p=position(1);p['legs'].append(dict(p['legs'][0],quantity=-1));r=mark_to_market(p,quotes(p),'2026-12-12T10:00:30+08:00')
    assert r['net_pnl']==-40 and len(r['cost_breakdown']['tax_events'])==4


def test_fee_and_slippage_assumptions_remain_separate_from_tax_and_unverified_tariffs():
    p=position();p.update(fee_per_contract=7,slippage_points='.1',settlement_fee_per_contract=4)
    r=settle_position(p,final_rows());c=r['cost_breakdown']
    assert Decimal(c['explicit_fee_total'])==33 and Decimal(c['slippage_assumption_total'])==15 and Decimal(c['tax_total'])==54
    assert r['net_pnl']==-11352 and not c['actual_fees_paid_known'] and not c['exchange_and_broker_fees_separately_verified']


@pytest.mark.parametrize('raw',['0.01','0.49','0.5','0.99','1'])
def test_unresolved_low_amount_order_returns_unknown_not_assumed_zero_or_normalized(raw):
    r=per_contract_tax(raw,1,3);assert r['status']=='low_amount_order_unverified' and r['total'] is None


def test_half_up_above_low_boundary_is_not_bankers_rounding():
    assert Decimal(per_contract_tax('2.5',1,3)['total'])==9
    assert Decimal(per_contract_tax('1.01',1,3)['total'])==3
    assert Decimal(per_contract_tax(0,1,3)['total'])==0


def test_low_or_missing_tax_cost_does_not_turn_into_a_reported_net_pnl():
    p=position();p['legs'][0]['premium']=15
    assert settle_position(p,final_rows())['net_pnl'] is None
    p=position();p['settlement_tax_rate']=None
    assert settle_position(p,final_rows())['net_pnl'] is None
    p=position();p['fee_per_contract']=None
    assert mark_to_market(p,quotes(p),'2026-12-12T10:00:30+08:00')['net_pnl'] is None


def test_missing_snapshot_past_date_unknown_product_multiplier_and_rate_stay_unverified():
    for change in [{'cost_rule_snapshot':None},{'opened_at':'2013-04-01T10:00:00+08:00'},{'product':'STOCK_OPTION'},{'multiplier':10},{'tax_rate':.002}]:
        p=position();p.update(change);r=position_costs(p,settlement_index=8750);assert r['net_pnl'] is None
    p=position();p['opened_at']='2026-12-11T23:30:00+00:00'
    assert position_costs(p,settlement_index=8750)['status']=='calculated'  #Taipei12/12.


def test_invalid_amounts_and_nonintegral_counts_are_not_silently_rounded():
    for amount,rate,q in [('NaN',.001,3),(100,-1,3),(100,.001,1.5),(100,.001,True)]:
        with pytest.raises(ValueError):per_contract_tax(amount,rate,q)


def test_official_settlement_identity_and_quote_freshness_checks_are_preserved():
    p=position();assert settle_position(p,final_rows(contract='202611'))['net_pnl'] is None
    assert settle_position(p,final_rows(day='20261215'))['net_pnl'] is None
    assert mark_to_market(p,quotes(p),'2026-12-13T10:00:30+08:00')['net_pnl'] is None


def test_report_is_synthetic_and_does_not_claim_complete_or_actual_cost_acceptance():
    r=validation_report();assert r['source_artifacts_verified'] and r['synthetic_only'] and not r['actual_tax_paid_known'] and not r['full_cost_acceptance']
    assert not r['historical_2008_2013_originals_obtained']


def test_missing_protected_tax_sources_never_produce_a_verified_cost(monkeypatch,tmp_path):
    import mel.paper_costs as costs
    monkeypatch.setattr(costs,'ROOT',tmp_path)
    assert not costs.tax_evidence_verified()
    assert position_costs(position(),settlement_index=8750)['status']=='tax_sources_unverified'
