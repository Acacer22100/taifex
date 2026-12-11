"""Observed unsecured-rate research scenarios alongside the unchanged zero-rate case."""
from __future__ import annotations
from math import log,log1p,isfinite
from datetime import date
from collections import Counter
import numpy as np
from .core import now
from .free_official import reference_rate,aware
from .derivatives import implied_vol,greeks

VERSION='observed-rate-pricing-v1'

def discount_from_simple(rate,t):
    if not isfinite(rate) or not isfinite(t) or t<0 or 1+rate*t<=0:raise ValueError('invalid simple-rate discount domain')
    return 1/(1+rate*t)

def choose_reference(datasets,base,expiry,at):
    failed=[]
    for key in ['taibor_rates','money_market_rates','overnight_rates']:
        r=reference_rate(datasets.get(key),base,expiry,at);r['source']=key
        if r['annual_rate'] is not None:return r
        failed.append({'source':key,'reason':r['reason']})
    return {'annual_rate':None,'status':'unavailable','reason':'no_observed_bracketing_rate','attempts':failed,'risk_free':False}

def option_scenarios(options,datasets,spot,at=None):
    at=at or now();groups={};count=0;states=[]
    for r in options.get('chain',[]):
        if r.get('first_observed_at') and aware(r['first_observed_at'])>aware(at):
            r['observed_rate_scenario']={'status':'unavailable','reason':'quote_not_yet_observed','iv':None,'greeks':None,'executable':False}
            continue
        if r.get('expiry'):groups.setdefault((r['date'],r['contract'],r['session'],r['expiry']),[]).append(r)
        else:r['observed_rate_scenario']={'status':'unavailable','reason':'expiry_unknown','iv':None,'greeks':None,'executable':False}
    for (d,contract,session,expiry),rows in groups.items():
        ref=choose_reference(datasets,d,expiry,at);t=(date.fromisoformat(expiry)-date.fromisoformat(d)).days/365-15/(24*60*365)
        base={'iv':None,'greeks':None,'rate_reference':ref,'risk_free':False,'executable':False,'quote_timestamp':None,
          'research_available_at':at,'interpretation':'hypothetical credit-rate scenario on dated closing quotes; not an executable or historical PIT quote'}
        if ref['annual_rate'] is None or t<=0:
            reason=ref.get('reason') if t>0 else 'expiry_or_close_time_boundary'
            for r in rows:r['observed_rate_scenario']=dict(base,status='unavailable',reason=reason)
            states.append({'date':d,'contract':contract,'session':session,'status':'unavailable','reason':reason});continue
        df=discount_from_simple(ref['annual_rate'],t);continuous=-log(df)/t;pairs={}
        for r in rows:
            if r.get('quote_valid_for_research'):pairs.setdefault(r['strike'],{})[r['kind']]=r
        forwards=[]
        for k,pair in pairs.items():
            if len(pair)!=2 or spot and abs(k/spot-1)>.08:continue
            c,p=pair['C'],pair['P'];f=k+((c['bid']+c['ask'])/2-(p['bid']+p['ask'])/2)/df
            if f>0:forwards.append(f)
        f=float(np.median(forwards)) if len(forwards)>=3 else None;valid=0
        for r in rows:
            result=dict(base,status='blocked_daily_quote_or_parity',discount_factor=df,continuous_equivalent_rate=continuous,
              t_years=t,forward=f,day_count='calendar ACT/365 minus 15 minutes; daily-close timing assumption')
            if f and r.get('quote_valid_for_research'):
                iv=implied_vol((r['bid']+r['ask'])/2,f,r['strike'],t,continuous,r['kind'],model='Black76')
                if iv is not None and iv>0:
                    result.update(status='research_scenario',iv=iv,greeks=greeks(f,r['strike'],t,continuous,iv,r['kind'],model='Black76'));count+=1;valid+=1
            r['observed_rate_scenario']=result
        states.append({'date':d,'contract':contract,'session':session,'status':'research_scenario' if valid else 'blocked_daily_quote_or_parity',
          'iv_rows':valid,'parity_pairs':len(forwards),'rate_reference':ref})
    return {'version':VERSION,'at':at,'iv_rows':count,'groups':states,'group_status_counts':dict(Counter(s['status'] for s in states)),
      'original_zero_rate_fields_preserved':True,'formal_model_input_changed':False,'execution_enabled':False}

def carry_scenarios(basis,datasets,at=None):
    at=at or now();out=[];base_date=basis.get('base_date')
    for c in basis.get('contracts',[]):
        if c.get('session')!='一般' or not c.get('expiry') or not base_date or c['expiry']<=base_date:continue
        ref=choose_reference(datasets,base_date,c['expiry'],at)
        row={'product':c['product'],'contract':c['contract'],'base_date':base_date,'expiry':c['expiry'],'rate_reference':ref,
          'executable':False,'risk_free':False,'total_expected_dividend_points':None,'unannounced_dividend_points':None,
          'status':'unavailable','carry_points':None,'announced_dividend_future_value_points':None,'residual_points':None}
        if ref['annual_rate'] is not None and c.get('rate_scenarios') and c.get('basis_points') is not None:
            t=(date.fromisoformat(c['expiry'])-date.fromisoformat(base_date)).days/365;rate=ref['annual_rate'];df=discount_from_simple(rate,t)
            events=[e for e in basis.get('events',[]) if e.get('eligible_cash_event') and base_date<e['ex_date']<=c['expiry']]
            known=[e for e in events if e.get('cash_points_estimate') is not None]
            fv=sum(e['cash_points_estimate']*discount_from_simple(rate,(date.fromisoformat(e['ex_date'])-date.fromisoformat(base_date)).days/365)/df for e in known)
            carry=c['spot_close']*(1/df-1)
            row.update(status='partial_dividend_credit_rate_scenario',discount_factor=df,carry_points=carry,announced_dividend_future_value_points=fv,
              priced_announced_events=len(known),announced_events=len(events),residual_points=c['basis_points']-carry+fv,
              conditional_reference_price=c['spot_close']+carry-fv,announced_component_complete=len(known)==len(events),
              convention='flat maturity unsecured quote; simple ACT/365 discount at each ex-date, not a bootstrapped curve')
        out.append(row)
    return out

def run(options,datasets,spot,basis,at=None):
    at=at or now();report=option_scenarios(options,datasets,spot,at);report['carry_scenarios']=carry_scenarios(basis,datasets,at)
    report['limitations']=['信用拆款參考不是無風險零息曲線或本人資金成本','保留 r=0 原始 IV／Greeks，市場利率欄位為另列研究情境',
      '按已知期限單利轉等價折現，月份天數近似與盤後時點假設明列','未公告股利與缺係數部分仍未知，殘差不是套利訊號',
      '無同步報價時間戳記與深度；不得把目前取得的歷史資料當成當時可交易資訊']
    return report
