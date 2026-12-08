"""Bounded resource checks, evidence-based health, and research capability inventory."""
from __future__ import annotations
from datetime import datetime,timedelta
import shutil,time
from .core import ROOT,now,write_json

def resource_check(ledger,policy,root=None):
    root=root or ROOT;data=root/'data';size=sum(p.stat().st_size for p in data.rglob('*') if p.is_file());free=shutil.disk_usage(root).free
    rec={'at':now(),'data_bytes':size,'limit_bytes':int(policy['research']['max_storage_mb']*1_000_000),'disk_free_bytes':free,
      'max_requests':policy['research']['max_requests'],'max_cycle_seconds':policy['research']['max_cycle_seconds'],'status':'ok','reasons':[]}
    if size>rec['limit_bytes']:rec['reasons'].append('configured_storage_budget_exceeded')
    if free<100_000_000:rec['reasons'].append('less_than_100MB_disk_headroom')
    if rec['reasons']:rec['status']='stop_nonessential_research';ledger.append('resource_stop',now(),rec)
    write_json(root/'reports/resource-status.json',rec)
    return rec

def next_runs(at):
    # Nominal cron times, not a promise about GitHub's queueing delay.
    times=[];current=datetime.fromisoformat(at)
    for offset in range(8):
        d=current+timedelta(days=offset)
        if d.weekday()>4:continue
        for hour in [6,16,18]:
            t=d.replace(hour=hour,minute=20,second=0,microsecond=0)
            if t>current:times.append(t.isoformat())
    return sorted(times)[:3]

def evolution_inventory(ledger,data):
    definitions=[
      ('L1','權重進化','preset ensemble mixture weights; no holdout tuning','adaptive_experiment'),
      ('L2','因子進化','registered price / ten-domain hypotheses and factor ablation','factor_registry'),
      ('L3','觀察週期進化','252/756/1260 training-window candidates; separate 1/5/20 targets','adaptive_experiment'),
      ('L4','特徵工程進化','risk-normalized momentum and interaction transforms; no arbitrary code generation','adaptive_experiment'),
      ('L5','模型演算法進化','Ridge / Logistic / RF; bounded fixed candidates','experiment'),
      ('L6','市場狀態辨識','training-only volatility threshold / fixed regime mixture challenger','adaptive_experiment'),
      ('L7','資料來源及品質','official adapters; freshness flags and source failures retained','snapshot'),
      ('L8','預測拆解方法','direct price / total return / seasonal adjustment route C shadow','route_c_shadow'),
      ('L9','AI分析及Prompt','versioned provider contract and prompt registry; no configured paid API','ai_prompt_registry'),
      ('L10','價格分布及波動模型','empirical / block paths / GARCH / GJR shadow competition','volatility_shadow'),
      ('L11','策略及風險配置','bounded strategy catalog; quote/cost/risk gates; no live entries','paper_decision'),
      ('L12','假設及實驗優先順序','deduplicated evidence-driven queue under unchanged compute limits','research_queue')]
    return [{'id':i,'name':name,'implementation':method,'evidence_count':len(ledger.records(kind)),
      'status':'adapter_ready_no_provider' if i=='L9' else 'partial_bounded_research_capability',
      'improvement_proven':False,'unrestricted_self_modification':False} for i,name,method,kind in definitions]

def run(ledger,frames,data,policy):
    from .diagnostics import calibration
    frame=frames.get('TAIEX');at=now();regime=None
    if frame is not None and len(frame)>252:
        import numpy as np
        p=frame.close.values;r=np.diff(np.log(p));history=[float(np.std(r[i-20:i])*np.sqrt(252)) for i in range(20,len(r),20)]
        vol=float(np.std(r[-20:])*np.sqrt(252));thresholds=np.quantile(history,[.33,.67]);regime={'at':at,'base_date':str(frame.iloc[-1].date),'vol20':vol,
          'volatility_regime':'low' if vol<thresholds[0] else 'high' if vol>thresholds[1] else 'middle',
          'trend':'above_60_session_mean' if p[-1]>np.mean(p[-60:]) else 'below_60_session_mean',
          'threshold_history_end':str(frame.iloc[-1].date),'forward_value_verified':False}
        ledger.append('regime_snapshot',regime['base_date'],regime)
    prompts=[{'provider':p,'version':'hypothesis-template-v1','required_inputs':['timestamped source text','source_hash','cutoff'],
      'output_contract':{'hypothesis':'text','source_ids':'list','market_numbers':'must cite input; never invented','future_outcome':'forbidden'},
      'network_execution_enabled':False,'reason':'no configured provider; core research remains operational'} for p in ['ChatGPT','Gemini','Claude','local_open_source']]
    ledger.append('ai_prompt_registry','hypothesis-template-v1',{'providers':prompts})
    queue=[]
    priorities=[('date_quality','fix dated margin/breadth availability','source_missing_dates'),('forward_multidomain','accumulate real factor origins','mature_labels'),
      ('route_c','compare seasonal decomposition to direct baseline','paired_forward_labels'),('volatility','compare GARCH/GJR to HV/EWMA','paired_forward_variance'),
      ('Q_surface','evaluate quote feasibility, preserve unknown tails','synchronous_quotes'),('paper','paper execution and costs','licensed_timestamped_quotes')]
    for i,(key,hyp,dependency) in enumerate(priorities):
        rec={'id':key,'priority':i+1,'hypothesis':hyp,'dependency':dependency,'status':'awaiting_evidence','unrestricted_code_generation':False}
        ledger.append('research_queue',key,rec);queue.append(rec)
    recent=data.get('evaluations',[])[-60:];warnings=[]
    if len(recent)<20:warnings.append('insufficient_nonoverlapping_forward_data_for_degradation_decision')
    # Cohorts are not mixed into a model ranking or automatic rollback statistic.
    return {'at':at,'resource':resource_check(ledger,policy),'nominal_next_runs_taipei':next_runs(at),'schedule_delay_possible':True,
      'regime':regime,'evolution_capabilities':evolution_inventory(ledger,data),'research_queue':queue,'ai_providers':prompts,
      'model_monitor':{'warnings':warnings,'automatic_promotion':False,'live_trading':False},
      'external_paid_budget_twd':0,'immutable_policy':True}
