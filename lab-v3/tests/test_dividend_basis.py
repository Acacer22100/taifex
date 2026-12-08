"""Synthetic fixtures are formula checks, never market observations."""
import math
import pytest
from mel.dividend_basis import parse_weights, parse_prices, build

AT='2026-12-08T21:00:00+08:00'

def sources():
    return {
      'index_dividend_anchor':{'_id':'anchor','retrieved_at':AT,'metadata':{'anchor_date':'2026-11-30','index_close':1000,'weight_sum':1},
        'rows':[{'Code':'2330','Date':'2026-11-30','weight':.4,'close':100},
                {'Code':'2317','Date':'2026-11-30','weight':.6,'close':200}]},
      'dividends':{'_id':'divs','retrieved_at':AT,'rows':[
        {'Code':'2330','Name':'fixture','Date':'1151209','Exdividend':'息','CashDividend':'2'},
        {'Code':'2317','Name':'fixture','Date':'1151210','Exdividend':'權息','CashDividend':'1'},
        {'Code':'2330','Name':'fixture','Date':'1151208','Exdividend':'息','CashDividend':'3'},
        {'Code':'2330','Name':'fixture','Date':'1151211','Exdividend':'息','CashDividend':'4'},
        {'Code':'0050','Name':'fund','Date':'1151209','Exdividend':'息','CashDividend':'100'}]}}

def calculate(ds=None,**overrides):
    import pandas as pd
    frames={'TAIEX':pd.DataFrame([{'date':'2026-12-08','close':1100}])}
    future=dict(date='2026-12-08',product='TX',contract='202612',expiry='2026-12-10',session='一般',settlement=1110)
    future.update(overrides)
    return build(ds or sources(),frames,[future],at=AT)

def test_month_end_anchor_and_each_ex_date_in_carry_identity():
    r=calculate();c=r['contracts'][0]
    # Same-date S0*w0/P0: use 1000, never substitute today's 1100.
    assert c['announced_cash_points_estimate']==pytest.approx(11)
    assert c['priced_events']==2 and c['eligible_events']==2
    assert c['unannounced_dividend_points'] is None
    zero=c['rate_scenarios'][0]
    assert zero['annual_rate']==0 and zero['carry_points']==0
    assert zero['residual_points']==pytest.approx(21)
    s=c['rate_scenarios'][1];rte=s['annual_rate']
    assert s['carry_points']==pytest.approx(1100*math.expm1(rte*2/365))
    assert s['dividend_future_value_points']==pytest.approx(8*math.exp(rte/365)+3)
    assert 10==pytest.approx(s['carry_points']-s['dividend_future_value_points']+s['residual_points'])
    assert not c['executable'] and not r['route_c_formal_enabled']

def test_missing_cash_or_price_retains_partial_sum_but_not_complete_total():
    ds=sources();ds['dividends']['rows'][0]['CashDividend']=''
    r=calculate(ds);c=r['contracts'][0]
    assert c['announced_cash_points_estimate'] is None
    assert c['priced_component_points']==3
    assert c['coverage_fraction']==.5 and c['status']=='partial_estimate'
    assert c['rate_scenarios'][0]['dividend_future_value_points']==3
    assert c['rate_scenarios'][0]['dividend_input_scope']=='priced_announced_component_only'
    ds=sources();ds['index_dividend_anchor']['rows'][0]['close']=None
    assert calculate(ds)['contracts'][0]['announced_cash_points_estimate'] is None

@pytest.mark.parametrize('overrides',[
    {'session':'盤後'}, {'date':'2026-12-07'}, {'expiry':'2026-12-08'}, {'settlement':None}])
def test_no_night_stale_or_expired_contract_decomposition(overrides):
    c=calculate(**overrides)['contracts'][0]
    assert c['rate_scenarios']==[] and c['basis_points'] is None

def test_empty_announced_subset_is_distinct_from_unknown_total():
    ds=sources();ds['dividends']['rows']=[]
    c=calculate(ds)['contracts'][0]
    assert c['announced_cash_points_estimate']==0
    assert c['unannounced_dividend_points'] is None and c['total_expected_dividend_points'] is None
    assert c['coverage_fraction'] is None
    ds.pop('dividends')
    assert calculate(ds)['contracts'][0]['announced_cash_points_estimate'] is None

def test_availability_never_backdated_and_stale_anchor_is_blocked():
    ds=sources();ds['index_dividend_anchor']['retrieved_at']='2026-12-09T10:00:00+08:00'
    assert calculate(ds)['status']=='unavailable'
    ds=sources();ds['index_dividend_anchor']['metadata']['anchor_date']='2026-09-30'
    for r in ds['index_dividend_anchor']['rows']:r['Date']='2026-09-30'
    r=calculate(ds)
    assert r['status']=='stale' and r['contracts'][0]['rate_scenarios']==[]

def test_weights_schema_and_no_renormalization():
    html='<table><tr><th>市值佔大盤比重</th></tr><tr><td>1</td><td>2330</td><td>甲</td><td>40%</td><td>2</td><td>2317</td><td>乙</td><td>60%</td></tr></table>'
    rows=parse_weights(html,'2026-11-30',minimum_rows=2)
    assert {r['Code']:r['weight'] for r in rows}=={'2330':.4,'2317':.6}
    with pytest.raises(ValueError):parse_weights(html.replace('60%','30%'),'2026-11-30',minimum_rows=2)
    with pytest.raises(ValueError):parse_weights(html.replace('2317','2330'),'2026-11-30',minimum_rows=2)

