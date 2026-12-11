"""Official post-session ticks -> minute trade bars. Never executable quotes."""
from __future__ import annotations
import io,re,zipfile,time,hashlib,math,gzip,json
from datetime import datetime,date,timedelta
from pathlib import PurePosixPath
import numpy as np,pandas as pd
from .core import ROOT,now,TPE,atomic_bytes,write_json,digest
from .calendar import night_trade_date

VERSION='official-trade-minute-v2'
SUPPORTED_VERSIONS={'official-trade-minute-v1',VERSION}
PAGES={'futures':'https://www.taifex.com.tw/cht/3/dlFutPrevious30DaysSalesData',
       'options':'https://www.taifex.com.tw/cht/3/dlOptPrevious30DaysSalesData'}
PREFIXES={'futures':'https://www.taifex.com.tw/file/taifex/Dailydownload/DailydownloadCSV/Daily_',
          'options':'https://www.taifex.com.tw/file/taifex/Dailydownload/OptionsDailydownloadCSV/OptionsDaily_'}

def saved_raw(root,sha):
    """Read one original snapshot without restoring the entire raw archive."""
    if not re.fullmatch(r'[0-9a-f]{64}',sha):raise ValueError('invalid raw digest')
    path=root/'data/raw'/f'{sha}.gz'
    if path.exists():compressed=path.read_bytes()
    else:
        directory=root/'data/raw-archives';manifest=directory/'manifest.json'
        if not manifest.exists():return None
        name=json.loads(manifest.read_text('utf8'))['files'].get(sha+'.gz')
        if not name:return None
        if not re.fullmatch(r'[A-Za-z0-9_.-]+\.zip',name):raise ValueError('unsafe raw archive name')
        with zipfile.ZipFile(directory/name) as archive:compressed=archive.read(sha+'.gz')
    blob=gzip.decompress(compressed)
    if hashlib.sha256(blob).hexdigest()!=sha:raise ValueError('cached source digest mismatch')
    return blob

def discover_files(html,family,base_date):
    # Inspect each table row so the 05:15 night-only version cannot be treated
    # as the final day file at the 16:20 collection slot.
    out={}
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>',html,re.S|re.I):
        match=re.search(re.escape(PREFIXES[family])+r'(\d{4}_\d{2}_\d{2})\.zip',row)
        if not match:continue
        d=match[1].replace('_','-');date.fromisoformat(d)
        if d>base_date:continue
        text=re.sub(r'<[^>]+>',' ',row)
        clock=re.search(r'\b(AM|PM)\s*(\d{1,2}):\d{2}:\d{2}',text,re.I)
        final=False
        if clock:
            hour=int(clock[2])%12+(12 if clock[1].upper()=='PM' else 0);final=hour>=15
        else:
            clock24=re.search(r'\d{4}/\d{1,2}/\d{1,2}\s+(\d{1,2}):\d{2}:\d{2}',text)
            if clock24:final=15<=int(clock24[1])<=23
        out[d]={'family':family,'trade_date':d,'url':match[0],'final_day_file':final}
    if not out:raise ValueError('official 30-day archive listing missing')
    return sorted(out.values(),key=lambda r:r['trade_date'],reverse=True)[:30]

