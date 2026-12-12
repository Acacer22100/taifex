"""Historical index-rule snapshots and date replay, isolated from valuation/gates."""
from datetime import datetime,time
from decimal import Decimal,ROUND_HALF_UP
from .core import TPE


def regression_sample_values(rule_id,rows,closing,*,basis,complete_stream,delayed=False):
    """Regression arithmetic only; the production report never reprices market data.

    Caller-supplied stream assertions are not evidence of real completeness. Do
    not interpret success here as certified timestamps or a market settlement.
    """
    if rule_id not in ['sampling2012','sampling2014']:raise ValueError('unreviewed sampling version')
    if basis!='timestamped_index_disclosures' or not complete_stream:raise ValueError('complete timestamped disclosures required; no minute OHLC')
    if not closing or closing.get('official_closing_index') is not True:raise ValueError('explicit official closing index required')
    def stamp(row):
        dt=datetime.fromisoformat(row['timestamp'])
        if dt.tzinfo is None:raise ValueError('timezone required')
        return dt.astimezone(TPE)
    close_time=stamp(closing);day=close_time.date();ct=close_time.time()
    if ct<time(13,30) or (delayed and ct<=time(13,30)) or (not delayed and ct!=time(13,30)):
        raise ValueError('closing event must match explicit regular/extended auction phase')
    selected={};seen=set()
    for row in rows:
        dt=stamp(row)
        if dt.date()!=day:raise ValueError('mixed index dates')
        if dt in seen:raise ValueError('ambiguous duplicate disclosure timestamp')
        seen.add(dt)
        if not time(13,0)<dt.time()<=time(13,25):continue
        seconds=(dt.hour*3600+dt.minute*60+dt.second)-(13*3600)
        if rule_id=='sampling2012' and (dt.microsecond or seconds%15):continue
        selected[dt]=Decimal(str(row['value']))
    if rule_id=='sampling2012' and len(selected)!=100:raise ValueError('incomplete fixed fifteen-second sample grid')
    if not selected:raise ValueError('missing sampled index disclosures')
    values=[selected[t] for t in sorted(selected)]+[Decimal(str(closing['value']))]
    if any(not x.is_finite() or x<0 for x in values):raise ValueError('invalid index value')
    return values


def regression_nearest_tick_mean(values,tick):
    """Synthetic regression math, not a certified historical contract tick."""
    values=[Decimal(str(v)) for v in values];tick=Decimal(str(tick))
    if not values or not tick.is_finite() or tick<=0 or any(not v.is_finite() or v<0 for v in values):raise ValueError('finite nonnegative index values and positive tick required')
    mean=sum(values)/len(values)
    return (mean/tick).quantize(Decimal('1'),rounding=ROUND_HALF_UP)*tick


def audit(sources,datasets,native_contract_dates):
    available={s['id']:s for s in sources};rules=[];rows=[]
    cohorts={2012:[('before','201202','2012-02-15',['TX','MTX','TXO']),('after','201203','2012-03-21',['TX','MTX','TXO'])],
        2014:[('before','201402','2014-02-19',['TX','MTX','TXO']),('first_named_weekly','201402W4','2014-02-26',['MTX','TXO']),('first_observed_tx_monthly','201403','2014-03-19',['TX'])]}
    for year in [2012,2014]:
        source=available.get(f'sampling{year}')
        if not source or source['kind']!='sampling_rule':continue
        rule={'id':source['id'],'publication_date':source['stated_publication_date'],'effective_date':source['effective_date'],
            'first_expiry_explicit_in_notice':source.get('first_expiry_explicit_in_notice'),
            'first_observed_post_monthly_cohort':{'contract':'201203','date':'2012-03-21','products':['TX','MTX','TXO']} if year==2012 else {'contract':'201403','date':'2014-03-19','products':['TX']},
            'source_sha256':source['sha256'],'url':source['url'],'observed_at':source['observed_at'],
            'definition':source['sampling_definition'],'historical_availability_certified':False}
        rules.append(rule)
        for phase,contract,expected,products in cohorts[year]:
            for product in products:
                ds=datasets.get('option_final_history' if product=='TXO' else 'future_final_history',{})
                official=[r for r in ds.get('rows',[]) if r['contract']==contract and r.get('product')==('TXO' if product=='TXO' else 'TAIEX_future_index')]
                if len(official)>1:raise ValueError('ambiguous official sampling boundary result')
                official=official[0] if official else {};native=native_contract_dates.get((product,contract),set());last=max(native) if native else None
                mode='prior_sampling_not_certified' if year==2012 and phase=='before' else 'fixed_15_second' if phase=='before' or year==2012 else 'each_index_disclosure'
                rows.append({'revision_year':year,'phase':phase,'product':product,'contract':contract,
                    'expected_contract_settlement_date':expected,'official_settlement_date':official.get('Date'),
                    'official_result_source_id':ds.get('_id'),'official_final_settlement_not_recomputed':official.get('final_settlement'),
                    'contract_date_matches':expected==official.get('Date'),'observed_last_native_day':last,
                    'native_last_day_matches':last==expected if last else None,'sampling_mode':mode,
                    'extended_close_clause_in_applicable_evidence':not (year==2012 and phase=='before'),
                    'explicit_first_in_notice':year==2014 and phase=='first_named_weekly',
                    'rule_source_id':source['id'],'rule_source_sha256':source['sha256'],
                    'index_timestamp_records_obtained':False,'actual_delayed_auction_observed':False,'price_recomputed':False})
    lead=available.get('sampling2019_lead');attachment=available.get('revision2019_attachment')
    from .market_interruption_history import audit as interruption_audit
    comparison=interruption_audit(sources)['domestic_formula_comparison']
    return {'version':'index-sampling-history-v2','scope':'TX/MTX/TXO selected 2012 and 2014 boundaries only',
        'rules':rules,'boundary_rows':rows,'contract_dates_matched':sum(r['contract_date_matches'] for r in rows),
        'native_last_days_matched':sum(r['native_last_day_matches'] is True for r in rows),
        'later_revision_lead':{'source_id':lead['id'],'publication_date':lead['stated_publication_date'],
            'effective_date':lead['effective_date'],'url':lead['url'],'attachment_verified':False,
            'attachment_obtained':bool(attachment),'domestic_formula_comparison_verified':comparison['reviewed_clauses_match'],
            'attachment_source_id':attachment['id'] if attachment else None,'full_attachment_verified':False,'is_closure_evidence':False} if lead else None,
        'price_recalculation_certified':False,'all_historical_versions_certified':False,
        'limitations':['日期核對不是價格復算；缺2012／2014實際時間戳指數流、延後收盤事件與當時tick實證',
            '2012來源證實固定15秒及延後收盤；另已保存2010／2011分鐘改15秒且向下取整原件，兩快照間捨入修訂鏈仍未驗',
            '2014改每次發布取樣，當時公告由15秒改10秒；5秒只是後續預計，不倒填到2月',
            '正常取樣13:00不含至13:25含，再加明確官方收盤指數；延後收盤只按原件處理最後收盤觀測，不用分鐘OHLC近似',
            '2012／2014為最接近適用期貨tick、中點向上；股票契約60分鐘窗口及其他商品不在本批認證範圍',
            '2012首個觀測後續月契約與2014公告指定首個週契約分開；官方共用指數結算表不當成獨立逐筆證據',
            '2019原附件國內計算段落已限定比對，其餘附件及立即前版未驗；仍非TWSE颱風原件' if comparison['reviewed_clauses_match'] else '2019idx1920為法令線索，附件未審；不是TWSE颱風原件']}
