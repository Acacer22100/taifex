"""Government-licensed Taiwan macro series, with current-vintage timestamps."""
from __future__ import annotations
import re,unicodedata,xml.etree.ElementTree as ET
from datetime import datetime,timedelta
from .core import now,num

URLS={
 'tw_money':'https://cpx.cbc.gov.tw/API/DataAPI/Get?FileName=EF15M01',
 'tw_cpi':'https://ws.dgbas.gov.tw/001/Upload/461/relfile/11525/230555/pr0101a1m.xml',
 'tw_gdp':'https://ws.dgbas.gov.tw/001/Upload/461/relfile/11525/230514/na8101a1q.xml',
 'tw_unemployment':'https://ws.dgbas.gov.tw/001/Upload/461/relfile/11525/230038/mp0101a07.xml',
 'tw_macro_summary':'https://apiservice.mol.gov.tw/OdService/download/A17030000J-000016-xC8'}
LICENSES={'tw_money':'https://data.gov.tw/dataset/6024','tw_cpi':'https://data.gov.tw/dataset/6019','tw_macro_summary':'https://data.gov.tw/dataset/13228'}
LICENSES['tw_gdp']='https://data.gov.tw/dataset/44212'
LICENSES['tw_unemployment']='https://data.gov.tw/dataset/6637'

def period(s):
    match=re.fullmatch(r'(\d{4})M?(\d{2})',s)
    if not match or not 1<=int(match[2])<=12:raise ValueError('invalid monthly observation period')
    return f'{match[1]}-{match[2]}-01'

def parse_money(j):
    structure=j['data']['structure'];items=[unicodedata.normalize('NFKC',r['data']).replace(' ','') for r in structure['Table1']]
    types=[r['data'] for r in structure['Table2']]
    if types!=['原始值','年增率']:raise ValueError('CBC money dimension order changed')
    columns={name:next((i for i,label in enumerate(items) if label.endswith(name)),None) for name in ['M1B','M2']}
    if any(i is None for i in columns.values()):raise ValueError('CBC money series missing')
    out=[]
    for raw in j['data']['dataSets']:
        if len(raw)!=1+len(items)*2:raise ValueError('CBC money row dimension mismatch')
        d=period(raw[0]);row={'Date':d,'series':'CBC daily-average monthly money aggregates','unit':'million TWD; YoY percent'}
        for name,i in columns.items():row[name]=num(raw[1+2*i]);row[name+'_yoy']=num(raw[2+2*i])
        out.append(row)
    if not out:raise ValueError('empty CBC money response')
    return sorted(out,key=lambda r:r['Date'])

def parse_cpi(text):
    root=ET.fromstring(text);out=[]
    for obs in root.findall('.//Obs'):
        label=obs.findtext('Item','');kind=obs.findtext('TYPE','')
        if not label.startswith('總指數') or obs.findtext('FREQ')!='M' or kind not in ['原始值','年增率(%)']:continue
        d=period(obs.findtext('TIME_PERIOD',''));out.append({'Date':d,'measure':'level' if kind=='原始值' else 'yoy_percent',
          'value':num(obs.findtext('Item_VALUE')),'index_definition':label,'unit':'published index base' if kind=='原始值' else 'percent'})
    if not out:raise ValueError('DGBAS total CPI series missing')
    return sorted(out,key=lambda r:(r['Date'],r['measure']))

def parse_summary(j):
    if not isinstance(j,list):raise ValueError('expected government indicator rows')
    out=[]
    for raw in j:
        d=period(str(raw['日期（月別）']));out.append({'Date':d,'reported_growth_percent':num(raw.get('經濟成長率')),
          'unemployment_percent':num(raw.get('失業率（百分比）')),
          'growth_interpretation':'official summary reported growth; do not interpret as a one-month growth rate'})
    if not out:raise ValueError('government macro summary empty')
    return sorted(out,key=lambda r:r['Date'])

def parse_gdp(text):
    import calendar
    root=ET.fromstring(text);out=[]
    for obs in root.findall('.//Obs'):
        if obs.findtext('Item')!='經濟成長率(%)' or obs.findtext('FREQ')!='Q' or obs.findtext('TYPE')!='原始值':continue
        code=obs.findtext('TIME_PERIOD','');match=re.fullmatch(r'(\d{4})Q([1-4])',code)
        if not match:continue
        year,month=int(match[1]),int(match[2])*3;d=f'{year}-{month:02d}-{calendar.monthrange(year,month)[1]}'
        out.append({'Date':d,'period':code,'growth_percent':num(obs.findtext('Item_VALUE')),'unit':'percent','vintage':'current official quarterly release; revisions not historically backfilled'})
    if not out:raise ValueError('DGBAS quarterly GDP growth missing')
    return sorted(out,key=lambda r:r['Date'])

def parse_unemployment(text):
    root=ET.fromstring(text);out=[]
    for obs in root.findall('.//失業率'):
        code=obs.findtext('年月別_Year_and_month','')
        if not re.fullmatch(r'\d{4}M\d{2}',code):continue # Annual aggregates are not monthly data.
        out.append({'Date':period(code),'unemployment_percent':num(obs.findtext('總計_Total_百分比')),'unit':'percent','seasonal_adjustment':'unadjusted official total'})
    if not out:raise ValueError('DGBAS monthly total unemployment missing')
    return sorted(out,key=lambda r:r['Date'])

def collect(ledger,fetch):
    from .domains import latest,save_dataset
    result={}
    for key,url in URLS.items():
        try:
            prior=latest(ledger,key)
            # Large monthly XML is refreshed at most every six hours; no fabricated release-time backfill.
            snapshots=[r['retrieved_at'] for r in ledger.records('snapshot') if r.get('source')==key]
            last_fetch=max(snapshots) if snapshots else prior.get('retrieved_at') if prior else None
            if prior and last_fetch and datetime.fromisoformat(now())-datetime.fromisoformat(last_fetch)<timedelta(hours=6):
                result[key]={'status':'stored','rows':len(prior['rows']),'reason':'six_hour_official_macro_cache'};continue
            raw=fetch.get(url,key,json_data=key not in ['tw_cpi','tw_gdp','tw_unemployment'],encoding='utf-8')
            rows=parse_cpi(raw) if key=='tw_cpi' else parse_gdp(raw) if key=='tw_gdp' else parse_unemployment(raw) if key=='tw_unemployment' else parse_money(raw) if key=='tw_money' else parse_summary(raw)
            save_dataset(ledger,key,rows,metadata={'license_dataset':LICENSES[key],'historical_publication_verified':False,'publication_time':'first_observed_only'})
            result[key]={'status':'ok','rows':len(rows)}
        except Exception as e:result[key]={'status':'failed','error':str(e)}
    return result
