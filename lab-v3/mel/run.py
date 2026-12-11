from __future__ import annotations
import argparse,json,sys,time,shutil,gzip,sqlite3,platform
from pathlib import Path
from datetime import datetime,date,timedelta
import numpy as np,pandas as pd
from .core import Ledger,ROOT,now,TPE,num,day,digest,write_json,canonical,archive_raw,atomic_bytes
from .calendar import Calendar
from .models import empirical,walk_forward,metrics,crps,QUANTILES,shadow
from .derivatives import implied_vol,greeks,payoff,payoff_summary,dividend_impact
from .validation import policy,check_guards,promotion,risk_gate

def latest_datasets(ledger):
    out={}
    for r in ledger.records('dataset'):out[r['source']]=r
    return out

def price_frames(ledger):
    rows=ledger.records('price');out={}
    for symbol in ['TAIEX','TAIEX_TR']:
        selected=[r for r in rows if r['symbol']==symbol]
        if selected:
            frame=pd.DataFrame(selected).drop_duplicates('date',keep='last').sort_values('date').reset_index(drop=True)
            out[symbol]=frame
    return out

def verify_due(ledger,frames):
    count=0
    for pred in ledger.records('forecast'):
        if ledger.has_key('evaluation',pred['_id']):continue
        frame=frames.get(pred['symbol'])
        if frame is None:continue
        actual=frame.loc[frame.date==pred['target_date']]
        if actual.empty:continue
        # Never evaluate against a different target (settlement vs close).
        if pred['target_type']!='official_daily_close':continue
        close=float(actual.iloc[-1]['close']);ret=close/pred['base_price']-1;qs=np.array(list(pred['quantiles'].values()))
        prob=pred['p_up'];up=int(ret>0);samples=np.array(pred['endpoint_samples'])
        ledger.append('evaluation',pred['_id'],{'forecast_id':pred['_id'],'symbol':pred['symbol'],'horizon':pred['horizon'],
          'model':pred['model'],'issued_at':pred['issued_at'],'base_date':pred['base_date'],'target_date':pred['target_date'],
          'actual_close':close,'actual_price_record':actual.iloc[-1]['_id'],'verified_at':now(),
          'error_points':pred['expected_price']-close,'brier':(prob-up)**2,
          'log_loss':float(-np.log(max(prob if up else 1-prob,1e-8))),
          'crps_points':crps(samples,close),'coverage90':int(qs[1]<=close<=qs[7]),
          'pinball_points':float(np.mean(np.maximum(QUANTILES*(close-qs),(QUANTILES-1)*(close-qs)))),
          'research_type':'true_forward','immutable_original':True})
        count+=1
    return count

def issue(ledger,frames,cal,at=None):
    at=at or datetime.now(TPE)
    if at.tzinfo is None:raise ValueError('timezone required')
    at=at.astimezone(TPE);issued=[];blocked=[]
    for symbol,frame in frames.items():
        base=frame.iloc[-1];d=base['date']
        try:
            expected=cal.expected_close_date(at)
            if d!=expected:raise ValueError(f'stale/incomplete close: {d}, required {expected}')
            for h in [1,5,20]:
                target=cal.advance(d,h);key=f'{symbol}:{d}:T{h}:empirical-horizon-v1'
                if at.isoformat()>=target+'T09:00:00+08:00':raise ValueError('target session already started')
                if ledger.has_key('forecast',key):continue
                result=empirical(frame.close.values,h)
                result.update(symbol=symbol,contract=None,issued_at=at.isoformat(),data_cutoff=max(frame.retrieved_at),base_date=d,
                  target_date=target,target_type='official_daily_close',base_price=float(base['close']),
                  source_price_record=base['_id'],model_version='3.0.0',factor_version='price-only-v1',
                  dataset_hash=digest([list(frame.date),list(map(float,frame.close))]),
                  source_snapshot_ids=[r['_id'] for r in ledger.records('snapshot') if r['source']==base['source']][-1:],
                  calendar_version=cal.revisions,data_completeness={'price_history':len(frame),'dividends':'unknown','ten_domains_complete':False},
                  research_type='true_forward',publication_channel='append-only ledger and website export')
                identity=ledger.append('forecast',key,result);issued.append(identity)
                if not ledger.records('experiment_start'):ledger.append('experiment_start','first_formal_forecast',{'started_at':result['issued_at'],'first_forecast_id':identity,'duration_days':180,'continues_after_day180':True})
        except Exception as e:blocked.append({'symbol':symbol,'reason':str(e)})
    for b in blocked:ledger.append('forecast_block',now(),dict(b,at=now()))
    return {'new_forecasts':issued,'blocked':blocked}