def parse_tick_zip(blob,family,trade_date,cal):
    frames=[];offset=0;raw_rows=0;spread_rows=0;other_rows=0
    allowed=['TX','MTX','TMF'] if family=='futures' else ['TXO']
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        infos=archive.infolist()
        if not infos or sum(i.file_size for i in infos)>300_000_000:raise ValueError('tick archive expansion exceeds budget')
        for info in infos:
            if PurePosixPath(info.filename).name!=info.filename or '\\' in info.filename or not info.filename.lower().endswith('.csv'):
                raise ValueError('unsafe tick archive path or type')
            with archive.open(info) as handle:
                for chunk in pd.read_csv(handle,encoding='cp950',dtype=str,chunksize=200_000,keep_default_na=False):
                    chunk.columns=chunk.columns.str.strip()
                    if not {'商品代號','成交日期','成交時間','成交價格','到期月份(週別)'}.issubset(chunk.columns):raise ValueError('tick CSV schema missing')
                    chunk['_order']=np.arange(offset,offset+len(chunk));offset+=len(chunk)
                    chunk=chunk[chunk['商品代號'].str.strip().isin(allowed)].copy()
                    if chunk.empty:continue
                    raw_rows+=len(chunk)
                    for key in chunk.columns:
                        if key!='_order':chunk[key]=chunk[key].str.strip()
                    quantity='成交數量(B+S)' if family=='futures' else '成交數量(B or S)'
                    if quantity not in chunk:raise ValueError('tick volume convention missing')
                    cols={'成交日期':'calendar_date','商品代號':'product','到期月份(週別)':'contract','成交時間':'clock','成交價格':'price',quantity:'raw_quantity'}
                    if family=='options':cols.update({'履約價格':'strike','買賣權別':'kind'})
                    chunk=chunk.rename(columns=cols)
                    chunk['kind']=chunk['kind'] if family=='options' else ''
                    chunk['strike']=pd.to_numeric(chunk['strike'],errors='coerce') if family=='options' else 0.
                    chunk['price']=pd.to_numeric(chunk.price,errors='coerce');chunk['raw_quantity']=pd.to_numeric(chunk.raw_quantity,errors='coerce')
                    chunk['volume']=chunk.raw_quantity/2;chunk['book']='single'
                    if family=='futures':
                        spread=chunk[chunk.contract.str.fullmatch(r'\d{6}(?:[WF]\d)?/\d{6}(?:[WF]\d)?')].copy();spread_rows+=len(spread)
                        for leg,field in [(0,'近月價格'),(1,'遠月價格')]:
                            if spread.empty:continue
                            part=spread.copy();part['contract']=part.contract.str.split('/').str[leg]
                            part['price']=pd.to_numeric(part[field],errors='coerce');part['volume']=part.raw_quantity/4;part['book']='calendar_spread_leg'
                            frames.append(part[['calendar_date','product','contract','clock','price','volume','kind','strike','_order','book']])
                    single=chunk.contract.str.fullmatch(r'\d{6}(?:[WF]\d)?')
                    if family=='options':single&=chunk.kind.isin(['C','P'])&chunk.strike.gt(0)
                    other_rows+=int((~single).sum())
                    frames.append(chunk.loc[single,['calendar_date','product','contract','clock','price','volume','kind','strike','_order','book']])
    if not frames:raise ValueError('no target-product ticks')
    ticks=pd.concat(frames,ignore_index=True)
    valid=(ticks.calendar_date.str.fullmatch(r'\d{8}')&ticks.clock.str.fullmatch(r'\d{6}')&ticks.price.gt(0)&ticks.volume.gt(0)
           &np.isfinite(ticks.price)&np.isfinite(ticks.volume))
    if not valid.all():raise ValueError('invalid target-product tick values')
    stamp=pd.to_datetime(ticks.calendar_date+ticks.clock,format='%Y%m%d%H%M%S',errors='raise').dt.tz_localize('Asia/Taipei')
    ticks['timestamp']=stamp;ticks['minute']=stamp.dt.floor('min').astype(str)
    ticks['session']=np.where(ticks.clock.between('084500','134500'),'一般',np.where((ticks.clock>='150000')|(ticks.clock<='050000'),'盤後','invalid'))
    if (ticks.session=='invalid').any():raise ValueError('tick outside supported TAIEX sessions')
    for (raw_date,session),group in ticks.groupby(['calendar_date','session'],sort=False):
        if session=='一般':mapped=datetime.strptime(raw_date,'%Y%m%d').date().isoformat()
        else:
            # Same calendar date can contain both 00:xx and 15:xx sessions.
            for morning,g in group.groupby(group.clock<'050001'):
                first=g.iloc[0].timestamp
                if first.hour==5 and first.minute==0 and first.second==0:first-=timedelta(microseconds=1)
                mapped=night_trade_date(first.isoformat(),cal)
                if mapped!=trade_date:raise ValueError('night trade-date mismatch')
            continue
        if mapped!=trade_date:raise ValueError('day trade-date mismatch')
    ticks=ticks.sort_values(['timestamp','_order'],kind='stable')
    ticks['_spread_leg']=(ticks.book=='calendar_spread_leg').astype(int)
    keys=['product','contract','kind','strike','session','minute']
    bars=ticks.groupby(keys,sort=True,dropna=False).agg(open=('price','first'),high=('price','max'),low=('price','min'),close=('price','last'),
      volume=('volume','sum'),source_rows=('price','size'),spread_leg_rows=('_spread_leg','sum')).reset_index()
    native=ticks[ticks.book=='single'].groupby(keys,sort=True,dropna=False).agg(
      outright_open=('price','first'),outright_high=('price','max'),outright_low=('price','min'),
      outright_close=('price','last'),outright_volume=('volume','sum')).reset_index()
    bars=bars.merge(native,on=keys,how='left',validate='one_to_one')
    bars['outright_volume']=bars.outright_volume.fillna(0.)
    bars['trade_date']=trade_date
    return bars,{'version':VERSION,'raw_selected_rows':raw_rows,'spread_rows':spread_rows,'excluded_non_single_rows':other_rows,
      'minute_rows':len(bars),'duplicate_rows_removed':0,'timestamp_resolution_seconds':1,'quote_timestamps_available':False,
      'quantity_convention':'single book raw sides/2; calendar spread raw four sides/4 per leg; duplicates retained',
      'same_second_order':'source file order; exchange sequence unavailable','executable':False}

