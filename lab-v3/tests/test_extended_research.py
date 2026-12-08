"""Isolated fixtures; none are exported as market observations."""
from datetime import date,timedelta
import numpy as np
import pandas as pd
import pytest
from mel.event_routes import implied_adjustments,reconstruct,seasonal_paths
from mel.path_research import block_paths,path_summary
from mel.surface import feasible_call_curve
from mel.diagnostics import holm,paired_block_interval,calibration,trade_metrics

def test_index_decomposition_reproduces_daily_compounding():
    a=implied_adjustments([100,99,101],[200,200,204.0404040404])
    assert a[0]==pytest.approx(.01)
    assert a[1]==pytest.approx(0,abs=1e-10)
    assert reconstruct(100,[1,1.02],[.01,0])==pytest.approx([100,99,100.98])
    with pytest.raises(ValueError):reconstruct(100,[1.01],[None])
    with pytest.raises(ValueError):reconstruct(100,[1.01],[1.1])

def test_seasonal_dividend_missing_history_never_becomes_zero():
    with pytest.raises(ValueError):seasonal_paths([],['2026-12-08'],20,1)
    dates=[str(date(2018,1,1)+timedelta(days=i)) for i in range(2500)]
    obs=[{'date':d,'adjustment':.001} for d in dates]
    v=seasonal_paths(obs,['2026-12-08','2026-12-09'],20,1)
    assert v.shape==(20,2) and np.allclose(v,.001)

def test_paths_use_contiguous_blocks_and_close_monitoring_only():
    history=np.arange(1,61,dtype=float)/10000
    paths=block_paths(history,100,10,20,5,7319)
    assert paths.shape==(20,11) and np.all(paths[:,0]==100)
    changes=np.diff(np.log(paths),axis=1)
    assert np.allclose(np.diff(changes[:,:5],axis=1),.0001)
    s=path_summary(paths,101)
    assert s['touch_monitoring']=='daily_close_only'
    assert s['intraday_touch_probability'] is None
    assert s['close_above_probability']>=s['endpoint_above_probability']
    with pytest.raises(ValueError):block_paths([.01,None],100,5,10,2,1)

def test_quote_curve_feasible_and_infeasible_are_separate():
    k=[80,90,100,110,120];m=[21,13,7,3,1]
    r=feasible_call_curve(k,np.array(m)-.1,np.array(m)+.1,100)
    assert r['status']=='feasible_within_daily_bid_ask'
    assert np.all(np.diff(r['fitted_calls'])<=1e-8)
    assert all(x['probability_mass']>=-1e-8 for x in r['interior_masses'])
    assert r['full_distribution'] is False and r['real_world_probability'] is False
    bad=feasible_call_curve([90,100,110],[5,8,1],[6,9,2],100)
    assert bad['status']=='infeasible_within_daily_bid_ask'
    assert bad['fitted_calls'] is None

def test_block_statistics_and_calibration_boundaries():
    assert holm([.01,.04,.03])==pytest.approx([.03,.06,.06])
    c=paired_block_interval([1]*100,[2]*100,block=10,seed=1)
    assert c['mean_loss_improvement']==1 and c['interval95']==[1,1]
    assert c['effective_blocks']==10
    c=calibration([0,1,1],[0,.5,1]);assert sum(x['n'] for x in c['bins'])==3
    with pytest.raises(ValueError):calibration([1],[1.1])

def test_trade_metrics_loss_streak_drawdown_and_empty_not_performance():
    m=trade_metrics([10,-20,-5,30],100)
    assert m['max_drawdown_fraction']==pytest.approx(25/110)
    assert m['worst_consecutive_losses']==2 and m['profit_factor']==pytest.approx(40/25)
    assert trade_metrics([],100)['win_rate'] is None

def test_dated_market_parsers_preserve_date_units_and_stock_universe():
    from mel.domains import parse_dated_market
    margin={'stat':'OK','date':'20261207','tables':[{'fields':['項目','前日餘額','今日餘額'],'data':[['融資(交易單位)','100','110']]}]}
    assert parse_dated_market(margin,'margin_dated')[0]['Date']=='2026-12-07'
    breadth={'stat':'OK','date':'20261207','tables':[{'fields':['類型','整體市場','股票'],'data':[['上漲(漲停)','1,000(10)','100(5)'],['下跌(跌停)','2,000(3)','50(2)']]}]}
    r=parse_dated_market(breadth,'breadth_dated')[0];assert r['上漲']==100 and r['下跌']==50 and r['universe']=='listed_stocks'
    with pytest.raises(ValueError):parse_dated_market({'stat':'no data'},'margin_dated')

def test_cbc_policy_observation_is_distinct_from_effective_date():
    from mel.domains import parse_cbc_policy
    html='<table><tr><th>調整日期</th><th>重貼現率</th><th>擔保放款融通利率</th><th>短期融通利率</th></tr><tr><td>2024/3/22</td><td>2</td><td>2.375</td><td>4.25</td></tr><tr><td>2027/1/1</td><td>9</td><td>9</td><td>9</td></tr></table>'
    r=parse_cbc_policy(html,'2026-12-08T15:00:00+08:00')[0]
    assert r['Date']=='2026-12-08' and r['effective_date']=='2024-03-22' and r['rediscount_rate']==2
    with pytest.raises(ValueError):parse_cbc_policy('<html>error</html>','2026-12-08T15:00:00+08:00')

def test_futures_expiry_target_cannot_be_called_daily_settlement_forecast():
    from mel.futures_models import eligible_target
    assert eligible_target('2026-12-07','2026-12-08','2026-12-16','2026-12-07T17:00:00+08:00')
    assert not eligible_target('2026-12-07','2026-12-16','2026-12-16','2026-12-07T17:00:00+08:00')
    assert not eligible_target('2026-12-07','2026-12-08','2026-12-16','2026-12-08T08:45:00+08:00')