def issue_shadows(ledger,frames):
    for pred in ledger.records('forecast'):
        key=pred['_id']+':ridge-logistic-shadow-v1'
        if ledger.has_key('shadow_forecast',key):continue
        at=now()
        first_target=next((f['target_date'] for f in ledger.records('forecast') if f['symbol']==pred['symbol'] and f['base_date']==pred['base_date'] and f['horizon']==1),None)
        if first_target is None or at>=first_target+'T09:00:00+08:00':continue
        frame=frames[pred['symbol']];frame=frame[frame.date<=pred['base_date']]
        try:
            s=shadow(frame.close.values,pred['horizon']);s.update(symbol=pred['symbol'],base_date=pred['base_date'],target_date=pred['target_date'],
              baseline_forecast_id=pred['_id'],base_price=pred['base_price'],issued_at=at,data_cutoff=max(frame.retrieved_at),research_type='true_forward_shadow',
              latest_train_label_date=frame.iloc[s['train_last_label_index']]['date'],historical_training_publication_audit=False)
            ledger.append('shadow_forecast',key,s)
        except ValueError as e:ledger.append('shadow_failure',key,{'error':str(e),'at':now()})

def verify_shadows(ledger,frames):
    for pred in ledger.records('shadow_forecast'):
        if ledger.has_key('shadow_evaluation',pred['_id']):continue
        actual=frames[pred['symbol']][frames[pred['symbol']].date==pred['target_date']]
        if actual.empty:continue
        ret=float(actual.iloc[-1]['close'])/pred['base_price']-1;prob=pred['direction_p_up']
        ledger.append('shadow_evaluation',pred['_id'],{'forecast_id':pred['_id'],'baseline_forecast_id':pred['baseline_forecast_id'],
          'symbol':pred['symbol'],'horizon':pred['horizon'],'model':pred['model'],'target_date':pred['target_date'],
          'actual_return':ret,'absolute_return_error':abs(ret-pred['amplitude_expected_return']),'brier':(prob-int(ret>0))**2,'verified_at':now(),'research_type':'true_forward_shadow'})

