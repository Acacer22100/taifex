"""Non-overlapping, paired diagnostics. No statistic bypasses promotion policy."""
from __future__ import annotations
import numpy as np

def holm(pvalues):
    p=np.asarray(pvalues,float)
    if np.any(~np.isfinite(p)) or np.any((p<0)|(p>1)):raise ValueError('invalid p-value')
    order=np.argsort(p);out=np.empty(len(p));running=0.
    for rank,i in enumerate(order):
        running=max(running,(len(p)-rank)*p[i]);out[i]=min(1.,running)
    return out.tolist()

def paired_block_interval(candidate,baseline,block=5,seed=7319,draws=1000):
    a=np.asarray(candidate,float);b=np.asarray(baseline,float)
    if a.shape!=b.shape or a.ndim!=1 or len(a)<2 or not np.all(np.isfinite(a+b)):raise ValueError('paired finite losses required')
    block=max(1,min(int(block),len(a)));d=b-a;rng=np.random.default_rng(seed)
    starts=rng.integers(0,len(a),size=(draws,int(np.ceil(len(a)/block))))
    indices=(starts[:,:,None]+np.arange(block))%len(a);boot=d[indices.reshape(draws,-1)[:,:len(a)]].mean(axis=1)
    centered=boot-d.mean();p=(1+np.sum(np.abs(centered)>=abs(d.mean())))/(draws+1)
    return {'n':len(a),'block_length':block,'effective_blocks':len(a)//block,'mean_loss_improvement':float(d.mean()),
      'interval95':np.quantile(boot,[.025,.975]).tolist(),'pvalue_two_sided':float(p),
      'method':'paired circular moving-block bootstrap; fixed seed; small samples not promotion evidence'}

def calibration(actual,probabilities,bins=10):
    y=np.asarray(actual,float);p=np.asarray(probabilities,float)
    if y.shape!=p.shape or np.any(~np.isfinite(y+p)) or np.any((p<0)|(p>1)) or np.any((y!=0)&(y!=1)):raise ValueError('binary outcomes and probabilities required')
    out=[];ece=0.
    for i in range(bins):
        ix=(p>=i/bins)&(p<(i+1)/bins if i<bins-1 else p<=1);n=int(ix.sum())
        if not n:continue
        rate=float(y[ix].mean());mean=float(p[ix].mean());z=1.96;den=1+z*z/n
        mid=(rate+z*z/(2*n))/den;half=z*np.sqrt(rate*(1-rate)/n+z*z/(4*n*n))/den
        out.append({'lower':i/bins,'upper':(i+1)/bins,'n':n,'mean_probability':mean,'observed_frequency':rate,'wilson95':[float(mid-half),float(mid+half)]})
        ece+=n/max(1,len(p))*abs(rate-mean)
    return {'n':len(p),'bins':out,'ece':ece if len(p) else None,'method':'reliability bins with Wilson intervals; no automatic calibration approval'}

def nonoverlapping(rows):
    out=[];end=None
    for row in sorted(rows,key=lambda r:(r['base_date'],r['target_date'])):
        if end is None or row['base_date']>=end:out.append(row);end=row['target_date']
    return out

def trade_metrics(pnls,capital):
    p=np.asarray(pnls,float)
    if capital<=0 or np.any(~np.isfinite(p)):raise ValueError('finite P&L and positive capital required')
    if not len(p):return {'trades':0,'net_pnl':0.,'win_rate':None,'profit_factor':None,'max_drawdown_fraction':None,'evidence':'no completed paper trades'}
    equity=np.r_[capital,capital+np.cumsum(p)];peaks=np.maximum.accumulate(equity);draw=(peaks-equity)/peaks
    pos=p[p>0];neg=p[p<0];streak=worst=0
    for v in p:streak=streak+1 if v<0 else 0;worst=max(worst,streak)
    q=np.quantile(p,.05);std=p.std(ddof=1) if len(p)>1 else 0.;down=np.sqrt(np.mean(np.minimum(p,0)**2))
    return {'trades':len(p),'net_pnl':float(p.sum()),'cumulative_return':float(p.sum()/capital),'average_pnl':float(p.mean()),
      'win_rate':float(np.mean(p>0)),'average_win':float(pos.mean()) if len(pos) else None,'average_loss':float(neg.mean()) if len(neg) else None,
      'profit_factor':float(pos.sum()/-neg.sum()) if len(neg) else None,'profit_factor_unbounded':bool(len(pos) and not len(neg)),
      'sharpe_per_trade':float(p.mean()/std) if std else None,'sortino_per_trade':float(p.mean()/down) if down else None,
      'annualization':None,'max_drawdown_fraction':float(draw.max()),'es95_loss':float(-p[p<=q].mean()),
      'worst_trade':float(p.min()),'worst_consecutive_losses':worst,'capital':capital}

def forward_report(ledger):
    groups={};forecasts={r['_id']:r for r in ledger.records('forecast')}
    for e in ledger.records('evaluation'):
        f=forecasts[e['forecast_id']];key=(f['symbol'],f['horizon'],f['target_type'],f['model'])
        groups.setdefault(key,[]).append(dict(e,base_date=f['base_date'],target_date=f['target_date'],p_up=f['p_up'],up=int(e['actual_close']>f['base_price'])))
    out=[]
    for key,rows in groups.items():
        effective=nonoverlapping(rows)
        out.append({'symbol':key[0],'horizon':key[1],'target_type':key[2],'model':key[3],'raw_n':len(rows),'nonoverlapping_n':len(effective),
          'calibration':calibration([r['up'] for r in effective],[r['p_up'] for r in effective]),'brier':float(np.mean([r['brier'] for r in effective])),
          'coverage90':float(np.mean([r['coverage90'] for r in effective])),'mae_points':float(np.mean([abs(r['error_points']) for r in effective])),
          'promotion_claim':False})
    comparisons=[];base={e['forecast_id']:e for e in ledger.records('evaluation')}
    shadows={f['_id']:f for f in ledger.records('shadow_forecast')}
    for symbol,horizon in {(x['symbol'],x['horizon']) for x in ledger.records('shadow_evaluation')}:
        paired=[]
        for e in ledger.records('shadow_evaluation'):
            f=forecasts.get(e['baseline_forecast_id']);b=base.get(e['baseline_forecast_id'])
            sf=shadows.get(e['forecast_id']);same_bucket=False
            if sf and f:
                from datetime import datetime
                from .core import TPE
                same_bucket=datetime.fromisoformat(sf['issued_at']).astimezone(TPE).strftime('%Y-%m-%d %H')==datetime.fromisoformat(f['issued_at']).astimezone(TPE).strftime('%Y-%m-%d %H')
            if f and b and same_bucket and (e['symbol'],e['horizon'])==(symbol,horizon):paired.append(dict(e,base_date=f['base_date'],target_date=f['target_date'],baseline_brier=b['brier']))
        paired=nonoverlapping(paired)
        rec={'symbol':symbol,'horizon':horizon,'target':'direction_brier','n':len(paired),'status':'insufficient_paired_forward_history','promotion_allowed':False}
        if len(paired)>=20:
            rec.update(paired_block_interval([x['brier'] for x in paired],[x['baseline_brier'] for x in paired]));rec['status']='diagnostic_only'
        comparisons.append(rec)
    tested=[r for r in comparisons if 'pvalue_two_sided' in r]
    for row,p in zip(tested,holm([r['pvalue_two_sided'] for r in tested])):row['holm_pvalue']=p
    return {'groups':out,'paired_comparisons':comparisons,'ranking_policy':'separate symbol/horizon/target; non-overlapping origins only','automatic_promotion':False}