def test_volatility_recursion_and_persistence_are_explicit():
    from mel.volatility import variance_filter,expected_variance,fit
    v,nextv=variance_filter([.1,-.1],.001,.1,.8,.2,initial=.01)
    assert v==pytest.approx([.01,.01]) and nextv==pytest.approx(.012)
    model={'next_daily_variance':.01,'omega':.001,'persistence':.9}
    assert expected_variance(model,5)==pytest.approx(.01)
    r=np.random.default_rng(7319).normal(0,.01,500);m=fit(r)
    assert 0<=m['persistence']<=.995 and m['next_daily_variance']>0 and m['converged']

def test_nominal_schedule_is_weekday_and_future_only():
    from mel.operations import next_runs
    assert next_runs('2026-12-11T19:00:00+08:00')[0]=='2026-12-14T06:20:00+08:00'

def test_volatility_holdout_poison_does_not_change_test_predictions():
    from mel.volatility import backtest
    p=np.exp(np.cumsum(np.random.default_rng(11).normal(0,.01,1300)))*100
    dates=[str(date(2019,1,1)+timedelta(days=i)) for i in range(len(p))]
    a=backtest(p,dates,'GARCH');p[-252:]*=50;b=backtest(p,dates,'GARCH')
    assert a['predictions']==b['predictions']
    assert all(r['target_date']<a['holdout_from'] for r in a['predictions'])

def test_adaptive_features_and_predictions_ignore_future_values():
    from mel.adaptive import SPECS,train_predict,design
    p=np.exp(np.cumsum(np.random.default_rng(12).normal(0,.01,1400)))*100
    spec=next(s for s in SPECS if s['id']=='regime_mixture');a=train_predict(p,1000,5,spec)
    p[1001:]*=50;b=train_predict(p,1000,5,spec)
    assert a==b and a['latest_training_label_index']<980
    spec=next(s for s in SPECS if s['id']=='normalized_momentum')
    assert 'risk_adjusted_r5' in design(p,spec) and 'trend_vol_interaction' in design(p,spec)

def test_final_history_parser_rejects_other_product_and_never_uses_close():
    from mel.settlement_models import parse_history
    html='<table class="table_f"><tr><th>最後結算日</th><th>契約月份</th><th>臺指選擇權 (TXO)</th></tr><tr><td>2026/12/04</td><td>202612F1</td><td>41094</td></tr><tr><td>2026/12/02</td><td>202612W1</td><td>41128</td></tr></table>'
    r=parse_history(html,'option');assert len(r)==2 and r[-1]['final_settlement']==41094 and r[-1]['target_type']=='official_final_index_settlement'
    with pytest.raises(ValueError):parse_history(html,'future')

def test_settlement_labels_keep_monthly_wednesday_friday_separate():
    from mel.settlement_models import training_labels,contract_class
    f=pd.DataFrame({'date':['2026-12-02','2026-12-03','2026-12-04'],'close':[100,101,999]})
    s=[{'Date':'2026-12-04','contract':'202612F1','kind':'option','final_settlement':102}]
    r=training_labels(f,s,1,'option')[0]
    assert r['return']==pytest.approx(102/101-1) and r['actual_final_settlement']==102
    assert contract_class('202612')=='monthly' and contract_class('202612W1')=='wednesday_weekly' and contract_class('202612F1')=='friday_weekly'

def test_svi_density_condition_and_fit_never_certify_unknown_tails():
    from mel.surface import svi_values,fit_svi
    k=np.linspace(-.2,.2,21);p=[.02,.03,-.1,0,.2];w,g=svi_values(k,p)
    assert np.all(w>0) and np.all(g>0)
    fit=fit_svi(k,w);assert fit['rmse_total_variance']<1e-4
    assert not fit['global_arbitrage_free_certified'] and not fit['model_quotes_are_market_quotes'] and not fit['tails_accepted_as_truth']

def test_calendar_diagnostic_rejects_decreasing_total_variance():
    from mel.surface import calendar_diagnostics
    def s(expiry,w):return {'date':'2026-12-07','session':'一般','contract':expiry,'expiry':expiry,'observed_iv_nodes':[{'log_moneyness':k,'total_variance':w} for k in [-.1,0,.1]]}
    r=calendar_diagnostics([s('2026-12-16',.04),s('2027-01-20',.02)])[0]
    assert r['decreasing_total_variance_nodes']==21 and not r['global_arbitrage_free_certified']

def test_history_source_circuit_breaker_preserves_failure_records(tmp_path,monkeypatch):
    import requests
    from mel import futures_history,core
    ledger=core.Ledger(tmp_path/'fixture.sqlite');calls=[]
    def failed(*args,**kwargs):calls.append(args);raise requests.Timeout('isolated fixture source outage')
    monkeypatch.setattr(requests,'get',failed);monkeypatch.setattr(futures_history,'Ledger',lambda:ledger)
    monkeypatch.setattr(futures_history,'ROOT',tmp_path);monkeypatch.setattr(futures_history.time,'sleep',lambda _:None)
    monkeypatch.setattr(core,'archive_raw',lambda:None)
    assert futures_history.collect(2006,'TX',max_requests=600)==3
    assert len(calls)==3 and len(ledger.records('source_failure'))==3
    assert ledger.records('resource_stop')[-1]['reason']=='three_consecutive_source_failures'
    assert (tmp_path/'data/ledger-parts/manifest.json').exists()
