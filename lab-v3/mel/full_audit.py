"""All stored trade series versus independent dated daily reports; no silent repair."""
from __future__ import annotations
import hashlib,io,re,time
from datetime import datetime
from collections import Counter
import pandas as pd
from .core import ROOT,now,num,day,digest,atomic_bytes,write_json,TPE
from .domains import save_dataset
from .free_official import parse_options_daily,parse_block_daily
from .futures_history import parse_csv

VERSION='full-trade-daily-audit-v2'

def series_key(r):
    return (r['family'],r['trade_date'],r['product'],r['contract'],r.get('kind',''),float(r.get('strike') or 0),r['session'])

def normalize_futures(rows,requested_date,product):
    out=[]
    for r in rows:
        if r['product']!=product or not re.fullmatch(r'\d{6}(?:[WF]\d)?',r['contract']):continue
        if r['date']!=requested_date or r['session'] not in ['一般','盤後']:raise ValueError('futures audit date/session mismatch')
        out.append(dict(r,family='futures',trade_date=r['date'],kind='',strike=0.))
    if not out:raise ValueError('no dated target futures rows')
    return out

def normalize_options(rows):
    out=[]
    for r in rows:
        contract=r['ContractMonth(Week)'];strike=num(r['StrikePrice'])
        if not re.fullmatch(r'\d{6}(?:[WF]\d)?',contract):continue
        if r['CallPut'] not in ['買權','賣權'] or strike is None or strike<=0:raise ValueError('invalid dated option series')
        out.append({'family':'options','trade_date':day(r['Date']),'product':'TXO','contract':contract,
          'kind':'C' if r['CallPut']=='買權' else 'P','strike':strike,'session':r['TradingSession'],
          **{k:num(r.get(v)) for k,v in [('open','Open'),('high','High'),('low','Low'),('close','Close'),('volume','Volume')]}})
    if not out:raise ValueError('no dated target option rows')
    return out

def unique(rows):
    out={}
    for row in rows:
        key=series_key(row)
        if key in out:raise ValueError('duplicate audit series: '+str(key))
        out[key]=row
    return out

def compare_day(ticks,official,blocks,trade_date):
    ticks=unique(ticks);official=unique(official);block={}
    for r in blocks:
        k=('options' if r['product']=='TXO' else 'futures',r['Date'],r['product'],r['contract'],r.get('kind',''),float(r.get('strike') or 0),r['session'])
        block[k]=block.get(k,0.)+r['volume']
    rows=[]
    for key in sorted(set(ticks)|set(official)):
        if key[1]!=trade_date:raise ValueError('cross-date audit series')
        t=ticks.get(key);o=official.get(key);b=block.get(key,0.)
        tv=t.get('volume') if t else None;ov=o.get('volume') if o else None
        expected=ov-b if ov is not None else None
        delta=tv-expected if tv is not None and expected is not None else None
        if o is None:status='official_series_missing'
        elif ov is None:status='official_volume_missing'
        elif expected< -1e-8:status='inconsistent_official_block_volume'
        elif t is None:status='official_zero_regular_volume' if abs(expected)<1e-8 else 'tick_series_missing'
        else:status=('matched_after_block_exclusion' if b else 'matched') if abs(delta)<1e-8 else 'different_requires_review'
        row=dict(zip(['family','trade_date','product','contract','kind','strike','session'],key))
        row.update(tick_volume=tv,official_daily_volume=ov,official_block_volume=b,expected_regular_volume=expected,
          volume_difference=delta,volume_status=status,official_source_record_id=o.get('source_record_id') if o else None)
        row['price_basis']='single book only' if t and 'outright_volume' in t else 'all books; legacy price ambiguity'
        review=status not in ['matched','matched_after_block_exclusion','official_zero_regular_volume']
        for field in ['open','high','low','close']:
            a=t.get('outright_'+field) if t and 'outright_volume' in t else t.get(field) if t else None
            c=o.get(field) if o else None;difference=a-c if a is not None and c is not None else None
            if status=='official_zero_regular_volume':quality='no_regular_trades'
            elif c is None:quality='official_value_missing'
            elif a is None:quality='tick_value_missing'
            elif abs(difference)<1e-7:quality='matched'
            elif field in ['open','close']:quality='different_source_order_or_rule_unverified'
            else:quality='different_requires_review'
            row.update({f'tick_{field}':a,f'official_{field}':c,f'{field}_difference':difference,f'{field}_status':quality})
            if quality not in ['matched','no_regular_trades']:review=True
        row['review_required']=review;rows.append(row)
    return rows