def option_research(datasets,cal,spot):
    candidates=[datasets[k] for k in ['options','options_dated'] if datasets.get(k,{}).get('rows')]
    chosen=max(candidates,key=lambda ds:max(day(r['Date']) for r in ds['rows']),default={})
    raw=chosen.get('rows',[]);rows=[];forward={};groups={}
    for r in raw:
        if r.get('Contract')!='TXO':continue
        try:expiry=cal.expiry(r['ContractMonth(Week)'])
        except ValueError:expiry=None
        bid,ask=num(r.get('BestBid')),num(r.get('BestAsk'));volume=num(r.get('Volume'));strike=num(r.get('StrikePrice'))
        good=bid is not None and ask is not None and bid>0 and ask>=bid and (ask-bid)/max((ask+bid)/2,1)<=.15 and volume is not None and volume>=1
        row={'date':day(r['Date']),'contract':r['ContractMonth(Week)'],'expiry':expiry,'session':r['TradingSession'],
          'strike':strike,'kind':'C' if r.get('CallPut')=='買權' else 'P','bid':bid,'ask':ask,'volume':volume,
          'open_interest':num(r.get('OpenInterest')),'settlement_price':num(r.get('SettlementPrice')),
          'close':num(r.get('Close')),'quote_valid_for_research':good,'executable':False,
          'quote_timestamp':None,'iv':None,'greeks':None,'expected_pnl':None,
          'quality':'daily closing quote; no quote timestamp or execution evidence'}
        row['source_record_id']=chosen.get('_id')
        row['first_observed_at']=chosen.get('retrieved_at')
        rows.append(row)
        if good and expiry and strike:
            groups.setdefault((row['date'],row['contract'],row['session']),{}).setdefault(strike,{})[row['kind']]=row
    for key,strikes in groups.items():
        fs=[]
        for k,pair in strikes.items():
            if len(pair)!=2:continue
            c,p=pair['C'],pair['P'];cm=(c['bid']+c['ask'])/2;pm=(p['bid']+p['ask'])/2
            if spot is not None and abs(k/spot-1)>.08:continue
            fs.append(k+cm-pm) # r=0 scenario; Q pricing input, not P forecast.
        if len(fs)>=3:forward[key]=float(np.median(fs))
    for row in rows:
        key=(row['date'],row['contract'],row['session']);f=forward.get(key)
        if f and row['quote_valid_for_research'] and row['expiry']:
            t=max(0,(date.fromisoformat(row['expiry'])-date.fromisoformat(row['date'])).days/365-15/(24*60*365))
            iv=implied_vol((row['bid']+row['ask'])/2,f,row['strike'],t,0,row['kind'],model='Black76')
            if iv:
                row['iv']=iv;row['greeks']=greeks(f,row['strike'],t,0,iv,row['kind'],model='Black76')
                row['forward_scenario']=f;row['pricing_assumption']='r=0; median put-call parity forward; Black76 forward Greeks; not calibrated P'
    # Discrete Q diagnostic only. Irregular strike spacing: change of slopes divided by cell width.
    qdiag=[]
    for key,strikes in groups.items():
        calls=sorted((k,(p['C']['bid']+p['C']['ask'])/2) for k,p in strikes.items() if 'C' in p)
        densities=[];violations=0
        for (ka,ca),(kb,cb),(kc,cc) in zip(calls,calls[1:],calls[2:]):
            curvature=2*((cc-cb)/(kc-kb)-(cb-ca)/(kb-ka))/(kc-ka)
            violations+=int(curvature<0 or cb>ca)
            densities.append({'strike':kb,'density_estimate':curvature})
        if densities:qdiag.append({'date':key[0],'contract':key[1],'session':key[2],'arbitrage_violations':violations,
          'status':'rejected_unsmoothed_Q' if violations else 'partial_Q_density_only_no_tail_mass',
          'probability_interpretation':'risk-neutral diagnostic, not real-world probability','nodes':densities})
    return {'chain':rows,'listed_contracts':sorted({r['contract'] for r in rows}),
      'rows':len(rows),'valid_daily_quotes':sum(r['quote_valid_for_research'] for r in rows),
      'iv_rows':sum(r['iv'] is not None for r in rows),'Q_diagnostics':qdiag,'executable_expected_values_enabled':False,
      'missing':['quote timestamps','execution evidence','validated contract-settlement P distributions','official rate history','historical specification audit']}

def futures_research(datasets,cal,frames,ledger=None):
    spotmap=dict(zip(frames.get('TAIEX',pd.DataFrame(columns=['date','close'])).date,frames.get('TAIEX',pd.DataFrame(columns=['date','close'])).close))
    out=[]
    for r in datasets.get('futures',{}).get('rows',[]):
        if r.get('Contract') not in ['TX','MTX','TMF']:continue
        d=day(r['Date']);settle=num(r['SettlementPrice']);s=spotmap.get(d)
        try:expiry=cal.expiry(r['ContractMonth(Week)'])
        except ValueError:expiry=None
        out.append({'date':d,'product':r['Contract'],'contract':r['ContractMonth(Week)'],'expiry':expiry,
          'session':r['TradingSession'],'last':num(r.get('Last')),'settlement':settle,
          'basis_points':float(settle-s) if settle is not None and s is not None and r['TradingSession']=='一般' else None,
          'volume':num(r['Volume']),'open_interest':num(r['OpenInterest']),'bid':num(r.get('BestBid')),'ask':num(r.get('BestAsk')),
          'executable':False,'prediction':None,'dividend_points':None,
          'data_source':'DailyMarketReportFut','source_record_id':datasets.get('futures',{}).get('_id')})
    # OpenAPI may lag a session. Prefer same-date official CSV rows already
    # acquired by the bounded real-contract history collector, without inventing quotes.
    base=max(spotmap,default=None)
    if ledger is not None and base:
        months={}
        for record in ledger.records('futures_history_month'):
            if (record['year'],record['month'])==(int(base[:4]),int(base[5:7])) and record['retrieved_at']<=now():months[record['product']]=record
        for product,record in months.items():
            current=[r for r in record['rows'] if r['date']==base and r['product']==product and r['session']=='一般']
            if not current:continue
            out=[r for r in out if not(r['product']==product and r['session']=='一般' and r['date']<=base)]
            for r in current:
                try:expiry=cal.expiry(r['contract'])
                except ValueError:expiry=None
                settle=num(r.get('settlement'));s=spotmap[base]
                out.append({'date':base,'product':product,'contract':r['contract'],'expiry':expiry,'session':'一般',
                  'last':num(r.get('close')),'settlement':settle,'basis_points':float(settle-s) if settle is not None else None,
                  'volume':num(r.get('volume')),'open_interest':num(r.get('open_interest')),'bid':num(r.get('bid')),'ask':num(r.get('ask')),
                  'executable':False,'prediction':None,'dividend_points':None,'data_source':'TAIFEX futDataDown',
                  'source_record_id':record['_id'],'first_observed_at':record['retrieved_at']})
    out.sort(key=lambda r:(r['product'],r['contract'],r['session'],r['date']))
    for group in {(r['product'],r['session'],r['date']) for r in out}:
        monthly=sorted([r for r in out if (r['product'],r['session'],r['date'])==group and len(r['contract'])==6],key=lambda r:r['contract'])
        for first,second in zip(monthly,monthly[1:]):
            if first['settlement'] is not None and second['settlement'] is not None:first['next_month_spread']=second['settlement']-first['settlement']
    return out

