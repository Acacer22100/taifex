"""Hash-locked, single-date research replay; isolated from forecasts/training."""
import json,hashlib
from datetime import datetime,timedelta
from decimal import Decimal,ROUND_HALF_UP,localcontext
from .core import ROOT,digest
from .reviewed_history import read_snapshot
from .settlement_models import parse_history

REQUIRED=['rounding2011','rounding2011_presentation','twse_20110518_disclosures','twse_20110518_close','official_201105_TX','official_201105_TXO','replay20110518_lock']


def sample_day(stream,closing):
    """Accept only the scoped historical date/native stream; never fill ticks."""
    if stream.get('date')!='20110518' or stream.get('stat')!='OK' or '100年05月18日' not in stream.get('title','') or '每15秒' not in stream.get('title',''):raise ValueError('wrong day/status/native15second title')
    fields=stream.get('fields',[])
    if fields.count('時間')!=1 or fields.count('發行量加權股價指數')!=1:raise ValueError('ambiguous index fields')
    rows=stream.get('data',[]);ti,vi=fields.index('時間'),fields.index('發行量加權股價指數')
    if len(rows)!=1081 or stream.get('total')!=len(rows):raise ValueError('incomplete/paged source')
    expected=[(datetime(2011,5,18,9)+timedelta(seconds=15*i)).strftime('%H:%M:%S') for i in range(1081)]
    if any(len(x)!=len(fields) for x in rows) or [x[ti] for x in rows]!=expected:raise ValueError('native order/grid/duplicate mismatch; no sorting or filling')
    if closing.get('date')!='20110518' or closing.get('stat')!='OK':raise ValueError('independent close day/status')
    cf=closing.get('fields',[])
    if cf.count('日期')!=1 or cf.count('發行量加權股價指數')!=1:raise ValueError('independent close schema')
    daily=[x for x in closing.get('data',[]) if x[cf.index('日期')]=='100/05/18']
    if len(daily)!=1:raise ValueError('independent close missing/ambiguous')
    close=daily[0][cf.index('發行量加權股價指數')].replace(',','')
    if Decimal(close)!=Decimal(rows[-1][vi].replace(',','')):raise ValueError('independent close differs')
    samples=[]
    for i,row in enumerate(rows):
        v=row[vi].replace(',','');number=Decimal(v)
        if not number.is_finite() or number<0:raise ValueError('invalid index value')
        if '13:00:00'<row[ti]<='13:25:00' or row[ti]=='13:30:00':samples.append({'order':len(samples)+1,'timestamp':'2011-05-18T'+row[ti]+'+08:00','role':'official_close' if row[ti]=='13:30:00' else 'regular','raw_row_index':i,'raw_display':row[vi],'value':v})
    if len(samples)!=101 or samples[-1]['role']!='official_close':raise ValueError('100+1 sample count')
    return samples,close


def regression_nearest(values,tick):
    """Synthetic rule arithmetic; not evidence of a product's historical tick."""
    values=[Decimal(str(x)) for x in values];tick=Decimal(str(tick))
    if not values or not tick.is_finite() or tick<=0 or any(not x.is_finite() or x<0 for x in values):raise ValueError('finite values and explicit positive tick required')
    with localcontext() as c:
        c.prec=80;return ((sum(values)/len(values))/tick).quantize(Decimal('1'),rounding=ROUND_HALF_UP)*tick