def touch_summary(bars,reference):
    if bars.empty or reference<=0:raise ValueError('valid bars and reference required')
    return {'reference':float(reference),'observed_above_1pct':bool(bars.high.max()>=reference*1.01),
      'observed_below_1pct':bool(bars.low.min()<=reference*.99),'monitoring':'historical observed trade prices',
      'executable':False,'prospective_probability':None}

def summarize(bars):
    out=[]
    for keys,g in bars.groupby(['product','contract','kind','strike','session'],sort=True,dropna=False):
        g=g.sort_values('minute');changes=np.diff(np.log(g.close.to_numpy(float)))
        gaps=pd.to_datetime(g.minute).diff().dt.total_seconds().to_numpy()[1:]
        adjacent=changes[gaps<=60]
        entry=dict(zip(['product','contract','kind','strike','session'],keys))
        entry.update(open=float(g.iloc[0]['open']),high=float(g.high.max()),low=float(g.low.min()),close=float(g.iloc[-1]['close']),
          volume=float(g.volume.sum()),minute_rows=len(g),first_minute=g.iloc[0].minute,last_minute=g.iloc[-1].minute,
          adjacent_minute_rv=float(np.sum(adjacent**2)),gap_returns_excluded=int(np.sum(gaps>60)),
          max_no_trade_gap_minutes=float(np.nanmax(gaps)/60) if len(gaps) else None,
          touch=touch_summary(g,float(g.iloc[0]['open'])))
        entry['price_basis']='all books, including attributed calendar-spread leg prices'
        if 'outright_volume' in g:
            native=g[g.outright_volume>0]
            entry['outright_volume']=float(g.outright_volume.sum())
            for field,op in [('open','first'),('high','max'),('low','min'),('close','last')]:
                values=native['outright_'+field]
                entry['outright_'+field]=None if values.empty else float(values.iloc[0] if op=='first' else values.iloc[-1] if op=='last' else getattr(values,op)())
            if not native.empty:
                native=native.copy()
                for field in ['open','high','low','close']:native[field]=native['outright_'+field]
                entry['outright_touch']=touch_summary(native,float(native.iloc[0]['open']))
                dt=pd.to_datetime(native.minute).diff().dt.total_seconds().to_numpy()[1:]
                entry['outright_adjacent_minute_rv']=float(np.sum(np.diff(np.log(native.close.to_numpy(float)))[dt==60]**2))
        out.append(entry)
    return out