def source_keys(d):return [f'audit_daily_{d}_{p}' for p in ['TX','MTX','TMF','TXO','blocks']]

def current_archives(ledger,at=None):
    at=at or now();out={}
    from .intraday import SUPPORTED_VERSIONS
    for r in ledger.records('intraday_archive'):
        if r['version'] in SUPPORTED_VERSIONS and r['available_at']<=at:out[(r['family'],r['trade_date'])]=r
    return out

def collect(ledger,fetch,cal,deadline):
    today=now()[:10];base=cal.expected_close_date(datetime.now(TPE));dates=sorted({d for _,d in current_archives(ledger)},reverse=True)
    datasets={r['source']:r for r in ledger.records('dataset') if r['source'].startswith('audit_daily_')}
    checks={r['source']:r for r in ledger.records('audit_source_check')};errors=[];new=0
    for d in dates:
        datearg=d.replace('-','/');recent=d>=cal.advance(base,-1)
        for product,key in zip(['TX','MTX','TMF','TXO','blocks'],source_keys(d)):
            prior=datasets.get(key)
            if prior and checks.get(key,{}).get('at','')[:10]==today:continue
            if prior and not recent and checks.get(key,{}).get('at','')[:7]==today[:7]:continue
            if time.monotonic()>deadline-8 or fetch.count>=fetch.max_requests:break
            if product=='blocks':
                url=f'https://www.taifex.com.tw/cht/3/dlProductOrderDown?queryStartDate={datearg}&queryEndDate={datearg}'
                parser=lambda text:parse_block_daily(text,d)
            else:
                endpoint='optDataDown' if product=='TXO' else 'futDataDown'
                url=f'https://www.taifex.com.tw/cht/3/{endpoint}?down_type=1&commodity_id={product}&queryStartDate={datearg}&queryEndDate={datearg}'
                parser=(lambda text:normalize_options(parse_options_daily(text,d))) if product=='TXO' else (lambda text,p=product:normalize_futures(parse_csv(text),d,p))
            try:
                value=fetch.get(url,key,binary=True,max_attempts=2) if product=='blocks' else fetch.get(url,key,json_data=False,encoding='cp950',max_attempts=2)
                rows=parser(value)
                identity=save_dataset(ledger,key,rows,metadata={'url':url,'requested_date':d,'all_listed_series':True})
                datasets[key]={'_id':identity,'rows':rows};ledger.append('audit_source_check',key,{'source':key,'at':now(),'record_id':identity});new+=1
            except Exception as e:
                errors.append({'source':key,'error':str(e)});ledger.append('source_failure',key,{'source':key,'at':now(),'error':str(e)})
        if time.monotonic()>deadline-8 or fetch.count>=fetch.max_requests:break
        print('official daily audit sources',d,'checked',new,'errors',len(errors),flush=True)
    missing=[k for d in dates for k in source_keys(d) if k not in datasets]
    result={'at':now(),'base_date':base,'status':'ready' if not missing else 'backfill_pending',
      'expected_source_files':len(dates)*5,'source_pending_files':len(missing),'pending':missing,'new_source_checks':new,'errors':errors}
    write_json(ROOT/'reports/full-audit-collection.json',result)
    return result

