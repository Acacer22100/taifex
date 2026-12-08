"""Official daily numeric observations with source, availability and publication review."""
from __future__ import annotations
import json,math,re
from datetime import datetime,date,timedelta
from .core import ROOT,TPE,now

SOURCE='https://www.taifex.com.tw/cht/7/vixDaily3MNew'
TERMS='https://www.taifex.com.tw/cht/edu/userTerms'
DOWNLOAD='https://www.taifex.com.tw/file/taifex/Dailydownload/vix/log2data/'


def aware(value):
    at=datetime.fromisoformat(value)
    if at.tzinfo is None:raise ValueError('timezone required')
    return at.astimezone(TPE)


def configuration():
    path=ROOT/'config/data-rights.json'
    return json.loads(path.read_text('utf8')).get('taiwan_vix',{}) if path.exists() else {}


def rights_reasons(grant,at):
    at=aware(at);reasons=[]
    if grant.get('data_use_basis')=='public_factual_numeric_observations':
        for key in ['enabled','user_publication_authorized','numeric_observations_only']:
            if grant.get(key) is not True:reasons.append(key+'_not_confirmed')
        if grant.get('official_url')!=SOURCE:reasons.append('official_source_not_confirmed')
        if grant.get('review_reference')!='https://www.tipo.gov.tw/tw/copyright/692-15747.html':
            reasons.append('factual_data_review_missing')
        try:
            if aware(grant['reviewed_at'])>at:reasons.append('authorization_not_yet_reviewed')
        except (ValueError,KeyError,TypeError):reasons.append('authorization_review_time_missing_or_invalid')
        return reasons
    for key in ['enabled','collection_authorized','public_redistribution_authorized']:
        if grant.get(key) is not True:reasons.append(key+'_not_confirmed')
    if not str(grant.get('evidence_reference') or '').strip():reasons.append('authorization_evidence_missing')
    try:
        if aware(grant['reviewed_at'])>at:reasons.append('authorization_not_yet_reviewed')
        if grant.get('expires_at') and aware(grant['expires_at'])<=at:reasons.append('authorization_expired')
    except (ValueError,KeyError,TypeError):reasons.append('authorization_review_time_missing_or_invalid')
    return reasons


def parse_daily(text,retrieved_at):
    at=aware(retrieved_at);lines=text.lstrip('\ufeff').splitlines()
    if not lines or not all(label in lines[0] for label in ['交易日期','時間','臺指選擇權波動率指數','收盤前1分鐘平均指數']):
        raise ValueError('official daily VIX schema missing')
    rows=[];seen=set()
    for line in lines[1:]:
        if not line.strip() or set(line.replace('\t','').replace(' ',''))<=set('-'):continue
        fields=line.split()
        if len(fields)!=4 or not re.fullmatch(r'\d{8}',fields[0]):raise ValueError('invalid daily VIX row')
        d=datetime.strptime(fields[0],'%Y%m%d').date()
        if fields[1]!='13450000':raise ValueError('not an official 13:45 daily close')
        if d>at.date():raise ValueError('future VIX observation')
        if d in seen:raise ValueError('duplicate daily VIX observation')
        close=float(fields[2]);avg=None if fields[3] in ['--','-'] else float(fields[3])
        if not math.isfinite(close) or close<=0 or avg is not None and (not math.isfinite(avg) or avg<=0):
            raise ValueError('invalid VIX value')
        quote=d.isoformat()+'T13:45:00+08:00'
        if aware(quote)>at:raise ValueError('future VIX timestamp')
        rows.append({'Date':d.isoformat(),'quote_timestamp':quote,'close':close,'one_minute_average':avg,
                     'unit':'index_points','historical_publication_verified':False})
        seen.add(d)
    if not rows:raise ValueError('no daily VIX observations')
    return sorted(rows,key=lambda r:r['Date'])