def collect(ledger,fetch,cal,deadline,root=None):
    root=root or ROOT;base=cal.expected_close_date(datetime.now(TPE));today=now()[:10]
    records=ledger.records('intraday_archive');existing={(r['family'],r['trade_date']):r for r in records if r['version'] in SUPPORTED_VERSIONS}
    checks={(r['family'],r['trade_date']):r for r in ledger.records('intraday_check')}
    expected=[];errors=[];new=[];listing=[]
    for family,url in PAGES.items():
        try:
            html=fetch.get(url,'intraday_listing_'+family,json_data=False,max_attempts=2)
            files=discover_files(html,family,base);listing.extend(files)
            expected.extend((family,r['trade_date']) for r in files)
            if base not in {r['trade_date'] for r in files}:expected.append((family,base))
        except Exception as e:errors.append({'family':family,'error':str(e)})
    # Retain saved dates outside the rolling download window during parser migration.
    listed={(r['family'],r['trade_date']) for r in listing}
    for key,r in existing.items():
        if key[0]=='futures' and r['version']!=VERSION and key not in listed:
            listing.append(dict(family=key[0],trade_date=key[1],url=r['url'],final_day_file=True));expected.append(key)
    for item in sorted(listing,key=lambda x:(x['trade_date'],x['family']),reverse=True):
        key=(item['family'],item['trade_date']);prior=existing.get(key)
        if not item['final_day_file']:continue
        valid_prior=False
        if prior:
            path=root/prior['minute_path']
            valid_prior=path.exists() and hashlib.sha256(path.read_bytes()).hexdigest()==prior['minute_sha256']
            if not valid_prior:existing.pop(key,None)
        recent=item['trade_date']>=cal.advance(base,-1)
        migration=bool(prior and key[0]=='futures' and prior['version']!=VERSION)
        if valid_prior and not migration and (not recent or checks.get(key,{}).get('checked_at','')[:10]==today):continue
        if time.monotonic()>deadline-12:break
        try:
            blob=saved_raw(root,prior['raw_sha256']) if migration and not recent else None
            cached=blob is not None
            if not cached:blob=fetch.get(item['url'],'intraday_zip_'+item['family']+'_'+item['trade_date'],binary=True,max_attempts=2)
            sha=hashlib.sha256(blob).hexdigest();checked_at=now()
            if cached and sha!=prior['raw_sha256']:raise ValueError('cached source digest mismatch')
            if not cached:ledger.append('intraday_check',':'.join(key),{'family':key[0],'trade_date':key[1],'checked_at':checked_at,'raw_sha256':sha})
            if valid_prior and not migration and sha==prior['raw_sha256']:continue
            bars,meta=parse_tick_zip(blob,item['family'],item['trade_date'],cal);summary=summarize(bars)
            stream=io.BytesIO();bars.to_parquet(stream,index=False,compression='zstd');data=stream.getvalue()
            path=root/'data/curated/intraday'/f'{key[0]}-{key[1]}-{sha[:16]}-v2.parquet';atomic_bytes(path,data)
            payload=dict(meta,family=key[0],trade_date=key[1],available_at=checked_at,url=item['url'],raw_sha256=sha,
              raw_bytes=len(blob),minute_path=str(path.relative_to(root)).replace('\\','/'),minute_sha256=hashlib.sha256(data).hexdigest(),
              summary=summary,historical_publication_verified=False,
              source_observed_at=prior.get('source_observed_at',prior['available_at']) if cached else checked_at,
              rematerialized_from_saved_raw=bool(cached))
            ledger.append('intraday_archive',':'.join(key)+':'+VERSION,payload);existing[key]=payload;new.append(key)
            if len(new)%6==0:
                from .operations import resource_check
                from .validation import policy
                if resource_check(ledger,policy(),root)['status']!='ok':break
        except Exception as e:
            failure={'family':key[0],'trade_date':key[1],'error':str(e)};errors.append(failure)
            ledger.append('source_failure','intraday:'+':'.join(key),dict(failure,at=now()))
    pending=[{'family':f,'trade_date':d} for f,d in sorted(set(expected)) if (f,d) not in existing or (f=='futures' and existing[(f,d)]['version']!=VERSION)]
    result={'at':now(),'base_date':base,'new_archives':len(new),'available_closed_files':sum(r['final_day_file'] for r in listing),
      'expected_files':len(set(expected)),'backfill_pending_files':len(pending),'pending':pending,'errors':errors,
      'status':'ready' if not pending and not errors else 'backfill_pending' if pending else 'partial'}
    ledger.append('intraday_collection',now(),result);write_json(root/'reports/intraday-collection.json',result)
    return result

