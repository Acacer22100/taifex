"""Synthetic fixtures are isolated tests and never used as market observations."""
import sqlite3,json
from datetime import datetime
import numpy as np
import pytest
from mel.core import Ledger,digest
from mel.models import empirical,walk_forward,crps
from mel.calendar import Calendar,night_trade_date
from mel.derivatives import option_price,greeks,implied_vol,payoff,payoff_summary,dividend_impact,return_to_price_path,official_settlement
from mel.validation import promotion,risk_gate,champion_action,policy
from mel.stress import stress_portfolio

@pytest.fixture
def calendar():
    return Calendar([{'year':2026,'data':{'stat':'OK','data':[['2026-12-25','行憲紀念日','放假']]}}])

def test_append_duplicate_and_no_overwrite(tmp_path):
    db=Ledger(tmp_path/'a.sqlite');a=db.append('forecast','a',{'p':.2})
    assert db.append('forecast','a',{'p':.2})==a
    db.append('correction',a,{'p':.3})
    assert len(db.records('forecast'))==1 and db.records('forecast')[0]['p']==.2
    with pytest.raises(sqlite3.IntegrityError):db.db.execute('DELETE FROM events')
    with pytest.raises(sqlite3.IntegrityError):db.db.execute("UPDATE events SET payload='{}'")
    assert db.verify()['events']==2

def test_backup_restore(tmp_path):
    a=Ledger(tmp_path/'a.sqlite');a.append('x','x',{'source':'test_fixture'})
    a.backup(tmp_path/'b.sqlite');b=Ledger(tmp_path/'b.sqlite')
    assert a.verify()==b.verify()

def test_partitioned_ledger_restore_and_checksum(tmp_path):
    a=Ledger(tmp_path/'a.sqlite')
    for i in range(20):a.append('test_fixture',str(i),{'value':i})
    parts=a.export_archives(tmp_path/'parts',max_bytes=600)
    assert len(parts)>1
    b=Ledger(tmp_path/'b.sqlite');b.restore_archives(tmp_path/'parts')
    assert a.verify()==b.verify()
    p=tmp_path/'parts'/parts[0]['file'];p.write_bytes(b'corrupt fixture')
    c=Ledger(tmp_path/'c.sqlite')
    with pytest.raises(ValueError):c.restore_archives(tmp_path/'parts')

def test_manifest_head_failure_rolls_back_entire_restore(tmp_path):
    a=Ledger(tmp_path/'a.sqlite');a.append('fixture','a',{'value':1});a.export_archives(tmp_path/'parts')
    manifest=tmp_path/'parts/manifest.json';meta=json.loads(manifest.read_text('utf8'));meta['head']='f'*64;manifest.write_text(json.dumps(meta),encoding='utf8')
    b=Ledger(tmp_path/'b.sqlite')
    with pytest.raises(ValueError):b.restore_archives(tmp_path/'parts')
    assert b.verify()['events']==0

def test_export_head_uses_snapshot_even_when_another_writer_appends(tmp_path,monkeypatch):
    a=Ledger(tmp_path/'a.sqlite');a.append('fixture','a',{'value':1});old=a._export_snapshot
    def concurrent(directory,max_bytes,snapshot):
        writer=Ledger(tmp_path/'a.sqlite');writer.append('fixture','b',{'value':2});writer.db.close()
        return old(directory,max_bytes,snapshot)
    monkeypatch.setattr(a,'_export_snapshot',concurrent);parts=a.export_archives(tmp_path/'parts')
    b=Ledger(tmp_path/'b.sqlite');b.restore_archives(tmp_path/'parts')
    assert b.verify()['events']==1 and a.verify()['events']==2
    prior=(tmp_path/'parts'/parts[0]['file']).read_bytes()
    monkeypatch.setattr(a,'_export_snapshot',old);a.export_archives(tmp_path/'parts')
    assert (tmp_path/'parts'/parts[0]['file']).read_bytes()==prior
    c=Ledger(tmp_path/'c.sqlite');c.restore_archives(tmp_path/'parts');assert c.verify()['events']==2

def test_raw_archives_are_immutable_and_restore_original_bytes(tmp_path,monkeypatch):
    import gzip,hashlib
    from mel import core
    monkeypatch.setattr(core,'ROOT',tmp_path);raw=tmp_path/'data/raw';raw.mkdir(parents=True)
    def add(payload):
        sha=hashlib.sha256(payload).hexdigest();p=raw/(sha+'.gz');p.write_bytes(gzip.compress(payload,mtime=0));return p
    one=add(b'isolated source fixture one');core.archive_raw();first=next((tmp_path/'data/raw-archives').glob('*.zip'));old=first.read_bytes()
    two=add(b'isolated source fixture two');core.archive_raw();assert first.read_bytes()==old
    one.unlink();two.unlink();core.archive_raw()
    assert gzip.decompress(one.read_bytes())==b'isolated source fixture one' and gzip.decompress(two.read_bytes())==b'isolated source fixture two'