def research(ledger,frames,p,candidate_search=True):
    results=[];begin=time.monotonic()
    for symbol,frame in frames.items():
        for h in [1,5,20]:
            code_hash=digest((ROOT/'mel/models.py').read_text('utf8'))
            key=digest([symbol,h,list(frame.date),list(map(float,frame.close)),code_hash])
            prior=[r for r in ledger.records('backtest') if r.get('experiment_key')==key]
            if prior:results.append(prior[-1]);continue
            result=walk_forward(frame.close.values,list(frame.date),h)
            result.update(symbol=symbol,experiment_key=key,run_at=now(),seed=p['research']['seed'],research_type='historical_exploratory')
            ledger.append('backtest',key,result);results.append(result)
            if time.monotonic()-begin>p['research']['max_cycle_seconds']:break
    # Finite hypothesis search and ablation; deduplicate by data, hypothesis, and policy version.
    frame=frames.get('TAIEX');experiments=[]
    candidates=[('ridge',1,['r1','r5','r20','vol20','vol60','ma20']),('ridge',10,['r1','r5','r20']),
      ('ridge',10,['vol20','vol60','ma20']),('forest',10,['r1','r5','r20','vol20','vol60','ma20'])]
    if frame is not None and candidate_search:
        for algo,alpha,mask in candidates[:p['research']['max_candidates_per_cycle']]:
            if time.monotonic()-begin>p['research']['max_cycle_seconds']:break
            key=digest([list(frame.date),list(map(float,frame.close)),algo,alpha,mask,p['version'],digest((ROOT/'mel/models.py').read_text('utf8'))])
            old=[r for r in ledger.records('experiment') if r['experiment_key']==key]
            if old:experiments.append(old[-1]);continue
            t=time.monotonic();res=walk_forward(frame.close.values,list(frame.date),5,mask=mask,algorithm=algo,alpha=alpha)
            review=promotion({})
            rec={'experiment_key':key,'hypothesis':'價格動能與波動特徵是否具有樣本外增量價值','symbol':'TAIEX','horizon':5,
             'algorithm':algo,'alpha':alpha,'features':mask,'seed':7319,'dataset_version':digest([list(frame.date),list(map(float,frame.close))]),
             'model_version':'3.0.0','factor_version':digest(mask),'strategy_version':None,'started_at':now(),
             'seconds':time.monotonic()-t,'result':res,'independent_review':review,'status':'rejected_for_promotion',
             'failure_reason':review['reasons'],'next_research':'累積影子前瞻及發布時間稽核；禁止以本次歷史成績直接晉升'}
            ledger.append('experiment',key,rec);experiments.append(rec)
    return results,experiments

