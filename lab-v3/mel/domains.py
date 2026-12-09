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
    if prior and digest(prior['rows'])==digest(rows) and prior.get('metadata',{})==(metadata or {}):return prior['_id']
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
    # Explicit-date TWSE reports fix the undated/stale OpenAPI feed limitations.
    try:
        from .calendar import Calendar
        cal=Calendar(ledger.records('calendar'));market_date=cal.expected_close_date(datetime.fromisoformat(now()));compact=market_date.replace('-','')
        for key,path in [('margin_dated','marginTrading/MI_MARGN'),('breadth_dated','afterTrading/MI_INDEX'),('institution_cash','fund/BFI82U')]:
            try:
                extra='&type=ALLBUT0999' if key=='breadth_dated' else ''
                j=fetch.get(f'https://www.twse.com.tw/rwd/zh/{path}?date={compact}{extra}&response=json',key)
                rows=parse_dated_market(j,key)
                save_dataset(ledger,key,rows,metadata={'market_date':j['date'],'notes':[t.get('notes',[]) for t in j.get('tables',[])]})
                status[key]={'status':'ok','rows':len(rows),'market_date':market_date}
            except Exception as e:status[key]={'status':'failed','error':str(e)}
    except Exception as e:status['dated_market_reports']={'status':'failed','error':str(e)}
    try:
        html=fetch.get('https://www.cbc.gov.tw/tw/lp-640-1-1-20.html','cbc_policy_rate',json_data=False)
        rows=parse_cbc_policy(html,now())
        save_dataset(ledger,'cbc_policy_rate',rows,metadata={'license':'https://www.cbc.gov.tw/tw/cp-307-36676-DE020-1.html','use':'government open-data attribution; policy rate is not a term-matched option pricing rate'})
        status['cbc_policy_rate']={'status':'ok','rows':len(rows)}
    except Exception as e:status['cbc_policy_rate']={'status':'failed','error':str(e)}
    from .settlement_models import parse_history
    for kind,key,page,commodity in [('future','future_final_history','futIndxFSP',1),('option','option_final_history','optIndxFSP',2)]:
        try:
            url=f'https://www.taifex.com.tw/cht/5/{page}?start_year=2006&start_month=01&end_year={year}&end_month=12&commodityIds={commodity}'
            text=fetch.get(url,key,json_data=False);rows=parse_history(text,kind)
            save_dataset(ledger,key,rows,metadata={'license_dataset':'https://data.gov.tw/dataset/'+('28824' if kind=='future' else '22654'),'historical_publication_verified':False})
            status[key]={'status':'ok','rows':len(rows)}
        except Exception as e:status[key]={'status':'failed','error':str(e)}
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
    from .taiwan_macro import collect as collect_taiwan_macro
    status.update(collect_taiwan_macro(ledger,fetch))
    return status

def parse_dated_market(j,key):
    import re
    from .core import day
    if j.get('stat')!='OK' or not j.get('date'):raise ValueError('official dated report unavailable')
    d=day(j['date']);rows=[]
    if key=='institution_cash' and j.get('fields')==['單位名稱','買進金額','賣出金額','買賣差額']:
        return [dict(zip(j['fields'],r),Date=d) for r in j.get('data',[])]
    for table in j.get('tables',[]):
        fields=table.get('fields',[])
        if key=='margin_dated' and '今日餘額' in fields:
            for raw in table.get('data',[]):rows.append(dict(zip(fields,raw),Date=d))
        if key=='breadth_dated' and fields==['類型','整體市場','股票']:
            row={'Date':d,'universe':'listed_stocks'}
            for raw in table.get('data',[]):
                label=raw[0].split('(')[0];row[label]=num(re.sub(r'\(.*','',str(raw[2])))
            rows.append(row)
    if not rows:raise ValueError('expected dated report fields missing')
    return rows

def parse_cbc_policy(html,observed_at):
    import re
    from html import unescape
    from .core import day
    if not all(label in html for label in ['調整日期','重貼現率','擔保放款融通利率','短期融通利率']):raise ValueError('CBC rate table schema missing')
    values=[]
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>',html,re.S|re.I):
        cells=[unescape(re.sub('<[^>]+>','',x)).strip() for x in re.findall(r'<td[^>]*>(.*?)</td>',tr,re.S|re.I)]
        if len(cells)!=4 or not re.fullmatch(r'\d{4}/\d{1,2}/\d{1,2}',cells[0]):continue
        d=day(cells[0]);rates=[num(x) for x in cells[1:]]
        if d<=observed_at[:10] and all(x is not None and 0<=x<100 for x in rates):values.append((d,rates))
    if not values:raise ValueError('no valid CBC policy rate observations')
    d,rates=max(values)
    return [{'Date':observed_at[:10],'effective_date':d,'rediscount_rate':rates[0],'secured_lending_rate':rates[1],
      'short_term_lending_rate':rates[2],'interpretation':'current policy state observed on Date; adjustment date separately preserved'}]

if __name__=='__main__':
    ledger=Ledger();print(collect_extra(ledger,Fetcher(ledger,100)))