def test_calendar_holiday_and_ordinal(calendar):
    assert calendar.advance('2026-12-24',1)=='2026-12-28'
    assert calendar.expiry('202612')=='2026-12-16'
    assert calendar.expiry('202612F2')=='2026-12-11'
    with pytest.raises(ValueError):calendar.advance('2026-12-31',1)

def test_night_session_monday_belongs_to_tuesday(calendar):
    assert night_trade_date('2026-12-07T21:00:00+08:00',calendar)=='2026-12-08'
    assert night_trade_date('2026-12-08T01:00:00+08:00',calendar)=='2026-12-08'
    assert night_trade_date('2026-12-05T01:00:00+08:00',calendar)=='2026-12-07'

def test_night_and_close_calendar_normalize_utc_and_reject_closed_starts(calendar):
    assert night_trade_date('2026-12-07T13:00:00+00:00',calendar)=='2026-12-08'
    assert calendar.expected_close_date(datetime.fromisoformat('2026-12-07T09:00:00+00:00'))=='2026-12-07'
    with pytest.raises(ValueError):night_trade_date('2026-12-05T22:00:00+08:00',calendar)
    with pytest.raises(ValueError):calendar.expected_close_date(datetime.fromisoformat('2026-12-07T17:00:00'))

@pytest.mark.parametrize('h',[1,5,20])
def test_distribution_consistency(h):
    p=np.exp(np.cumsum(np.random.default_rng(1).normal(0,.01,1000)))*100
    f=empirical(p,h);s=np.array(f['endpoint_samples'])
    assert f['p_up']+f['p_down']+f['p_flat']==pytest.approx(1)
    assert f['expected_price']==pytest.approx(np.mean(s))
    assert f['expected_return']==pytest.approx(f['expected_price']/p[-1]-1)
    q=list(f['quantiles'].values());assert q==sorted(q)
    assert f['touch_probability'] is None

def test_missing_not_neutral():
    with pytest.raises(ValueError):empirical([100,101],20)

@pytest.mark.parametrize('model',['BS','Black76'])
def test_put_call_parity_and_iv_roundtrip(model):
    from math import exp
    s,k,t,r,v,q=100,103,.7,.03,.26,.01
    c=option_price(s,k,t,r,v,'C',q,model);p=option_price(s,k,t,r,v,'P',q,model)
    expected=s*exp(-q*t)-k*exp(-r*t) if model=='BS' else exp(-r*t)*(s-k)
    assert c-p==pytest.approx(expected,abs=1e-10)
    assert implied_vol(c,s,k,t,r,'C',q,model)==pytest.approx(v,abs=1e-9)
    assert implied_vol(200,s,k,t,r,'C',q,model) is None

@pytest.mark.parametrize('kind',['C','P'])
@pytest.mark.parametrize('model',['BS','Black76'])
def test_greeks_against_independent_finite_difference(kind,model):
    s,k,t,r,v=100,105,.5,.02,.3;g=greeks(s,k,t,r,v,kind,model=model);e=.01
    def f(z):return option_price(z,k,t,r,v,kind,model=model)
    assert g['delta']==pytest.approx((f(s+e)-f(s-e))/(2*e),abs=1e-6)
    assert g['gamma']==pytest.approx((f(s+e)-2*f(s)+f(s-e))/(e*e),abs=1e-6)
    ve=(option_price(s,k,t,r,v+1e-5,kind,model=model)-option_price(s,k,t,r,v-1e-5,kind,model=model))/(2e-5)*.01
    assert g['vega_per_1pct']==pytest.approx(ve,rel=1e-6)

def test_expiry_and_invalid_prices():
    assert option_price(110,100,0,.02,.3)==10
    assert option_price(90,100,0,.02,.3,'P')==10
    with pytest.raises(ValueError):option_price(-1,100,.5,0,.2)
    with pytest.raises(ValueError):option_price(100,100,.5,0,.2,'bad')

def spread():return [{'kind':'C','strike':100,'premium':8,'quantity':1},{'kind':'C','strike':110,'premium':3,'quantity':-1}]

def test_multileg_costs_bounds_and_breakeven():
    s=payoff_summary(spread(),50,fee=10,slippage=.1)
    assert s['max_profit']==220 and s['max_loss']==280
    assert s['breakevens']==pytest.approx([105.6])
    assert payoff([0,100,110,100000],spread(),50,10,0,.1).tolist()==[-280,-280,220,220]

def test_tax_and_no_calendar_spread_shortcut():
    leg=[{'kind':'P','strike':100,'premium':5,'quantity':1,'expiry':'2026-12-16'}]
    assert payoff([100],leg,50,10,.001,.1)[0]==pytest.approx(-265.25)
    with pytest.raises(ValueError):payoff([100],leg+[dict(leg[0],expiry='2027-01-20')],50)

def test_unlimited_short_call_and_bounded_long_put():
    s=payoff_summary([{'kind':'C','strike':100,'premium':5,'quantity':-1}],50)
    assert s['unbounded_loss'] and s['max_loss'] is None
    p=payoff_summary([{'kind':'P','strike':100,'premium':5,'quantity':1}],50)
    assert p['max_profit']==4750 and p['max_loss']==250

