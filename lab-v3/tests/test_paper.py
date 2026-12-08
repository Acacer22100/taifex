import pytest
from mel.paper import check_entry,settle_position,mark_to_market,screen,CATALOG

def intent():return {'issued_at':'2026-12-07T16:00:00+08:00','risk_action':'PAPER_CANDIDATE','distribution_validated':True,'fee_per_contract':10,'tax_rate':0,'slippage_points':.1,'legs':[{'contract':'202612','expiry':'2026-12-16','strike':100,'kind':'C','quantity':1,'premium':5}]}
def quote():return {('202612',100,'C'):{'quote_timestamp':'2026-12-07T16:00:10+08:00','received_at':'2026-12-07T16:00:11+08:00','bid':4.9,'ask':5.1,'bid_size':2,'ask_size':2,'listed':True,'tradable_session':True}}

def test_later_quotes_only_and_no_daily_close_fills():
    i=intent();q=quote();r=check_entry(i,q,'2026-12-07T16:00:15+08:00');assert r['action']=='OPEN_PAPER' and r['fills'][0]['premium']==5.1
    q[('202612',100,'C')]['quote_timestamp']='2026-12-07T15:59:59+08:00'
    assert 'quote_not_after_prediction' in check_entry(i,q,'2026-12-07T16:00:15+08:00')['reasons']
    q[('202612',100,'C')]['quote_timestamp']=None
    assert check_entry(i,q,'2026-12-07T16:00:15+08:00')['action']=='NO_TRADE'

def test_depth_cost_and_risk_fail_closed():
    q=quote();q[('202612',100,'C')]['ask_size']=0;i=intent();i['fee_per_contract']=None
    r=check_entry(i,q,'2026-12-07T16:00:15+08:00');assert 'insufficient_displayed_depth' in r['reasons'] and 'cost_assumptions_missing' in r['reasons']
    i['risk_action']='NO_TRADE';assert 'risk_gate_not_passed' in check_entry(i,q,'2026-12-07T16:00:15+08:00')['reasons']

def test_settlement_requires_exact_official_product_contract_date():
    p=dict(intent(),multiplier=50,settlement_fee_per_contract=5,settlement_tax_rate=0)
    assert settle_position(p,[{'Close':999}])['net_pnl'] is None
    rows=[{'Contract':'TXO','ContractDeliveryMonth':'202612','TheFinalSettlementDay':'20261216','TheFinalSettlementPrice':'110'}]
    assert settle_position(p,rows)['net_pnl']==pytest.approx(230)
    p['legs'][0]['contract']='202612F3';assert settle_position(p,rows)['net_pnl'] is None

def test_calendar_mark_uses_observed_exit_premiums_and_roundtrip_costs():
    p=dict(intent(),multiplier=50,opened_at='2026-12-07T16:00:01+08:00');q=quote();q[('202612',100,'C')].update(bid=7,ask=7.2)
    result=mark_to_market(p,q,'2026-12-07T16:00:15+08:00')
    assert result['net_pnl']==pytest.approx(70)
    assert mark_to_market(p,q,'2026-12-08T16:00:15+08:00')['net_pnl'] is None

def test_all_requested_strategy_types_registered_without_fake_trades():
    c=screen({'chain':[]},100);assert len(c)==len(CATALOG)==12
    assert all(x['trades']==0 and x['executable'] is False for x in c)