def build(run_research=False):
    ledger=Ledger();p=policy()
    from .operations import resource_check
    resources=resource_check(ledger,p)
    if resources['status']!='ok':raise RuntimeError('resource stop: '+','.join(resources['reasons']))
    deadline=time.monotonic()+p['research']['max_cycle_seconds']
    archive_raw();guards=check_guards(ledger);frames=price_frames(ledger);datasets=latest_datasets(ledger)
    from .futures_history import export as export_futures
    try:futures_history=export_futures(ledger)
    except Exception as e:
        futures_history={'status':'failed','error':str(e)};ledger.append('module_failure','futures_history',dict(futures_history,at=now()))
    cal=Calendar(ledger.records('calendar'));evaluation_count=verify_due(ledger,frames);issued=issue(ledger,frames,cal)
    calendar_records=ledger.records('calendar')
    write_json(ROOT/'reports/calendar-checkpoint.json',{'records':calendar_records})
    issue_shadows(ledger,frames);verify_shadows(ledger,frames)
    search_phase=len(ledger.records('research_cycle'))%2
    if run_research:backtests,experiments=research(ledger,frames,p,candidate_search=search_phase==0)
    else:backtests,experiments=ledger.records('backtest'),ledger.records('experiment')
    experiments=ledger.records('experiment')
    forecast_all=ledger.records('forecast');forecasts={}
    for row in forecast_all:forecasts[f"{row['symbol']}:T{row['horizon']}"]=row
    spot=float(frames['TAIEX'].iloc[-1]['close']) if 'TAIEX' in frames else None
    options=option_research(datasets,cal,spot);futures=futures_research(datasets,cal,frames,ledger)
    from .dividend_basis import build as build_dividend_basis
    source_checks={r['source']:r['retrieved_at'] for r in ledger.records('snapshot')}
    dividend_basis=build_dividend_basis(datasets,frames,futures,source_checks=source_checks,
      expected_date=cal.expected_close_date(datetime.now(TPE)))
    from .free_official import report as free_report
    from .intraday import report as intraday_report, reconcile
    from .issuer_dividends import run as issuer_report
    public_sources=free_report(ledger,datasets,frames,futures)
    intraday=intraday_report(ledger)
    intraday['daily_reconciliation']=reconcile(intraday,futures,options,datasets.get('block_trades_dated'))
    engineering=json.loads((ROOT/'config/engineering.json').read_text('utf8'))
    from .full_audit import report as full_audit_report
    full_audit=full_audit_report(ledger,cal) if engineering.get('full_audit_enabled') else None
    issuer_dividends=issuer_report(ledger,datasets,frames,futures,dividend_basis)
    from .rate_pricing import run as rate_pricing_report
    rate_pricing=rate_pricing_report(options,datasets,spot,dividend_basis)
    from .corporate_audit import run as corporate_report
    from .intraday_paths import run as trade_paths_report
    from .institution_audit import run as institution_report
    corporate_evidence=corporate_report(ledger,datasets)
    intraday_touch=trade_paths_report(ledger)
    institution_audit=institution_report(ledger,datasets,frames)
    divs=[]
    for r in datasets.get('dividends',{}).get('rows',[]):
        try:d=day(r['Date'])
        except (ValueError,KeyError):continue
        divs.append({'code':r['Code'],'name':r['Name'],'ex_date':d,'type':'cash' if r.get('Exdividend')=='息' else 'other',
          'cash':num(r.get('CashDividend')),'stock_ratio':num(r.get('StockDividendRatio')),
          'announcement_time':None,'first_observed_at':datasets['dividends']['retrieved_at'],'index_weight':None,'points':None,
          'asset_type':'ETF_or_fund' if r['Code'].startswith('00') else 'stock','revision_source':datasets['dividends']['_id']})
    coverage=[]
    for s,f in frames.items():
        returns=np.log(f.close/f.close.shift(1));largest=f.loc[returns.abs().nlargest(5).index,['date','close']].to_dict('records')
        coverage.append({'symbol':s,'first':f.iloc[0]['date'],'last':f.iloc[-1]['date'],'rows':len(f),'target_years':20,
          'observed_years':round((date.fromisoformat(f.iloc[-1]['date'])-date.fromisoformat(f.iloc[0]['date'])).days/365.25,2),
          'duplicate_dates':int(f.date.duplicated().sum()),'null_close':int(f.close.isna().sum()),'largest_moves_review':largest,
          'historical_publication_time_audit':False,'status':'exploratory_history; forward snapshots timestamped'})
        out=ROOT/'data/curated'/f'{s}.parquet';out.parent.mkdir(parents=True,exist_ok=True)
        f[['date','close','volume','source','retrieved_at','historical_publication_verified']].to_parquet(out,index=False)
    from .factors import compute as compute_factors
    from .domain_models import run as run_domain_model
    factor_report=compute_factors(ledger,datasets,frames,cal,options)
    domain_report=factor_report['domains']
    domain_models=run_domain_model(ledger,frames.get('TAIEX'),factor_report,p['research']['max_training_rows'])
    from .event_routes import run as run_event_routes
    from .path_research import run as run_paths
    from .surface import run as run_surface
    from .volatility import run as run_volatility
    from .diagnostics import forward_report
    event_routes=run_event_routes(ledger,frames,cal)
    path_research=run_paths(ledger,frames,cal,run_research and time.monotonic()<deadline)
    volatility_research=run_volatility(ledger,frames,cal,run_research and search_phase==0 and time.monotonic()<deadline,deadline)
    from .adaptive import run as run_adaptive
    adaptive_research=run_adaptive(ledger,frames.get('TAIEX'),cal,run_research and search_phase==1,deadline,p['research']['max_candidates_per_cycle'])
    if run_research:ledger.append('research_cycle',now(),{'at':now(),'phase':search_phase,'family':'price_4_plus_volatility_2' if search_phase==0 else 'adaptive_max_6','bounded_seconds':p['research']['max_cycle_seconds'],'candidate_cap':p['research']['max_candidates_per_cycle']})
    surface_research=run_surface(options)
    from .tail_scenarios import run as tail_report
    tail_scenarios=tail_report(surface_research)
    from .futures_models import run as run_futures_models
    futures_models=run_futures_models(ledger,cal)
    from .settlement_models import run as run_settlement_models
    settlement_research=run_settlement_models(ledger,datasets,frames,cal,options,run_research and time.monotonic()<deadline)
    risk=risk_gate({});ledger.append('paper_decision',now(),dict(risk,at=now(),reason='基準尚無前瞻優勢與成交證據；保留不交易'))
    sources=[]
    runs=ledger.records('collection_run');last_source_status=runs[-1].get('status',{}) if runs else {}
    free_runs=ledger.records('public_collection_run')
    if free_runs:last_source_status=dict(last_source_status,**free_runs[-1].get('status',{}))
    for source,ds in datasets.items():
        rows=ds['rows'];dates=[]
        if isinstance(rows,list):
            for r in rows:
                if isinstance(r,dict) and 'Date' in r:
                    try:dates.append(day(r['Date']))
                    except ValueError:pass
        sources.append({'source':source,'rows':len(rows),'retrieved_at':ds['retrieved_at'],'market_date':max(dates) if dates else None,
          'status':last_source_status.get(source,{}).get('status','stored'),'publication_time':None})
    start=ledger.records('experiment_start');start_at=start[0]['started_at'] if start else None
    days=(datetime.now(TPE)-datetime.fromisoformat(start_at)).days+1 if start_at else 0
    unique_bt={}
    for b in backtests:unique_bt[(b['symbol'],b['horizon'])]=b
    bt=list(unique_bt.values())
    from .taiwan_vix import public_state as vix_state
    taiwan_vix=vix_state(datasets.get('taiwan_vix'),cal=cal)
    write_json(ROOT/'reports/taiwan-vix-status.json',taiwan_vix)
    data={'title':'Market Evolution Lab V3.0','generated_at':now(),'maturity':'R1','live_trading':False,
      'maturity_reason':'基準前瞻開始累積；歷史發布時間未完成稽核；無策略優勢證據',
      'experiment':{'started_at':start_at,'day':days,'forecast_count':len(forecast_all),'evaluated_count':len(ledger.records('evaluation')),
        'duration_days':180,'milestone_reports':[r for r in [30,90,180] if days>=r]},
      'latest':{s:{'date':f.iloc[-1]['date'],'close':float(f.iloc[-1]['close']),'change':float(f.iloc[-1]['close']-f.iloc[-2]['close']) if len(f)>1 else None} for s,f in frames.items()},
      'taiwan_vix':taiwan_vix,'products':json.loads((ROOT/'config/products.json').read_text('utf8'))['products'],
      'calendar_checkpoint_hash':digest(calendar_records),
      'forecasts':list(forecasts.values()),'forecast_issue':issued,'history_coverage':coverage,'domains':domain_report,
      'factor_research':factor_report,'domain_models':domain_models,
      'event_routes':event_routes,'path_research':path_research,'volatility_research':volatility_research,'surface_research':surface_research,
      'forward_diagnostics':forward_report(ledger),
      'futures_models':futures_models,
      'adaptive_research':adaptive_research,
      'settlement_research':settlement_research,
      'sources':sources,'source_failures':ledger.records('source_failure')[-20:],'integrity':ledger.verify(),'guard_hashes':guards,
      'futures':futures,'futures_history':futures_history,'options':options,'dividends':divs,'dividend_total':None,
      'dividend_basis':dividend_basis,
      'public_sources':public_sources,'intraday_research':intraday,'issuer_dividends':issuer_dividends,
      'intraday_full_audit':full_audit,
      'rate_pricing_research':rate_pricing,
      'corporate_evidence':corporate_evidence,'intraday_touch_replay':intraday_touch,
      'tail_scenarios':tail_scenarios,'institution_audit':institution_audit,
      'routes':{'A':'direct price-index empirical forecast active','B':'direct total-return empirical forecast active','C':'seasonal index-adjustment shadow pipeline active; formal constituent decomposition unvalidated'},
      'backtests':bt,'evaluations':ledger.records('evaluation'),'shadow_forecasts':ledger.records('shadow_forecast'),
      'shadow_evaluations':ledger.records('shadow_evaluation'),'experiments':experiments,'champion':p['initial_champion'],
      'risk':risk,'policy':p,'storage_bytes':sum(f.stat().st_size for f in (ROOT/'data').rglob('*') if f.is_file()),
      'limitations':['日資料並非盤中即時行情','歷史發布時間未稽核，回測僅探索性','尚無成熟前瞻或可交易優勢','結算分布不以收盤分布替代','收盤路徑影子研究不代表盤中觸價機率','路線 C 為不確定指數調整估計；完整成分股股利拆解未完成','現行商品規格不得回填歷史','十大面向已建因子管線，完整資料與前瞻優勢仍未完成'],
      'strategy_results':[{'name':'不交易基準','trades':0,'net_pnl':0,'max_drawdown':0,'status':'active_safety_baseline'},
        {'name':'期貨與選擇權候選','trades':0,'net_pnl':None,'status':'blocked_pending_execution_and_distribution_validation'}],
      'runtime':{'python':platform.python_version(),'seed':7319,'policy_version':p['version'],'monthly_external_budget_twd':0}}
    from .paper import run as run_paper
    from .operations import run as run_operations
    data['paper_research']=run_paper(ledger,options,spot,datasets,risk)
    data['operations']=run_operations(ledger,frames,data,p)
    data['integrity']=ledger.verify()
    write_json(ROOT/'data/public.json',data)
    # JS data bundle keeps the deliverable usable from file:// as well as Pages.
    atomic_bytes(ROOT/'data/public.js',('window.MEL_DATA='+canonical(data)+';').encode('utf8'))
    for milestone in [30,90,180]:
        if days>=milestone and not ledger.has_key('milestone',str(milestone)):
            report={'day':milestone,'generated_at':now(),'forecasts':len(forecast_all),'evaluations':len(data['evaluations']),'maturity':data['maturity'],'promotion_claim':False}
            ledger.append('milestone',str(milestone),report);write_json(ROOT/f'reports/day-{milestone}.json',report)
    export=ROOT/'data/ledger.jsonl.gz'
    with gzip.open(export,'wt',encoding='utf8') as handle:
        for row in ledger.db.execute('SELECT * FROM events ORDER BY seq'):handle.write(canonical(dict(row))+'\n')
    ledger.export_archives(ROOT/'data/ledger-parts')
    backups=ROOT/'data/backups';backups.mkdir(exist_ok=True);backup=backups/'latest.sqlite';ledger.backup(backup)
    restored=Ledger(backup);check=restored.verify();restored.db.close()
    write_json(ROOT/'reports/backup-verification.json',check)
    write_json(ROOT/'reports/run-latest.json',{'at':now(),'new_evaluations':evaluation_count,'issue':issued,'integrity':data['integrity'],'backup_restored':True,'forward_performance':'pending'})
    print(json.dumps({'forecasts':len(forecast_all),'issued':issued,'coverage':coverage,'experiments':len(experiments),'integrity':data['integrity']},ensure_ascii=False),flush=True)
    return data

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--collect',action='store_true');parser.add_argument('--research',action='store_true');parser.add_argument('--vix-only',action='store_true');parser.add_argument('--public-only',action='store_true');parser.add_argument('--retry-public',action='store_true');a=parser.parse_args()
    if a.retry_public:
        if a.collect or a.research or a.vix_only or a.public_only:parser.error('--retry-public is a separate bounded refresh')
        from .core import Fetcher
        from .intraday import collect as collect_intraday
        from .full_audit import collect as collect_full_audit
        from .operations import resource_check
        p=policy();ledger=Ledger()
        if resource_check(ledger,p)['status']!='ok':raise RuntimeError('resource stop before bounded public retry')
        budget_path=ROOT/'reports/acquisition-budget.json';prior=json.loads(budget_path.read_text('utf8')) if budget_path.exists() else {}
        used=int(prior.get('requests',0));fetch=Fetcher(ledger,max(0,min(100,p['research']['max_requests']-used)))
        config=json.loads((ROOT/'config/engineering.json').read_text('utf8'))
        deadline=time.monotonic()+min(config.get('public_retry_seconds',480),p['research']['max_cycle_seconds'])
        cal=Calendar(ledger.records('calendar'))
        while fetch.count<fetch.max_requests and time.monotonic()<deadline:
            result=collect_intraday(ledger,fetch,cal,deadline)
            audit=collect_full_audit(ledger,fetch,cal,deadline) if config.get('full_audit_enabled') else {'status':'ready'}
            if result['status']=='ready' and audit['status']=='ready':break
            at=datetime.now(TPE)
            only_today=result.get('pending') and all(x['trade_date']==at.date().isoformat() for x in result['pending'])
            if not only_today or not 16<=at.hour<17 or time.monotonic()>deadline-30:break
            print('awaiting completed official day files; bounded retry',flush=True)
            time.sleep(min(30,max(0,deadline-time.monotonic()-1)))
        write_json(budget_path,{'at':now(),'requests':used+fetch.count,'limit':p['research']['max_requests'],'bounded_public_retry':True})
        ledger.db.close();build(False);return
    if a.public_only and (a.collect or a.research or a.vix_only):parser.error('--public-only is a separate bounded refresh')
    if a.vix_only:
        if a.collect or a.research:parser.error('--vix-only is a separate bounded refresh')
        from .taiwan_vix import collect as collect_vix
        from .core import Fetcher
        from .operations import resource_check
        vix_ledger=Ledger()
        if resource_check(vix_ledger,policy())['status']!='ok':raise RuntimeError('resource stop before VIX acquisition')
        collect_vix(vix_ledger,Fetcher(vix_ledger,4))
        vix_ledger.db.close()
        build(False);return
    if a.collect or a.public_only:
        from .operations import resource_check
        resources=resource_check(Ledger(),policy())
        if resources['status']!='ok':raise RuntimeError('resource stop before network acquisition')
        from .collect import collect
        acquisition_deadline=time.monotonic()+policy()['research']['max_cycle_seconds']
        used=collect() if a.collect else 0
        from .futures_history import collect as collect_futures
        remaining=policy()['research']['max_requests']-used
        for product,start in ([('MTX',datetime.now(TPE).year),('TMF',2024),('TX',2006)] if a.collect else []):
            if remaining<=0 or time.monotonic()>=acquisition_deadline:break
            remaining-=collect_futures(start,product,max_requests=remaining,deadline=acquisition_deadline)
        from .core import Fetcher
        from .free_official import collect as collect_public
        from .intraday import collect as collect_intraday
        public_ledger=Ledger();fetch=Fetcher(public_ledger,max(0,remaining));cal=Calendar(public_ledger.records('calendar'))
        collect_public(public_ledger,fetch,cal,acquisition_deadline)
        from .corporate_audit import collect as collect_corporate
        collect_corporate(public_ledger,fetch,acquisition_deadline)
        collect_intraday(public_ledger,fetch,cal,acquisition_deadline)
        if json.loads((ROOT/'config/engineering.json').read_text('utf8')).get('full_audit_enabled'):
            from .full_audit import collect as collect_full_audit
            collect_full_audit(public_ledger,fetch,cal,acquisition_deadline)
        write_json(ROOT/'reports/acquisition-budget.json',{'at':now(),'requests':policy()['research']['max_requests']-remaining+fetch.count,'limit':policy()['research']['max_requests']})
        public_ledger.db.close()
    build(a.research)

if __name__=='__main__':main()