def test_dividends_missing_and_compound_timing():
    event={'code':'2330','type':'cash','cash':10}
    d=dividend_impact(20000,[event],{},{});assert d['total_points'] is None
    d=dividend_impact(20000,[event],{'2330':.3},{'2330':1000});assert d['total_points']==60
    assert return_to_price_path([100,110,121],[0,5,0])==pytest.approx([100,105,115.5])
    with pytest.raises(ValueError):return_to_price_path([100,110],[0,None])

def test_reject_promote_rollback_are_distinct():
    e={'point_in_time_audit':True,'shadow_forward':True,'cost_and_regime_review':True,'calibration_passed':True,
       'stable_folds':True,'independent_review':True,'effective_forward_n':60,'relative_improvement':.03,'adjusted_pvalue':.01,'candidate':'fixture'}
    assert promotion({})['decision']=='reject'
    assert promotion(e)['decision']=='promote'
    assert champion_action('new','old',e,True)['champion']=='old'

def test_no_trade_missing_and_risk_exceedance():
    assert risk_gate({})['action']=='NO_TRADE'
    valid={k:True for k in ['data_fresh','valid_bid_ask','liquid','distribution_validated','edge_after_costs_positive','model_in_domain']}
    valid.update({k:0 for k in ['trade_risk','daily_loss','drawdown','margin_fraction','leverage','concentration','delta_fraction','gamma_loss_fraction','vega_loss_fraction','theta_loss_fraction','tail_loss_fraction','consecutive_losses']})
    assert risk_gate(valid)['action']=='PAPER_CANDIDATE'
    valid['leverage']=10;assert 'leverage' in risk_gate(valid)['reasons']
    assert risk_gate(valid)['live_trading'] is False

def test_stress_extremes_and_liquidity():
    s=stress_portfolio(100,spread(),50,.1,0,.2,100000,10000)
    assert len(s['scenarios'])>=28
    assert any(r.get('spot_move')==-.10 for r in s['scenarios'])
    assert any(r.get('name')=='liquidity_disappears' and r['exit_price'] is None for r in s['scenarios'])

def test_crps_deterministic_distribution():assert crps([5,5,5],7)==2

def test_zero_settlement_not_a_continuous_price():
    from mel.futures_history import continuous
    rows=[{'date':'2026-11-02','session':'一般','contract':'202611','settlement':0},
      {'date':'2026-11-02','session':'一般','contract':'202612','settlement':100},
      {'date':'2026-11-03','session':'一般','contract':'202612','settlement':102}]
    series,rolls=continuous(rows)
    assert series[0]['contract']=='202612' and series[0]['unadjusted']==100
    assert not rolls

def test_official_settlement_never_uses_close():
    rows=[{'Contract':'TXO','ContractDeliveryMonth':'202612F1','TheFinalSettlementDay':'20261204','TheFinalSettlementPrice':'41094','Close':'999'}]
    assert official_settlement(rows,'TXO','202612F1','2026-12-04')==41094
    assert official_settlement(rows,'TXO','202612F2','2026-12-04') is None

def test_stale_data_blocks_and_future_evaluation_is_append_only(tmp_path,calendar):
    import pandas as pd
    from mel.run import issue,verify_due
    db=Ledger(tmp_path/'a.sqlite')
    frame=pd.DataFrame({'date':['2026-12-04'],'close':[100.],'retrieved_at':['2026-12-07T16:00:00+08:00'],'source':['fixture'],'_id':['fixture']})
    result=issue(db,{'TAIEX':frame},calendar,datetime.fromisoformat('2026-12-07T17:00:00+08:00'))
    assert result['blocked'] and not db.records('forecast')
    f={'symbol':'TAIEX','horizon':1,'base_price':100,'base_date':'2026-12-07','target_date':'2026-12-08','target_type':'official_daily_close',
       'model':'fixture','issued_at':'2026-12-07T21:00:00+08:00','p_up':.6,'expected_price':101,'quantiles':{str(i):100+i for i in range(9)},'endpoint_samples':[98,100,102]}
    ident=db.append('forecast','fixture',f)
    frame=pd.DataFrame({'date':['2026-12-08'],'close':[102.],'_id':['fixture-realized']})
    assert verify_due(db,{'TAIEX':frame})==1
    assert verify_due(db,{'TAIEX':frame})==0
    assert db.records('forecast')[0]['_id']==ident

def test_walk_forward_purge_holdout_and_future_poison():
    rng=np.random.default_rng(2);p=np.exp(np.cumsum(rng.normal(0,.01,1500)))*100
    dates=[str(np.datetime64('2019-01-01')+np.timedelta64(i,'D')) for i in range(len(p))]
    a=walk_forward(p,dates,20)
    assert a['status']=='completed_exploratory'
    assert all(f['latest_train_label_date']<f['test_start'] for f in a['folds'])
    assert max(r['target'] for r in a['predictions'])<a['holdout']['from']
    starts=[np.datetime64(r['date']) for r in a['predictions']]
    assert all((b-a)/np.timedelta64(1,'D')>=20 for a,b in zip(starts,starts[1:]))
    p[-252:]*=20;b=walk_forward(p,dates,20)
    assert a['metrics']==b['metrics']