def reconcile(intraday,futures,options,blocks=None):
    """Independent daily totals. Differences remain visible and never become fills."""
    daily={('futures',r['date'],r['product'],r['contract'],'',0.,r['session']):r for r in futures}
    daily.update({('options',r['date'],'TXO',r['contract'],r['kind'],float(r['strike']),r['session']):r for r in options.get('chain',[]) if r.get('strike') is not None})
    comparisons=[]
    for row in intraday['latest_futures']+intraday['latest_options_active_sample']:
        key=(row['family'],row['trade_date'],row['product'],row['contract'],row['kind'],float(row['strike']),row['session'])
        reference=daily.get(key)
        if reference is None or reference.get('volume') is None:continue
        raw_delta=row['volume']-reference['volume'];block_volume=None
        if blocks and blocks.get('metadata',{}).get('base_date')==row['trade_date']:
            block_volume=sum(r['volume'] for r in blocks['rows'] if (r['Date'],r['product'],r['contract'],r['kind'],float(r['strike'] or 0),r['session'])==key[1:])
        delta=raw_delta+(block_volume or 0)
        comparisons.append({'family':row['family'],'trade_date':row['trade_date'],'product':row['product'],
          'contract':row['contract'],'kind':row['kind'],'strike':row['strike'],'session':row['session'],
          'tick_volume':row['volume'],'official_daily_volume':reference['volume'],'block_volume':block_volume,
          'raw_difference':raw_delta,'difference':delta,'block_source_record_id':(blocks or {}).get('_id') if block_volume is not None else None,
          'status':('matched_after_block_exclusion' if block_volume else 'matched') if abs(delta)<1e-9 else 'difference_requires_review','source_record_id':reference.get('source_record_id')})
    return {'comparisons':comparisons,'matched':sum(x['status'].startswith('matched') for x in comparisons),
      'differences':sum(not x['status'].startswith('matched') for x in comparisons),'execution_claim':False,
      'convention':'official rolling ticks exclude block trades; independently subtract dated official one-sided block volumes from daily totals'}

def report(ledger,at=None):
    at=at or now();current={}
    for r in ledger.records('intraday_archive'):
        if r['version'] in SUPPORTED_VERSIONS and r['available_at']<=at:current[(r['family'],r['trade_date'])]=r
    runs=ledger.records('intraday_collection');state=runs[-1] if runs else {'status':'not_collected','backfill_pending_files':None}
    days=[]
    for r in current.values():
        days.append({'family':r['family'],'trade_date':r['trade_date'],'minute_rows':r['minute_rows'],
          'raw_selected_rows':r['raw_selected_rows'],'raw_bytes':r['raw_bytes'],'available_at':r['available_at'],
          'raw_sha256':r['raw_sha256'],'minute_path':r['minute_path'],'source_record_id':r.get('_id')})
    summaries=[];latest_dates={}
    for family in PAGES:
        dates=sorted(d for f,d in current if f==family);latest_dates[family]=dates[-1] if dates else None
        if dates:
            r=current[(family,dates[-1])]
            summaries.extend(dict(s,family=family,trade_date=r['trade_date']) for s in r['summary'])
    # Futures are small. Option tables expose most active contracts while the
    # complete minutes and archive checksums remain downloadable separately.
    futures=[s for s in summaries if s['family']=='futures']
    options=sorted([s for s in summaries if s['family']=='options'],key=lambda x:x['volume'],reverse=True)[:40]
    paths=[]
    for product in ['TX','MTX','TMF']:
        selected=[]
        for (family,d),r in sorted(current.items()):
            if family!='futures':continue
            candidates=[s for s in r['summary'] if s['product']==product and s['session']=='一般' and re.fullmatch(r'\d{6}',s['contract']) and s.get('outright_touch')]
            if not candidates:continue
            front=min(candidates,key=lambda x:x['contract']);selected.append(dict(front,trade_date=d))
        if selected:
            paths.append({'product':product,'sessions':len(selected),'observed_above_1pct_frequency':sum(s['outright_touch']['observed_above_1pct'] for s in selected)/len(selected),
              'observed_below_1pct_frequency':sum(s['outright_touch']['observed_below_1pct'] for s in selected)/len(selected),
              'price_basis':'single-book trades only; legacy archives excluded until migration',
              'historical_sample_only':True,'forecast_probability':None,'executable':False})
    return {'version':VERSION,'at':at,'collection':state,'coverage':sorted(days,key=lambda x:(x['trade_date'],x['family'])),
      'latest_dates':latest_dates,'minute_rows':sum(x['minute_rows'] for x in days),'raw_selected_rows':sum(x['raw_selected_rows'] for x in days),
      'latest_futures':futures,'latest_options_active_sample':options,'historical_touch_diagnostics':paths,
      'real_time_quotes':False,'order_book_depth':False,'paper_execution_enabled':False,
      'limitations':['盤後歷史成交；不含完整委託簿與即時雙邊報價','同秒成交缺交易所序號，以原檔順序決定開收價，不保證同秒先後',
        '成交量保留重複列並校正買賣雙邊；跨月價差按每腿四邊口數處理',
        '無成交分鐘不補價格；缺口報酬不當成一分鐘實現波動','歷史觸價頻率不是前瞻機率，也不保證停損成交',
        '只累積可免費取得的官方滾動視窗；更早盤中歷史覆蓋仍有限']}
