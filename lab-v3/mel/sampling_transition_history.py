"""Scoped 2010/2011 rule and single-day data evidence; no production repricing."""
import json
from datetime import datetime,timedelta
from decimal import Decimal,ROUND_FLOOR
from .core import ROOT
from .reviewed_history import read_snapshot


def regression_floor_tick_mean(values,tick):
    """Synthetic arithmetic only; caller-supplied tick is not historical proof."""
    values=[Decimal(str(x)) for x in values];tick=Decimal(str(tick))
    if not values or not tick.is_finite() or tick<=0 or any(not x.is_finite() or x<0 for x in values):raise ValueError('finite nonnegative values and positive explicit tick required')
    return ((sum(values)/len(values))/tick).quantize(Decimal('1'),rounding=ROUND_FLOOR)*tick


def inspect_day_payload(stream,closing):
    """Validate today's official historical response, never invent/resample ticks.

    Historical tick is deliberately unproved. A valid response permits data
    acceptance only; this routine does not compute a mean or settlement price.
    """
    result={'target_date':'2011-01-19','raw_rows':len(stream.get('data',[])),
        'timestamp_rows_obtained':0,'eligible_regular_rows':0,'closing_rows':0,
        'price_recomputed_cases':0,'historical_tick_verified':False,'historical_tick':None,
        'historical_publication_vintage_verified':False,'original_archive_independently_verified':False,
        'status':'unverified','errors':[]}
    try:
        if stream.get('stat')!='OK' or stream.get('date')!='20110119':raise ValueError('requested/returned date or status mismatch')
        if '100年01月19日' not in stream.get('title','') or '每15秒' not in stream['title']:raise ValueError('historical date and native fifteen-second title required; no current five-second grid')
        fields=stream.get('fields',[])
        if fields.count('時間')!=1 or fields.count('發行量加權股價指數')!=1:raise ValueError('ambiguous index columns')
        ti,vi=fields.index('時間'),fields.index('發行量加權股價指數');rows=stream.get('data',[])
        if stream.get('total')!=len(rows):raise ValueError('incomplete/paged official response')
        parsed={}
        for row in rows:
            if len(row)!=len(fields):raise ValueError('row width mismatch')
            stamp=datetime.strptime(row[ti],'%H:%M:%S').time()
            if stamp in parsed:raise ValueError('duplicate disclosure timestamp')
            value=Decimal(row[vi].replace(',',''))
            if not value.is_finite() or value<0:raise ValueError('invalid index value')
            parsed[stamp]=value
        start=datetime(2011,1,19,9);expected={(start+timedelta(seconds=i*15)).time() for i in range(1081)}
        if set(parsed)!=expected:raise ValueError('missing/extra native fifteen-second disclosure times; no filling')
        if closing.get('stat')!='OK' or closing.get('date')!='20110119':raise ValueError('independent close response date/status mismatch')
        cf=closing.get('fields',[])
        if cf.count('日期')!=1 or cf.count('發行量加權股價指數')!=1:raise ValueError('independent close schema')
        target=[x for x in closing.get('data',[]) if x[cf.index('日期')]=='100/01/19']
        if len(target)!=1:raise ValueError('missing/ambiguous independent closing day')
        official=Decimal(target[0][cf.index('發行量加權股價指數')].replace(',',''))
        if not official.is_finite() or official!=parsed[datetime(2011,1,19,13,30).time()]:raise ValueError('independent official closing index differs')
        selected=[t for t in parsed if datetime(2011,1,19,13).time()<t<=datetime(2011,1,19,13,25).time()]
        if len(selected)!=100:raise ValueError('wrong regular settlement sample count')
        result.update(timestamp_rows_obtained=len(parsed),eligible_regular_rows=100,closing_rows=1,
            independent_closing_index=str(official),closing_value_matches=True,native_interval_seconds=15,
            status='historical_data_obtained_historical_tick_pending')
    except (ValueError,KeyError,TypeError,IndexError,ArithmeticError) as e:result['errors'].append(str(e))
    return result


