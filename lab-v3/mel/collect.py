from __future__ import annotations
import argparse, json, time
from datetime import date, timedelta
from .core import Ledger, Fetcher, ROOT, now, day, num, write_json

SOURCES={
'spot_latest':'https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK',
'return_latest':'https://openapi.twse.com.tw/v1/indicesReport/MFI94U',
'futures':'https://openapi.taifex.com.tw/v1/DailyMarketReportFut',
'options':'https://openapi.taifex.com.tw/v1/DailyMarketReportOpt',
'dividends':'https://openapi.twse.com.tw/v1/exchangeReport/TWT48U_ALL',
'disclosures':'https://openapi.twse.com.tw/v1/opendata/t187ap04_L',
'revenue':'https://openapi.twse.com.tw/v1/opendata/t187ap05_L',
'institutions':'https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate',
'fx':'https://openapi.taifex.com.tw/v1/DailyForeignExchangeRates',
'margins':'https://openapi.taifex.com.tw/v1/IndexFuturesAndOptionsMargining',
'settlements':'https://openapi.taifex.com.tw/v1/FinalSettlementPriceFutures',
'option_settlements':'https://openapi.taifex.com.tw/v1/FinalSettlementPriceOptions',
'twse_schema':'https://openapi.twse.com.tw/swagger.json',
'taifex_schema':'https://openapi.taifex.com.tw/swagger.json'}

def price(ledger,symbol,d,close,volume,source,publication_known=False):
    if close is None or close<=0:return
    if d>date.today().isoformat():return
    ledger.append('price',symbol+':'+d,{'symbol':symbol,'date':d,'close':close,'volume':volume,'source':source,'retrieved_at':now(),'historical_publication_verified':publication_known,'historical_status':'research_only_until_publication_audit'})

def parse_month(ledger,j,symbol,source):
    rows=j.get('data',[])
    if not rows and j.get('stat')!='OK':raise ValueError(str(j.get('stat')))
    for r in rows:
        try:
            price(ledger,symbol,day(r[0]),num(r[4] if symbol=='TAIEX' else r[-1]),num(r[1]) if symbol=='TAIEX' else None,source)
        except (ValueError,IndexError):continue
    return len(rows)

def collect(start_year=None,only_history=False):
    ledger=Ledger();fetch=Fetcher(ledger,600);status={}
    if not only_history:
        for key,url in SOURCES.items():
            try:
                j=fetch.get(url,key)
                from .domains import save_dataset
                save_dataset(ledger,key,j)
                status[key]={'status':'ok','rows':len(j)}
                if key=='spot_latest':
                    for r in j:price(ledger,'TAIEX',day(r['Date']),num(r['TAIEX']),num(r['TradeVolume']),key)
                if key=='return_latest':
                    for r in j:
                        d=day(r.get('Date',r.get('日期','')))
                        vals=[num(v) for k,v in r.items() if k not in ['Date','日期']]
                        if vals:price(ledger,'TAIEX_TR',d,vals[-1],None,key)
            except Exception as e:status[key]={'status':'failed','error':str(e)}
            time.sleep(.5)
        for year in [date.today().year,date.today().year+1]:
            key=f'calendar_{year}'
            try:
                j=fetch.get(f'https://www.twse.com.tw/rwd/zh/holidaySchedule/holidaySchedule?date={year}0101&response=json',key)
                ledger.append('calendar',str(year),{'year':year,'data':j,'retrieved_at':now(),'market':'TWSE'})
                status[key]={'status':'ok'}
            except Exception as e:status[key]={'status':'failed','error':str(e)}
        for product,slug in [('TX','tX'),('MTX','mTX'),('TMF','tMF'),('TXO','tXO')]:
            try:
                html=fetch.get('https://www.taifex.com.tw/cht/2/'+slug,'spec_'+product,json_data=False)
                ledger.append('official_spec',product,{'product':product,'html':html,'observed_at':now(),'historical_valid_from':None})
            except Exception as e:status['spec_'+product]={'status':'failed','error':str(e)}
    today=date.today(); start=start_year or today.year-2
    months=[(y,m) for y in range(start,today.year+1) for m in range(1,13) if (y,m)<=(today.year,today.month)]
    # Most recent data first so a budget interruption leaves useful history.
    for y,m in reversed(months):
        for symbol,endpoint in [('TAIEX','afterTrading/FMTQIK'),('TAIEX_TR','TAIEX/MFI94U')]:
            key=f'{symbol}_{y}{m:02d}'; url=f'https://www.twse.com.tw/rwd/zh/{endpoint}?date={y}{m:02d}01&response=json'
            if ledger.has_key('historical_month',key) and (y,m)!=(today.year,today.month):continue
            try:
                j=fetch.get(url,key,cache=(y,m)!=(today.year,today.month)); n=parse_month(ledger,j,symbol,key)
                if n:ledger.append('historical_month',key,{'symbol':symbol,'year':y,'month':m,'rows':n,'source':url})
                print(key,n,flush=True)
            except Exception as e:print(key,str(e),flush=True)
            time.sleep(1.0)
    if not only_history:
        from .domains import collect_extra
        status.update(collect_extra(ledger,fetch))
        from .dividend_basis import collect as collect_dividend_anchor
        try:status['index_dividend_anchor']=collect_dividend_anchor(ledger,fetch)
        except Exception as e:
            status['index_dividend_anchor']={'status':'failed','error':str(e)}
            ledger.append('source_failure','index_dividend_anchor',dict(status['index_dividend_anchor'],at=now()))
        from .taiwan_vix import collect as collect_vix
        try:status['taiwan_vix']=collect_vix(ledger,fetch)
        except Exception as e:
            status['taiwan_vix']={'status':'failed','error':str(e)}
            ledger.append('source_failure','taiwan_vix',dict(status['taiwan_vix'],at=now()))
    ledger.append('collection_run',now(),{'completed_at':now(),'status':status,'requests':fetch.count})
    write_json(ROOT/'data/source_status.json',status)
    print(json.dumps({'integrity':ledger.verify(),'sources':status},ensure_ascii=False),flush=True)
    return fetch.count

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--start-year',type=int);p.add_argument('--only-history',action='store_true');a=p.parse_args();collect(a.start_year,a.only_history)
