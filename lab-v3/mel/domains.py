"""Official, keyless data adapters. Current vintages never imply historical availability."""
from __future__ import annotations
from datetime import date,datetime,timedelta
import time,xml.etree.ElementTree as ET
from .core import ROOT,now,num,digest,Ledger,Fetcher

EXTRA_SOURCES={
 'margin_lending':'https://openapi.twse.com.tw/v1/exchangeReport/MI_MARGN',
 'breadth':'https://openapi.twse.com.tw/v1/opendata/twtazu_od',
 'valuations':'https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL',
 'financials':'https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci',
 'sector_eps':'https://openapi.twse.com.tw/v1/opendata/t187ap14_L',
 'putcall':'https://openapi.taifex.com.tw/v1/PutCallRatio'}
BLS_SERIES={'CUSR0000SA0':('cpi','index_1982_84_100'),'LNS14000000':('unemployment','percent'),
            'CES0000000001':('payroll','thousands_of_persons')}
SOURCE_POLICY={
 'treasury':{'documentation':'https://home.treasury.gov/treasury-daily-interest-rate-xml-feed','access':'official machine-readable GET feed; no key','publication_rule':'first_observed_only; observation date is not release time'},
 'bls':{'documentation':'https://www.bls.gov/developers/api_faqs.htm','access':'official v1 unregistered API; <=20 requests per rolling 24h, <=10 years/request','publication_rule':'first_observed_only; revisions preserved'},
 'fred':{'documentation':'https://fred.stlouisfed.org/legal/','access':'not used without authorized API access; no website scraping'},
 'twse_taifex':{'documentation':'https://data.gov.tw/license','access':'official OpenAPI datasets with source attribution','publication_rule':'first observed time; field dates alone do not prove historical availability'}}

def parse_treasury(text,retrieved_at):
    root=ET.fromstring(text);rows=[]
    for properties in root.iter('{http://schemas.microsoft.com/ado/2007/08/dataservices/metadata}properties'):
        raw={x.tag.rsplit('}',1)[-1]:x.text for x in properties}
        d=raw.get('NEW_DATE') or raw.get('DATE')
        if not d:continue
        row={'Date':d[:10],'available_at':retrieved_at,'historical_publication_verified':False}
        row.update({k:num(v) for k,v in raw.items() if k.startswith('BC_')})
        if row.get('BC_10YEAR') is not None:rows.append(row)
    if not rows:raise ValueError('Treasury feed contained no yield observations')
    return sorted(rows,key=lambda r:r['Date'])

def parse_bls(j,retrieved_at):
    if j.get('status')!='REQUEST_SUCCEEDED':raise ValueError('BLS request failed: '+str(j.get('message')))
    rows=[]
    for series in j.get('Results',{}).get('series',[]):
        sid=series['seriesID']
        if sid not in BLS_SERIES:continue
        for item in series.get('data',[]):
            period=item.get('period','')
            if not (period.startswith('M') and period[1:].isdigit() and 1<=int(period[1:])<=12):continue
            rows.append({'Date':f"{int(item['year']):04d}-{int(period[1:]):02d}-01",'series':sid,
              'name':BLS_SERIES[sid][0],'unit':BLS_SERIES[sid][1],'value':num(item.get('value')),
              'footnotes':item.get('footnotes',[]),'available_at':retrieved_at,'historical_publication_verified':False})
    if not rows:raise ValueError('BLS response contained no monthly observations')
    return sorted(rows,key=lambda r:(r['Date'],r['series']))

def latest(ledger,source):
    records=[r for r in ledger.records('dataset') if r['source']==source]
    return records[-1] if records else None

def save_dataset(ledger,source,rows,at=None,metadata=None):
    # Unchanged large datasets are not duplicated; each HTTP acquisition still has a snapshot.
    prior=latest(ledger,source)
    if prior and digest(prior['rows'])==digest(rows):return prior['_id']
    return ledger.append('dataset',source,{'source':source,'rows':rows,'retrieved_at':at or now(),
      'historical_publication_verified':False,'metadata':metadata or {}})

def collect_extra(ledger,fetch,start_year=2006):
    status={};year=date.today().year
    for key,url in EXTRA_SOURCES.items():
        try:
            rows=fetch.get(url,key)
            if not isinstance(rows,list):raise ValueError('expected official JSON rows')
            save_dataset(ledger,key,rows);status[key]={'status':'ok','rows':len(rows)}
        except Exception as e:status[key]={'status':'failed','error':str(e)}
        time.sleep(.5)
    try:
        prior=latest(ledger,'treasury_yields');all_rows=list(prior['rows']) if prior else []
        known={r['Date'][:4] for r in all_rows}
        for y in range(start_year,year+1):
            if y!=year and str(y) in known:continue
            url=f'https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value={y}'
            text=fetch.get(url,f'treasury_{y}',json_data=False);at=now();rows=parse_treasury(text,at)
            all_rows=[r for r in all_rows if not r['Date'].startswith(str(y))]+rows
            time.sleep(.5)
        save_dataset(ledger,'treasury_yields',sorted(all_rows,key=lambda r:r['Date']),metadata=SOURCE_POLICY['treasury'])
        status['treasury_yields']={'status':'ok','rows':len(all_rows)}
    except Exception as e:
        status['treasury_yields']={'status':'failed','error':str(e)}
        ledger.append('source_failure','treasury_yields',dict(status['treasury_yields'],at=now()))
    try:
        prior=latest(ledger,'bls_macro');all_rows=list(prior['rows']) if prior else []
        ranges=[(max(start_year,year-2),year)] if prior else [(y,min(y+9,year)) for y in range(start_year,year+1,10)]
        for y0,y1 in ranges:
            recent=[r for r in ledger.records('provider_request') if r['provider']=='BLS' and datetime.fromisoformat(r['at'])>=datetime.fromisoformat(now())-timedelta(hours=24)]
            if len(recent)>=20:raise RuntimeError('BLS conservative rolling-24h request cap reached')
            ledger.append('provider_request',now(),{'provider':'BLS','at':now(),'start':y0,'end':y1})
            body={'seriesid':list(BLS_SERIES),'startyear':str(y0),'endyear':str(y1)}
            j=fetch.get('https://api.bls.gov/publicAPI/v1/timeseries/data/','bls_macro',method='POST',body=body,max_attempts=1)
            rows=parse_bls(j,now());all_rows=[r for r in all_rows if not y0<=int(r['Date'][:4])<=y1]+rows
            time.sleep(1)
        save_dataset(ledger,'bls_macro',sorted(all_rows,key=lambda r:(r['Date'],r['series'])),metadata=SOURCE_POLICY['bls'])
        status['bls_macro']={'status':'ok','rows':len(all_rows)}
    except Exception as e:
        status['bls_macro']={'status':'failed','error':str(e)}
        ledger.append('source_failure','bls_macro',dict(status['bls_macro'],at=now()))
    ledger.append('source_policy','official-domains-v1',SOURCE_POLICY)
    return status

if __name__=='__main__':
    ledger=Ledger();print(collect_extra(ledger,Fetcher(ledger,100)))