def reprice_locked(lock,raw,specs):
    """No inferred parameters, fallback date, alternative tick, or hard matching."""
    if lock.get('date')!='2011-05-18' or lock.get('contract')!='201105' or lock.get('products')!=['TX','TXO'] or lock.get('computation_performed') is not False:raise ValueError('outside locked date/products/precomputation scope')
    if len(lock['raw_sources'])!=6 or {s['id'] for s in lock['raw_sources']}!=set(REQUIRED)-{'replay20110518_lock'}:raise ValueError('locked source set incomplete/ambiguous')
    for s in lock['raw_sources']:
        if s['id'] not in raw or s['id'] not in specs or hashlib.sha256(raw[s['id']]).hexdigest()!=s['sha256'] or specs[s['id']]['sha256']!=s['sha256']:raise ValueError('locked original source SHA mismatch')
    rule,tick=specs['rounding2011'],specs['rounding2011_presentation']
    if rule.get('stated_publication_date')!='2011-05-04' or rule.get('effective_date')!='2011-05-18' or rule.get('first_applied_contract')!='201105':raise ValueError('rule publication/effective/firstcontract mismatch')
    if lock['rule']!={'source_id':'rounding2011','sha256':rule['sha256'],'publication_date':'2011-05-04','effective_date':'2011-05-18','method':'nearest_tick_midpoint_up','interval_seconds':15,'window_start_exclusive':'13:00:00','window_end_inclusive':'13:25:00','official_closing_time':'13:30:00','expected_samples':101}:raise ValueError('locked rule mismatch')
    if tick.get('settlement_ticks')!={'TX':'1','TXO':'1'} or tick.get('MTX_directly_listed') is not False or tick.get('applicability_verified_dates')!=['2011-05-18']:raise ValueError('historical settlement tick coverage mismatch')
    if lock['tick_evidence']['source_id']!='rounding2011_presentation' or lock['tick_evidence']['by_product']!=tick['settlement_ticks'] or lock['tick_evidence']['sha256']!=tick['sha256'] or lock['tick_evidence']['table_page']!=11:raise ValueError('locked product ticks mismatch')
    if lock['independent_close']['source_id']!='twse_20110518_close' or lock['independent_close']['sha256']!=specs['twse_20110518_close']['sha256']:raise ValueError('locked independent close source mismatch')
    samples,close=sample_day(json.loads(raw['twse_20110518_disclosures']),json.loads(raw['twse_20110518_close']))
    if samples!=lock['samples'] or digest(samples)!=lock['samples_sha256'] or close!=lock['independent_close']['value']:raise ValueError('locked 100+1 samples/order/closing differ')
    values=[Decimal(x['value']) for x in samples]
    with localcontext() as c:
        c.prec=80;total=sum(values);mean=total/101
        computed={p:(mean/Decimal(t)).quantize(Decimal('1'),rounding=ROUND_HALF_UP)*Decimal(t) for p,t in tick['settlement_ticks'].items()}
    # Separate integer/rational arithmetic independently checks exact rounding.
    cents=[v*100 for v in values]
    if any(v!=v.to_integral_value() for v in cents):raise ValueError('source precision not integer cents')
    numerator=sum(int(v) for v in cents);denominator=10100;quotient,remainder=divmod(numerator,denominator)
    independent=quotient+(2*remainder>=denominator)
    if any(v!=independent for v in computed.values()):raise ValueError('independent rational arithmetic differs')
    checks=[]
    for p,key,kind,product in [('TX','official_201105_TX','future','TAIEX_future_index'),('TXO','official_201105_TXO','option','TXO')]:
        rows=[x for x in parse_history(raw[key].decode('utf8'),kind) if x['contract']=='201105' and x['product']==product]
        locked=[x for x in lock['official_results'] if x['product']==p]
        if len(rows)!=1 or rows[0]['Date']!='2011-05-18' or len(locked)!=1 or Decimal(str(rows[0]['final_settlement']))!=Decimal(locked[0]['official_value']):raise ValueError('official locked result/date differs')
        if locked[0]['raw_source_id']!=key or locked[0]['raw_sha256']!=specs[key]['sha256']:raise ValueError('official result source identity/SHA differs')
        official=Decimal(locked[0]['official_value']);checks.append({'product':p,'date':'2011-05-18','contract':'201105','tick':'1','computed':str(computed[p]),'official':str(official),'signed_difference':str(computed[p]-official),'matches':computed[p]==official,'source_id':key,'raw_source_sha256':specs[key]['sha256']})
    match=all(x['matches'] for x in checks)
    return {'status':'single_date_matches' if match else 'single_date_mismatch','unique_market_dates_recomputed':1,'unique_market_dates_matched':int(match),'product_result_checks':2,
        'sample_count':101,'regular_sample_count':100,'closing_sample_count':1,'full_stream_rows':1081,'independent_closing_index':close,
        'sum':str(total),'decimal_precision':80,'mean_decimal':str(mean),'exact_mean_numerator':numerator,'exact_mean_denominator':denominator,
        'integer_quotient':quotient,'integer_remainder':remainder,'integer_rounded':independent,'decimal_integer_agree':True,
        'checks':checks,'limited_case_verified':match,'actual_case_discriminates_floor_vs_nearest':any(v!=Decimal(quotient) for v in computed.values()),
        'full_historical_price_certified':False,'historical_publication_vintage_verified':False,'original_archive_independently_verified':False}


def audit(sources,root=ROOT):
    specs={s['id']:s for s in sources};missing=[k for k in REQUIRED if k not in specs]
    result={'version':'settlement-rounding-history-v1','scope':'2011-05-18 TX/TXO shared TAIEX index case only',
        'publication_date':specs.get('rounding2011',{}).get('stated_publication_date'),'effective_date':specs.get('rounding2011',{}).get('effective_date'),
        'presentation_month':specs.get('rounding2011_presentation',{}).get('stated_publication_month'),'presentation_day_verified':False,
        'rounding_change_identified':all(k in specs for k in ['rounding2011','rounding2011_presentation']),'sample_lock_sha256':specs.get('replay20110518_lock',{}).get('sha256'),
        'sources':[{k:s.get(k) for k in ['id','url','sha256','reviewed_pages','official_source']} for s in sources if s['id'] in REQUIRED],
        'status':'missing_evidence','missing_sources':missing,'errors':[],'unique_market_dates_recomputed':0,'unique_market_dates_matched':0,'limited_case_verified':False,
        'MTX_recomputed':False,'january_tick_retroactively_certified':False,'april_recomputed':False,'full_historical_price_certified':False,
        'complete_intervening_version_chain_certified':False,
        'limitations':['2011/5/4公告、5/18適用的取位修訂，與2012延後收盤改版分開；簡報只載2011年5月，不推定5/2發布',
            '簡報11頁明列TX／TXO結算單位1點，8頁為示例；不是權利金交易tick，MTX未單列不代填',
            '101樣本、來源SHA、商品tick及日序先鎖定，再以十進位及獨立整數分數算術推算；不改參數配官方值',
            'TX／TXO共用同日指數，只算一個真實日期；該日均值向下取位亦同，不由結果反推版本',
            '只限此日研究復算；今日官方歷史回傳不證明當年原版封存或歷史可知時刻，完整歷史與其他13項仍待驗',
            '1月tick有界查找未補證，不用5月表倒填；4月未取得適用tick，未取樣或復算；原正式預測與交易閘門不變']}
    if missing:return result
    try:
        raw={k:read_snapshot(root,specs[k]) for k in REQUIRED};lock=json.loads(raw['replay20110518_lock']);result.update(reprice_locked(lock,raw,specs));result['sample_values_sha256']=lock['samples_sha256'];result['locked_at']=lock['locked_at']
    except (ValueError,KeyError,TypeError,IndexError,ArithmeticError,AttributeError) as e:result.update(status='invalid_evidence',errors=[str(e)])
    return result