def collect(ledger,fetch,grant=None,at=None):
    at=at or now();grant=configuration() if grant is None else grant
    reasons=rights_reasons(grant,at)
    if reasons:return {'status':'authorization_required','rows':0,'network_requests':0,'reasons':reasons,'official_url':SOURCE}
    current=aware(at).date().replace(day=1);previous=(current-timedelta(days=1)).replace(day=1)
    # The publication review is recorded separately from an explicit provider licence.
    rows=[]
    for month in [previous,current]:
        url=DOWNLOAD+month.strftime('%Y%m')+'new.txt'
        text=fetch.get(url,'taiwan_vix',json_data=False,encoding='big5',cache=month!=current)
        rows.extend(parse_daily(text,at))
    from .domains import save_dataset
    save_dataset(ledger,'taiwan_vix',rows,at=at,metadata={'official_url':SOURCE,
      'publication_enabled':True,'data_use_basis':grant.get('data_use_basis','explicit_provider_authorization'),
      'review_reference':grant.get('review_reference'),'evidence_reference':grant.get('evidence_reference'),
      'source_files':[DOWNLOAD+m.strftime('%Y%m')+'new.txt' for m in [previous,current]],
      'measure':'official_daily_close; one-minute average is separate'})
    return {'status':'ok','rows':len(rows),'official_url':SOURCE}


def public_state(dataset=None,grant=None,at=None,cal=None):
    at=at or now();grant=configuration() if grant is None else grant;reasons=rights_reasons(grant,at)
    state={'status':'authorization_required','value':None,'annualized_volatility':None,'one_minute_average':None,
      'observation_date':None,'quote_timestamp':None,'available_at':None,'unit':'index_points',
      'measure':'official_daily_close','source':'TAIFEX TAIWAN VIX','official_url':SOURCE,'terms_url':TERMS,
      'collection_enabled':not reasons,'publication_enabled':not reasons,
      'data_use_basis':grant.get('data_use_basis','explicit_provider_authorization'),
      'review_reference':grant.get('review_reference'),
      'eligible_for_model':False,'historical_publication_verified':False,'reasons':reasons,
      'message':'官方數值待資料使用授權確認；可先至期交所查詢'}
    if reasons:return state
    dataset=dataset or {};meta=dataset.get('metadata',{})
    facts=grant.get('data_use_basis')=='public_factual_numeric_observations'
    permitted=(meta.get('publication_enabled') is True and meta.get('data_use_basis')==grant['data_use_basis']
               and meta.get('review_reference')==grant['review_reference']) if facts else (
               (meta.get('publication_enabled') is True or meta.get('public_redistribution_authorized') is True)
               and meta.get('evidence_reference')==grant.get('evidence_reference'))
    if not permitted:
        state.update(status='missing',message='等待符合來源與發布設定的官方日資料');return state
    observed=dataset.get('retrieved_at')
    if not observed or aware(observed)>aware(at):
        state.update(status='missing',message='資料首次可得時間尚未通過檢查');return state
    rows=[r for r in dataset.get('rows',[]) if r.get('Date','9999')<=aware(at).date().isoformat()
          and r.get('quote_timestamp') and aware(r['quote_timestamp'])<=aware(at)
          and isinstance(r.get('close'),(int,float)) and math.isfinite(r['close']) and r['close']>0]
    if not rows:state.update(status='missing',message='尚無合格官方收盤資料');return state
    row=max(rows,key=lambda r:r['Date']);expected=cal.expected_close_date(aware(at)) if cal else None
    fresh=row['Date']==expected if expected else (aware(at).date()-date.fromisoformat(row['Date'])).days<=4
    state.update(status='ready' if fresh else 'stale',value=row['close'],annualized_volatility=row['close']/100,
      one_minute_average=row.get('one_minute_average'),observation_date=row['Date'],quote_timestamp=row['quote_timestamp'],
      available_at=observed,eligible_for_model=fresh,message='官方每日收盤；非即時行情' if fresh else '已保存的官方值；等待更新')
    state['official_data_url']=DOWNLOAD+row['Date'][:7].replace('-','')+'new.txt'
    return state