def test_thousand_separated_ranks_preserve_every_constituent():
    html='<table><tr><th>市值佔大盤比重</th></tr>'+''.join(
      f'<tr><td>{rank:,}</td><td>{1000+rank}</td><td>fixture</td><td>{100/1003}%</td></tr>'
      for rank in range(1,1004))+'</table>'
    rows=parse_weights(html,'2026-11-30')
    assert len(rows)==1003 and rows[-1]['Code']=='2003'
    assert sum(r['weight'] for r in rows)==pytest.approx(1)

def test_weight_rank_gaps_and_duplicates_fail_even_when_weight_sum_looks_complete():
    html='<table><tr><th>市值佔大盤比重</th></tr><tr><td>1</td><td>2330</td><td>甲</td><td>40%</td><td>{rank}</td><td>2317</td><td>乙</td><td>60%</td></tr></table>'
    for rank in ['3','1','1,00']:
        with pytest.raises(ValueError):parse_weights(html.replace('{rank}',rank),'2026-11-30',minimum_rows=2)

def test_prices_select_named_table_fields_and_exact_date():
    j={'stat':'OK','date':'20261130','tables':[
      {'fields':['指數','收盤指數'],'data':[['發行量加權股價指數','1,000.00']]},
      {'fields':['證券名稱','收盤價','證券代號'],'data':[['甲','100','2330'],['乙','--','2317']]}]}
    index,prices=parse_prices(j,'2026-11-30')
    assert index==1000 and prices=={'2330':100,'2317':None}
    with pytest.raises(ValueError):parse_prices(j,'2026-11-27')

def test_duplicates_and_unmatched_members_cannot_silently_inflate_or_disappear():
    ds=sources();ds['dividends']['rows'].append(dict(ds['dividends']['rows'][0]))
    c=calculate(ds)['contracts'][0]
    assert c['announced_cash_points_estimate'] is None and c['priced_component_points']==3
    ds=sources();ds['dividends']['rows'][0]['Code']='9999'
    c=calculate(ds)['contracts'][0]
    assert c['announced_cash_points_estimate'] is None and c['eligible_events']==2

def test_unchanged_month_reuses_anchor_without_overwriting_observation(tmp_path):
    from mel.core import Ledger
    from mel.domains import save_dataset,latest
    from mel.dividend_basis import collect,WEIGHTS_URL,WEIGHT_DATE_URL
    ds=sources()['index_dividend_anchor'];ledger=Ledger(tmp_path/'fixture.sqlite')
    weights=[{'Code':str(i),'Name':'fixture','Date':'2026-11-30','weight':.002,'close':100} for i in range(1000,1500)]
    identity=save_dataset(ledger,'index_dividend_anchor',weights,at=AT,metadata=ds['metadata'])
    class Fetch:
        def __init__(self):self.calls=[]
        def get(self,url,key,**kwargs):
            self.calls.append(url)
            if url==WEIGHT_DATE_URL:return '<div>資料日期：2026/11/30</div>'
            if url==WEIGHTS_URL:return '<table><tr><th>市值佔大盤比重</th></tr>'+''.join(
              f'<tr><td>{n}</td><td>{r["Code"]}</td><td>fixture</td><td>0.2%</td></tr>' for n,r in enumerate(weights,1))+'</table>'
            raise AssertionError('unchanged anchor must not refetch historical prices')
    fetch=Fetch();r=collect(ledger,fetch)
    assert r['reused_anchor'] and r['record_id']==identity and len(fetch.calls)==2
    assert latest(ledger,'index_dividend_anchor')['retrieved_at']==AT

def test_dated_official_csv_replaces_lagging_day_feed_without_relabeling_night(tmp_path):
    from mel.run import futures_research
    from mel.core import Ledger
    from mel.calendar import Calendar
    import pandas as pd
    ledger=Ledger(tmp_path/'fixture.sqlite')
    row={'date':'2026-12-08','product':'TX','contract':'202612','session':'一般','close':1112,
      'settlement':1110,'volume':100,'open_interest':200,'bid':1111,'ask':1113}
    identity=ledger.append('futures_history_month','fixture',{'product':'TX','year':2026,'month':12,
      'retrieved_at':'2026-12-08T18:00:00+08:00','rows':[row]})
    raw={'Date':'20261207','Contract':'TX','ContractMonth(Week)':'202612','TradingSession':'一般',
      'SettlementPrice':'1000','Volume':'50','OpenInterest':'100'}
    ds={'futures':{'_id':'old-api','rows':[raw,dict(raw,TradingSession='盤後')]}}
    frames={'TAIEX':pd.DataFrame([{'date':'2026-12-08','close':1100}])}
    cal=Calendar([{'year':2026,'data':{'stat':'OK','data':[['2026-12-25','holiday']]}}])
    result=futures_research(ds,cal,frames,ledger)
    day=next(r for r in result if r['session']=='一般');night=next(r for r in result if r['session']=='盤後')
    assert day['date']=='2026-12-08' and day['basis_points']==10 and day['source_record_id']==identity
    assert day['data_source']=='TAIFEX futDataDown'
    assert night['date']=='2026-12-07' and night['basis_points'] is None
