"""Official real-contract history. No adjusted series is used for execution."""
from __future__ import annotations
import argparse,csv,io,time,calendar
from datetime import date
import numpy as np,pandas as pd
from .core import ROOT,Ledger,Fetcher,day,num,now,write_json,atomic_bytes

def parse_csv(text):
    records=[]
    # Source CSV uses CP950. Requests sometimes guesses a western encoding.
    if '交易日期' not in text.splitlines()[0]:
        try:text=text.encode('latin1').decode('cp950')
        except (UnicodeEncodeError,UnicodeDecodeError):pass
    for r in csv.DictReader(io.StringIO(text.replace('\r\r\n','\n'))):
        code=str(r.get('到期月份(週別)','')).strip()
        if not code or '/' in code:continue
        try:d=day(r['交易日期'])
        except (ValueError,KeyError):continue
        records.append({'date':d,'product':r['契約'].strip(),'contract':code,'session':r['交易時段'].strip(),
          'open':num(r['開盤價']),'high':num(r['最高價']),'low':num(r['最低價']),'close':num(r['收盤價']),
          'settlement':num(r['結算價']),'volume':num(r['成交量']),'open_interest':num(r['未沖銷契約數']),
          'bid':num(r['最後最佳買價']),'ask':num(r['最後最佳賣價']),'historical_publication_verified':False})
    return records

def collect(start_year=2006,product='MTX',max_requests=600,deadline=None):
    import requests,hashlib,gzip
    ledger=Ledger();today=date.today();total=0;request_count=0;new_months=0;consecutive_failures=0
    months=[(y,m) for y in range(start_year,today.year+1) for m in range(1,13) if (y,m)<=(today.year,today.month)]
    if product=='TMF':months=[(y,m) for y,m in months if (y,m)>=(2024,7)]
    for y,m in reversed(months):
        key=f'{product}:{y}{m:02d}'
        if ledger.has_key('futures_history_month',key) and (y,m)!=(today.year,today.month):continue
        if request_count>=max_requests or deadline is not None and time.monotonic()>=deadline:
            ledger.append('resource_stop','futures_backfill:'+product,{'at':now(),'reason':'bounded_acquisition_checkpoint','requests':request_count});break
        url='https://www.taifex.com.tw/cht/3/futDataDown';end=min(date(y,m,calendar.monthrange(y,m)[1]),today)
        params={'down_type':'1','commodity_id':product,'queryStartDate':f'{y}/{m:02d}/01','queryEndDate':end.strftime('%Y/%m/%d')}
        try:
            request_count+=1
            r=requests.get(url,params=params,timeout=40);r.raise_for_status();raw=r.content;text=raw.decode('cp950',errors='replace')
            rows=parse_csv(text)
            if not rows:raise ValueError('no parseable actual-contract rows')
            sha=hashlib.sha256(raw).hexdigest();path=ROOT/'data/raw'/f'{sha}.gz'
            path.parent.mkdir(parents=True,exist_ok=True)
            if not path.exists():atomic_bytes(path,gzip.compress(raw,mtime=0))
            ledger.append('snapshot','futures_history:'+key,{'source':'TAIFEX futDataDown','url':r.url,'retrieved_at':now(),'sha256':sha,'path':str(path.relative_to(ROOT)).replace('\\','/'),'bytes':len(raw),'status':'ok'})
            ledger.append('futures_history_month',key,{'product':product,'year':y,'month':m,'rows':rows,'retrieved_at':now(),'snapshot_sha256':sha})
            new_months+=1
            consecutive_failures=0
            total+=len(rows);print(key,len(rows),flush=True)
            if new_months%12==0:
                from .core import archive_raw
                archive_raw();ledger.export_archives(ROOT/'data/ledger-parts')
        except Exception as e:
            consecutive_failures+=1
            ledger.append('source_failure','futures_history:'+key,{'source':'futures_history:'+product,'month':key,'at':now(),'error':str(e),'url':url});print(key,str(e),flush=True)
            if consecutive_failures>=3:
                ledger.append('resource_stop','futures_backfill:'+product,{'at':now(),'reason':'three_consecutive_source_failures','requests':request_count});break
        time.sleep(1.5)
    print('stored actual-contract rows',total,flush=True)
    from .core import archive_raw
    archive_raw();ledger.export_archives(ROOT/'data/ledger-parts')
    return request_count

def continuous(rows):
    df=pd.DataFrame(rows)
    if df.empty:return [],[]
    df=df[(df.session=='一般')&df.contract.str.fullmatch(r'\d{6}')&df.settlement.notna()&(df.settlement>0)]
    selected=[];rolls=[];prior=None
    for d,g in df.groupby('date',sort=True):
        g=g[g.contract>=d[:7].replace('-','')].sort_values('contract')
        if g.empty:continue
        row=g.iloc[0];entry={'date':d,'contract':row.contract,'unadjusted':float(row.settlement),'diff_adjusted':float(row.settlement),'ratio_adjusted':float(row.settlement)}
        if prior and prior['contract']!=row.contract:
            prevday=df[df.date==prior['date']];new=prevday[prevday.contract==row.contract]
            if len(new):
                old=prior['unadjusted'];new_price=float(new.iloc[0].settlement);difference=new_price-old;ratio=new_price/old
                for s in selected:s['diff_adjusted']+=difference;s['ratio_adjusted']*=ratio
                rolls.append({'date':d,'comparison_date':prior['date'],'old':prior['contract'],'new':row.contract,'difference':difference,'ratio':ratio,'roll_cash_effect_per_point':old-new_price,'execution_claim':False})
            else:rolls.append({'date':d,'old':prior['contract'],'new':row.contract,'difference':None,'ratio':None,'quality':'missing overlap; segment discontinuity'})
        selected.append(entry);prior=entry
    return selected,rolls

def export(ledger):
    months={}
    for rec in ledger.records('futures_history_month'):months[(rec['product'],rec['year'],rec['month'])]=rec
    rows=[r for m in months.values() for r in m['rows']]
    if not rows:return {'rows':0,'status':'not_collected'}
    df=pd.DataFrame(rows).drop_duplicates(['date','product','contract','session'],keep='last').sort_values(['date','product','contract','session'])
    (ROOT/'data/curated').mkdir(exist_ok=True)
    df.to_parquet(ROOT/'data/curated/futures-contracts.parquet',index=False)
    series,rolls=continuous(df[df['product']=='MTX'].to_dict('records'))
    pd.DataFrame(series).to_parquet(ROOT/'data/curated/MTX-continuous-research.parquet',index=False)
    write_json(ROOT/'reports/futures-rolls.json',rolls)
    return {'rows':len(df),'first':df.date.min(),'last':df.date.max(),'products':list(df['product'].unique()),'contracts':int(df.contract.nunique()),'rolls':len(rolls),
      'nonpositive_settlement_rows_excluded_from_continuous':int((df.settlement.fillna(0)<=0).sum()),
      'historical_spec_audit':False,'execution_backtest_enabled':False,'continuous_series':'research factors only; unadjusted/difference/ratio separated'}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--start-year',type=int,default=2006);p.add_argument('--product',default='MTX',choices=['TX','MTX','TMF']);a=p.parse_args();collect(a.start_year,a.product)