def audit(sources,datasets,native_contract_dates,root=ROOT):
    have={s['id']:s for s in sources};rule=have.get('sampling2010');rows=[]
    for contract,expected,mode in [('201012','2010-12-15','minute_26_floor'),('201101','2011-01-19','fifteen_second_101_floor')]:
        if not rule:break
        for product in ['TX','MTX','TXO']:
            ds=datasets.get('option_final_history' if product=='TXO' else 'future_final_history',{})
            found=[x for x in ds.get('rows',[]) if x.get('contract')==contract and x.get('product')==('TXO' if product=='TXO' else 'TAIEX_future_index')]
            if len(found)>1:raise ValueError('ambiguous official transition settlement')
            value=found[0] if found else {};native=native_contract_dates.get((product,contract),set());last=max(native) if native else None
            rows.append({'product':product,'contract':contract,'expected_date':expected,'official_date':value.get('Date'),
                'contract_date_matches':value.get('Date')==expected,'official_final_settlement_not_recomputed':value.get('final_settlement'),
                'official_result_source_id':ds.get('_id'),'observed_last_native_day':last,'native_last_day_matches':last==expected if last else None,
                'sampling_mode':mode,'rule_source_id':rule['id'],'rule_source_sha256':rule['sha256'],'price_recomputed':False})
    ids=['sampling2010','sampling2011_taifex_rollout','sampling2011_twse_annual']
    versions=[{k:s.get(k) for k in ['id','url','sha256','stated_publication_date','effective_date','rollout_date','first_expiry_date','first_revised_final_price_contract','reviewed_pages']} for s in sources if s['id'] in ids]
    a,b=have.get('twse_20110119_disclosures'),have.get('twse_20110119_close')
    probe=inspect_day_payload(json.loads(read_snapshot(root,a)),json.loads(read_snapshot(root,b))) if a and b else {'status':'official_data_missing','timestamp_rows_obtained':0,'price_recomputed_cases':0,'historical_tick_verified':False,'errors':['captured official response missing']}
    probe.update(source_ids=[s['id'] for s in [a,b] if s],source_sha256=[s['sha256'] for s in [a,b] if s],
        data_form_source_id='twse_index_form' if 'twse_index_form' in have else None,
        independent_close_form_source_id='twse_close_form' if 'twse_close_form' in have else None,
        historical_tick_gap='No applicable dated TX/MTX tick-value original obtained in this bounded loop; do not backfill current1point or infer from official settlement9083',
        not_price_replay=True)
    return {'version':'sampling-transition-history-v1','scope':'TX/MTX/TXO201012/201101 rule/date evidence; one TWSE2011-01-19 data probe',
        'sources':versions,'rule_evidence_complete':all(x in have for x in ids),
        'publication_date':rule.get('stated_publication_date') if rule else None,'effective_date':rule.get('effective_date') if rule else None,
        'disclosure_rollout_date':'2011-01-17' if all(x in have for x in ids) else None,
        'first_applied_contract':'201101' if rule else None,'first_expiry_date':'2011-01-19' if all(x in have for x in ids) else None,
        'definition':rule.get('sampling_definition') if rule else None,'boundary_rows':rows,
        'contract_dates_matched':sum(x['contract_date_matches'] for x in rows),'native_last_days_matched':sum(x['native_last_day_matches'] is True for x in rows),
        'synthetic_rounding_divergence':{'mean':'100.75','tick':'1','floor_result':str(regression_floor_tick_mean(['100.75'],'1')),'nearest_result':'101','synthetic_only':True,'historical_tick_proof':False},
        'day_probe':probe,'market_prices_recomputed':0,'intervening_rounding_version_chain_verified':False,'all_historical_versions_certified':False,
        'limitations':['2010/12/15公告、12/16生效、2011/1/17揭示切換及1/19首個到期分欄；不以生效日錯套201012',
            '十一種契約由分鐘26筆改15秒101筆且向下取適用期貨tick；臺灣50／MSCI早已15秒，個股221筆另外列',
            '2012原件採最接近tick；另已補2011/5/18向下改最接近修訂，不能因此認證全部中間版本鏈',
            '一日官方歷史回傳與獨立收盤已保存；不是當年封存原版或歷史可知時間的獨立認證',
            '歷史tick原件仍缺，故價格復算0；不以當前1點、官方結果反推tick或分鐘OHLC替代',
            '單日資料不外推2012／2014或其他商品；原13項、前瞻、即時深度及實際成交門檻不變']}
