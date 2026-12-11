"""Descriptive first-touch replay on single-book trades, never executable paths."""
import io,re
import numpy as np
import pandas as pd
from .core import ROOT,now,atomic_bytes,write_json
from .full_audit import current_archives
from .calendar import Calendar

VERSION='single-book-touch-replay-v1'
THRESHOLDS=(.005,.01,.02)
SPLIT='2026-11-25'

def session_features(bars,prior_day_close=None):
    g=bars.sort_values('minute');values=g[['open','high','low','close']].to_numpy(float)
    if g.empty or not np.isfinite(values).all() or (values<=0).any():raise ValueError('finite positive trade bars required')
    if (g.high<g[['open','close','low']].max(axis=1)).any() or (g.low>g[['open','close']].min(axis=1)).any():raise ValueError('invalid OHLC')
    if g.minute.duplicated().any():raise ValueError('duplicate minute')
    base=float(g.iloc[0]['open']);out=[]
    for threshold in THRESHOLDS:
        up=g[g.high>=base*(1+threshold)];down=g[g.low<=base*(1-threshold)]
        u=str(up.iloc[0].minute) if len(up) else None;d=str(down.iloc[0].minute) if len(down) else None
        order='ambiguous_same_minute' if u and u==d else 'up_before_down' if u and d and u<d else 'down_before_up' if u and d else 'up_only' if u else 'down_only' if d else 'neither'
        out.append({'threshold':threshold,'up_touched':u is not None,'down_touched':d is not None,'up_first_minute':u,'down_first_minute':d,'order':order})
    times=pd.to_datetime(g.minute);gaps=times.diff().dt.total_seconds().to_numpy()[1:]
    changes=np.diff(np.log(g.close.to_numpy(float)))
    return {'reference_open':base,'close':float(g.iloc[-1]['close']),'native_trade_minutes':len(g),
      'adjacent_minute_rv':float(np.sum(changes[gaps==60]**2)),'gap_returns_excluded':int(np.sum(gaps>60)),
      'max_no_trade_gap_minutes':float(max(gaps)/60) if len(gaps) else None,
      'open_gap_from_previous_day_close':base/prior_day_close-1 if prior_day_close and prior_day_close>0 else None,
      'thresholds':out,'touch_resolution':'[minute, minute + 1 minute); no exchange sequence','executable':False}

def run(ledger,at=None):
    at=at or now();archives=current_archives(ledger,at);rows=[];previous={};pending=[];cal=Calendar(ledger.records('calendar'))
    for (family,d),archive in sorted(archives.items(),key=lambda x:x[0][1]):
        if family!='futures':continue
        bars=pd.read_parquet(ROOT/archive['minute_path'])
        if 'outright_volume' not in bars:pending.append(d);continue
        bars=bars[bars.outright_volume>0].copy()
        for field in ['open','high','low','close']:bars[field]=bars['outright_'+field]
        groups={key:g for key,g in bars.groupby(['product','contract','session'])}
        fronts={p:min((k[1] for k in groups if k[0]==p and re.fullmatch(r'\d{6}',k[1])),default=None) for p in ['TX','MTX','TMF']}
        for (product,contract,session),g in sorted(groups.items()):
            key=(product,contract);prior=previous.get(key);valid_prior=bool(prior and prior[0]==cal.advance(d,-1))
            feature=session_features(g,prior[1] if valid_prior else None)
            feature['gap_reference_trade_date']=prior[0] if valid_prior else None
            for threshold in feature.pop('thresholds'):
                rows.append(dict(feature,**threshold,trade_date=d,product=product,contract=contract,session=session,
                  earliest_observed_monthly=contract==fronts[product],historical_split='earlier' if d<=SPLIT else 'later',
                  source_archive_id=archive['_id'],available_at=archive['available_at']))
        # Update only after both sessions, so night opening compares the preceding same-contract day close.
        for (product,contract,session),g in groups.items():
            if session=='一般':previous[(product,contract)]=(d,float(g.sort_values('minute').iloc[-1]['close']))
    summary=[]
    if rows:
        frame=pd.DataFrame(rows);stream=io.BytesIO();frame.to_parquet(stream,index=False,compression='zstd')
        atomic_bytes(ROOT/'data/curated/intraday-touch-replay.parquet',stream.getvalue())
        selected=frame[frame.earliest_observed_monthly]
        for keys,g in selected.groupby(['product','session','threshold','historical_split']):
            summary.append(dict(zip(['product','session','threshold','historical_split'],keys),sessions=len(g),
              up_frequency=float(g.up_touched.mean()),down_frequency=float(g.down_touched.mean()),
              ambiguous_same_minute=int((g.order=='ambiguous_same_minute').sum()),
              mean_open_gap=float(g.open_gap_from_previous_day_close.mean()) if g.open_gap_from_previous_day_close.notna().any() else None))
    latest=max((r['trade_date'] for r in rows),default=None)
    result={'version':VERSION,'at':at,'status':'ready' if rows and not pending else 'parser_migration_pending',
      'audited_trade_dates':len({r['trade_date'] for r in rows}),'parser_pending_dates':pending,'all_contract_threshold_rows':len(rows),
      'summary':summary,'latest_front_rows':[r for r in rows if r['trade_date']==latest and r['earliest_observed_monthly']],
      'download_path':'data/curated/intraday-touch-replay.parquet','fixed_thresholds':list(THRESHOLDS),'fixed_split_date':SPLIT,
      'prospective_probability':None,'execution_enabled':False,'validation_type':'historical descriptive replay; both periods already historical',
      'limitations':['只用單式委託簿的實際成交，排除價差對價差分配腿價','同一分鐘雙向觸價不猜先後；首次觸價只有分鐘區間',
        '無成交不補值；間隔超過一分鐘的報酬不計入一分鐘 RV，也不斷言為斷線',
        '缺口只比較前一已保存日的同商品同契約日盤收盤，缺參考時保留未知',
        '彙總採該日最早可見月份，保留所有契約明細；既有歷史切分不是未見前瞻測試',
        '日間樣本相依且少，頻率不是前瞻觸價機率、停損成交或報價紙上交易']}
    write_json(ROOT/'reports/intraday-touch-replay.json',result);return result
