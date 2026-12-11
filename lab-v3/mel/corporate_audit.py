"""Evidence for missing anchor closes and observed shares; no effective-date invention."""
import json,time,re
from .core import ROOT,now,num,day,write_json
from .domains import save_dataset,latest

VERSION='corporate-evidence-v2'

def monthly_rows(j,code,month):
    required=['日期','成交股數','收盤價']
    if j.get('stat')!='OK' or not all(k in j.get('fields',[]) for k in required):raise ValueError('official stock-month schema unavailable')
    rows=[]
    for values in j.get('data',[]):
        r=dict(zip(j['fields'],values));d=day(r['日期'])
        if d[:7]!=month:raise ValueError('stock-month date mismatch')
        rows.append({'code':code,'Date':d,'close':num(r['收盤價']),'volume_shares':num(r['成交股數']),
          'raw_close':r['收盤價'],'notes':r.get('註記'),'historical_publication_verified':False})
    if not rows:raise ValueError('stock-month empty')
    return rows

def collect(ledger,fetch,deadline):
    anchor=latest(ledger,'index_dividend_anchor') or {};month=anchor.get('metadata',{}).get('anchor_date','')[:7]
    if not month:return
    for r in anchor.get('rows',[]):
        if r.get('close') is not None:continue
        code=r['Code'];key=f'anchor_stock_month_{month}_{code}'
        if latest(ledger,key) or time.monotonic()>deadline-8 or fetch.count>=fetch.max_requests:continue
        url=f'https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date={month.replace("-","")}01&stockNo={code}&response=json'
        try:
            j=fetch.get(url,key,max_attempts=2)
            save_dataset(ledger,key,monthly_rows(j,code,month),metadata={'url':url,'official_notes':j.get('notes',[]),'anchor_date':anchor['metadata']['anchor_date']})
        except Exception as e:ledger.append('source_failure',key,{'source':key,'at':now(),'error':str(e),'url':url})

def share_changes(versions):
    out=[];previous={}
    for ds in versions:
        current={r['code']:r for r in ds.get('rows',[])}
        for code,row in current.items():
            old=previous.get(code)
            if old and row['ordinary_shares']!=old[0]['ordinary_shares']:
                a,prior=old
                out.append({'code':code,'name':row.get('name'),'before':a['ordinary_shares'],'after':row['ordinary_shares'],
                  'change':row['ordinary_shares']-a['ordinary_shares'],'previous_table_date':a.get('Date'),'current_table_date':row.get('Date'),
                  'observed_after':prior['retrieved_at'],'observed_by':ds['retrieved_at'],'before_source_id':prior['_id'],'after_source_id':ds['_id'],
                  'effective_date':None,'index_effective_shares':None,'status':'observed_change_effective_date_unverified'})
            previous[code]=(row,ds)
    return out

def run(ledger,datasets,at=None):
    at=at or now();anchor=datasets.get('index_dividend_anchor',{});d=anchor.get('metadata',{}).get('anchor_date');missing=[]
    from .reviewed_history import load
    reviewed,evidence_errors=load(ROOT,at)
    methodology=[r for r in reviewed if r['id']=='taiex_methodology']
    for row in anchor.get('rows',[]):
        if row.get('close') is not None:continue
        ds=datasets.get(f'anchor_stock_month_{d[:7]}_{row["Code"]}',{});rows=ds.get('rows',[])
        target=next((r for r in rows if r['Date']==d),None);prior=[r for r in rows if r['Date']<d and r['close'] is not None]
        missing.append({'code':row['Code'],'name':row['Name'],'anchor_date':d,'anchor_close':None,'replacement_price':None,
          'status':'official_monthly_close_missing' if target and target['close'] is None else 'official_sources_disagree' if target else 'awaiting_monthly_evidence',
          'official_anchor_row':target,'prior_observed_close':max(prior,key=lambda x:x['Date']) if prior else None,
          'monthly_source_id':ds.get('_id'),'available_at':ds.get('retrieved_at'),'url':ds.get('metadata',{}).get('url'),
          'official_notes':ds.get('metadata',{}).get('official_notes',[]),'halt_or_reduction_cause_proven':False})
    versions=[]
    for rec in ledger.db.execute("SELECT id,payload FROM events WHERE kind='dataset' AND key='company_shares' ORDER BY seq"):
        ds=json.loads(rec['payload']);ds['_id']=rec['id']
        if ds['retrieved_at']<=at:versions.append(ds)
    changes=share_changes(versions)
    # A matching company announcement is a lead, not proof of the effective index change.
    for change in changes:
        change['announcement_leads']=[{'source_record_id':datasets['disclosures']['_id'],'row':r} for r in datasets.get('disclosures',{}).get('rows',[])
          if str(r.get('公司代號'))==change['code'] and re.search('股|資本|減資|增資|面額|換股|轉換',str(r))]
    result={'version':VERSION,'at':at,'anchor_date':d,'anchor_source_id':anchor.get('_id'),'missing_anchor_prices':missing,
      'share_versions':len(versions),'observed_share_changes':changes,'certified_effective_dates':0,'index_divisor_history_available':False,
      'reviewed_index_methodology':methodology,'reviewed_history_errors':evidence_errors,
      'limitations':['官方月表有成交股數但收盤價為 -- 時，仍保留缺價；不視為停牌或強補前價',
        '前次可見收盤只作證據，不代替月末指數計價價格','官方要點區分無成交與停買保留市值；四家月表有成交股數但缺收盤，不能僅憑缺價套用任一替代規則',
        '股數觀測區間不等於法律、指數生效日期；公告同公司不代表已解釋異動',
        '仍缺每日指數有效股數、除數與歷史公告版本，完整除息主項未驗收']}
    write_json(ROOT/'reports/corporate-evidence.json',result);return result