def report(ledger,cal,at=None):
    at=at or now();archives=current_archives(ledger,at);datasets={r['source']:r for r in ledger.records('dataset') if r['source'].startswith('audit_daily_') and r['retrieved_at']<=at}
    previous={r['input_hash']:r for r in ledger.records('full_audit_result')};dates=sorted({d for _,d in archives});frames=[];days=[];pending=[];issues=[]
    for d in dates:
        sources=[datasets.get(k) for k in source_keys(d)];missing=[k for k in source_keys(d) if k not in datasets]
        if missing:pending.extend(missing);continue
        records=[r for (family,date),r in archives.items() if date==d]
        identity=digest([VERSION,d,[r['_id'] for r in records],[r['_id'] for r in sources]])
        prior=previous.get(identity);path=ROOT/prior['path'] if prior else None
        if path and path.exists() and hashlib.sha256(path.read_bytes()).hexdigest()==prior['sha256']:
            frame=pd.read_parquet(path);summary=prior['summary']
        else:
            ticks=[dict(s,family=r['family'],trade_date=d) for r in records for s in r['summary']]
            official=[dict(r,source_record_id=ds['_id']) for ds in sources[:4] for r in ds['rows']]
            rows=compare_day(ticks,official,sources[4]['rows'],d);frame=pd.DataFrame(rows)
            summary={'trade_date':d,'series':len(rows),'regular_volume_matches':sum(r['volume_status'].startswith('matched') for r in rows),
              'inactive_series':sum(r['volume_status']=='official_zero_regular_volume' for r in rows),'review_series':sum(r['review_required'] for r in rows),
              'volume_status_counts':dict(Counter(r['volume_status'] for r in rows))}
            path=ROOT/'data/curated/full-audit'/f'{d}-{identity[:20]}.parquet';stream=io.BytesIO();frame.to_parquet(stream,index=False,compression='zstd');payload=stream.getvalue();atomic_bytes(path,payload)
            ledger.append('full_audit_result',identity,{'version':VERSION,'input_hash':identity,'at':at,'date':d,'summary':summary,
              'path':str(path.relative_to(ROOT)).replace('\\','/'),'sha256':hashlib.sha256(payload).hexdigest(),
              'source_record_ids':[r['_id'] for r in sources],'archive_record_ids':[r['_id'] for r in records]})
        frames.append(frame);days.append(summary)
        if len(issues)<80:
            selected=frame[frame.review_required].head(80-len(issues)).astype(object)
            issues.extend(selected.where(pd.notnull(selected),None).to_dict('records'))
    if frames:
        allrows=pd.concat(frames,ignore_index=True);stream=io.BytesIO();allrows.to_parquet(stream,index=False,compression='zstd');atomic_bytes(ROOT/'data/curated/intraday-full-audit.parquet',stream.getvalue())
    else:allrows=pd.DataFrame()
    base=cal.expected_close_date(datetime.fromisoformat(at));latest=max(dates,default=None)
    if latest!=base:pending.append('latest_complete_trade_date:'+base)
    result={'version':VERSION,'at':at,'base_date':base,'status':'ready' if not pending else 'backfill_pending',
      'source_pending_files':len(pending),'pending':pending,'days':days,'audited_days':len(days),'stored_trade_dates':len(dates),
      'series_checked':sum(r['series'] for r in days),'volume_matches':sum(r['regular_volume_matches'] for r in days),
      'inactive_series':sum(r['inactive_series'] for r in days),'review_series':sum(r['review_series'] for r in days),
      'all_series_matched':not pending and bool(days) and not any(r['review_series'] for r in days),
      'price_numeric_difference_series':int(allrows[[f'{f}_status' for f in ['open','high','low','close']]].apply(lambda c:c.str.startswith('different')).any(axis=1).sum()) if not allrows.empty else 0,
      'price_unverifiable_series':int(allrows[[f'{f}_status' for f in ['open','high','low','close']]].isin(['official_value_missing','tick_value_missing']).any(axis=1).sum()) if not allrows.empty else 0,
      'review_sample':issues,'complete_result_path':'data/curated/intraday-full-audit.parquet','execution_claim':False,
      'scope':'all stored dates, listed target contracts, strikes and day/night sessions; zero-trade daily rows included',
      'limitations':['對帳完成不代表所有差異已解決；全部逐列結果保留','逐筆檔不含鉅額，以獨立指定日期鉅額表扣除',
        '同秒開收價先後及交易所計價規則未認證；差異仍計入待審','官方歷史日表為目前取得版本，非當時發布快照','只核對已保存日期；不聲稱更早逐筆或即時成交能力']}
    write_json(ROOT/'reports/intraday-full-audit.json',result)
    return result
