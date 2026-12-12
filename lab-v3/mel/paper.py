"""Append-only paper execution engine. Daily closing quotes cannot open trades."""
from __future__ import annotations
from datetime import datetime
import math
from .core import now,digest
from .derivatives import payoff_summary,official_settlement
from .diagnostics import trade_metrics
from .paper_costs import position_costs,validation_report,VERSION as COST_VERSION

VERSION='timestamped-paper-v1'
CATALOG=[
 ('no_trade','不交易',[]),('future_long','期貨做多',[]),('future_short','期貨做空',[]),
 ('long_call','買進買權',[('C',0,1)]),('long_put','買進賣權',[('P',0,1)]),
 ('bull_call','多頭買權價差',[('C',0,1),('C',1,-1)]),('bear_put','空頭賣權價差',[('P',0,1),('P',-1,-1)]),
 ('long_straddle','買進跨式',[('C',0,1),('P',0,1)]),('long_strangle','買進勒式',[('P',-1,1),('C',1,1)]),
 ('butterfly','買權蝶式',[('C',-1,1),('C',0,-2),('C',1,1)]),
 ('iron_condor','鐵兀鷹',[('P',-2,1),('P',-1,-1),('C',1,-1),('C',2,1)]),('calendar','日曆價差',[])]

def aware(s):
    d=datetime.fromisoformat(s)
    if d.tzinfo is None:raise ValueError('timezone required')
    return d

def check_entry(intent,quotes,at,max_age_seconds=90,max_leg_skew_seconds=2):
    reasons=[];time=aware(at);issued=aware(intent['issued_at']);accepted=[]
    if intent.get('risk_action')!='PAPER_CANDIDATE':reasons.append('risk_gate_not_passed')
    if intent.get('distribution_validated') is not True:reasons.append('validated_target_distribution_missing')
    if intent.get('naked_short'):reasons.append('naked_short_not_eligible')
    times=[]
    for leg in intent['legs']:
        key=(leg['contract'],leg['strike'],leg['kind']);q=quotes.get(key)
        if not q:reasons.append('listed_leg_quote_missing');continue
        if q.get('quote_timestamp') is None:reasons.append('quote_timestamp_missing');continue
        try:stamp=aware(q['quote_timestamp']);received=aware(q['received_at'])
        except (ValueError,TypeError,KeyError):reasons.append('invalid_quote_availability');continue
        times.append(stamp)
        if stamp<=issued:reasons.append('quote_not_after_prediction')
        if received<stamp or received>time or stamp>time:reasons.append('invalid_quote_availability')
        if (time-stamp).total_seconds()>max_age_seconds:reasons.append('stale_quote')
        if q.get('tradable_session') is not True:reasons.append('not_tradable_session')
        bid,ask=q.get('bid'),q.get('ask');size=q.get('ask_size') if leg['quantity']>0 else q.get('bid_size')
        if bid is None or ask is None or not all(math.isfinite(v) for v in [bid,ask]) or bid<=0 or ask<bid:reasons.append('invalid_bid_ask');continue
        if (ask-bid)/((ask+bid)/2)>.15:reasons.append('spread_too_wide')
        if size is None or size<abs(leg['quantity']):reasons.append('insufficient_displayed_depth')
        if q.get('listed') is not True:reasons.append('listing_not_verified')
        if any(intent.get(k) is None for k in ['fee_per_contract','tax_rate','slippage_points']):reasons.append('cost_assumptions_missing')
        elif any(not math.isfinite(intent[k]) or intent[k]<0 for k in ['fee_per_contract','tax_rate','slippage_points']):reasons.append('invalid_cost_assumptions')
        accepted.append(dict(leg,premium=ask if leg['quantity']>0 else bid,quote_timestamp=q['quote_timestamp'],quote_id=q.get('source_record_id')))
    if times and (max(times)-min(times)).total_seconds()>max_leg_skew_seconds:reasons.append('multi_leg_snapshot_not_synchronous')
    if not intent['legs']:reasons.append('no_legs')
    return {'action':'NO_TRADE' if reasons else 'OPEN_PAPER','reasons':sorted(set(reasons)),'fills':[] if reasons else accepted,
      'fill_model':'displayed side and size; hypothetical paper fill, not guaranteed execution','live_trading':False}

def settle_position(position,rows):
    if not position.get('legs'):return {'status':'settlement_cost_unknown','reason':'cost_legs_missing','net_pnl':None}
    prices=[]
    for leg in position['legs']:
        value=official_settlement(rows,position.get('product','TXO'),leg['contract'],leg['expiry'])
        if value is None:return {'status':'awaiting_official_settlement','net_pnl':None}
        prices.append(value)
    if len(set(leg['expiry'] for leg in position['legs']))>1:return {'status':'calendar_requires_leg_cashflows_and_mark_to_market','net_pnl':None}
    if len(set(prices))!=1:return {'status':'inconsistent_official_settlements','net_pnl':None}
    costs=position_costs(position,settlement_index=prices[0])
    if costs['status']!='calculated':return {'status':'settlement_cost_unknown','reason':costs['status'],'net_pnl':None,'cost_breakdown':costs}
    return {'status':'settled','net_pnl':costs['net_pnl'],'net_pnl_decimal':costs['net_pnl_decimal'],
      'official_settlement':prices[0],'cost_basis':costs['cost_label'],'caller_cost_label':position.get('cost_label'),
      'cost_model_version':COST_VERSION,'actual_tax_paid_known':False,'cost_breakdown':costs}

def mark_to_market(position,quotes,at):
    exit_prices=[]
    for leg in position['legs']:
        q=quotes.get((leg['contract'],leg['strike'],leg['kind']))
        if not q or not q.get('quote_timestamp'):return {'status':'missing_exit_quotes','net_pnl':None}
        stamp=aware(q['quote_timestamp']);current=aware(at)
        if not q.get('received_at') or aware(q['received_at'])>current or aware(q['received_at'])<stamp or stamp<aware(position['opened_at']) or stamp>current or (current-stamp).total_seconds()>90:return {'status':'stale_or_invalid_exit_quote','net_pnl':None}
        if q.get('bid') is None or q.get('ask') is None or q['bid']<=0 or q['ask']<q['bid']:return {'status':'invalid_exit_bid_ask','net_pnl':None}
        price=q.get('bid') if leg['quantity']>0 else q.get('ask')
        if price is None:return {'status':'missing_exit_quotes','net_pnl':None}
        exit_prices.append(price)
    costs=position_costs(position,exit_prices=exit_prices,exit_at=at)
    if costs['status']!='calculated':return {'status':'exit_cost_unknown','reason':costs['status'],'net_pnl':None,'mark_is_execution':False,'cost_breakdown':costs}
    return {'status':'marked_with_observed_exit_quotes','net_pnl':costs['net_pnl'],'net_pnl_decimal':costs['net_pnl_decimal'],
      'exit_time':at,'mark_is_execution':False,'cost_model_version':COST_VERSION,'actual_tax_paid_known':False,'cost_breakdown':costs}

def screen(options,spot):
    rows=options.get('chain',[]);contracts=sorted({r['contract'] for r in rows if r.get('expiry') and r['session']=='一般'});out=[]
    for sid,name,definition in CATALOG:
        rec={'strategy_id':sid,'name':name,'version':VERSION,'status':'blocked','trades':0,'net_pnl':None,
          'entry_rule':'only a later, fresh, synchronous, listed two-sided quote after prediction and risk approval',
          'exit_rule':'observed later quotes or exact official final settlement; never ordinary close substitution',
          'capital_rule':'fixed policy risk limits; no actual money','cost_label':'fees/taxes/slippage must be explicit before paper entry',
          'required':['validated settlement P distribution','timestamps and displayed depth','cost and margin review'],'executable':False,'legs':[]}
        if sid=='no_trade':rec.update(status='active_safety_baseline',net_pnl=0);out.append(rec);continue
        if not definition:
            rec['reason']='future contract entry / calendar mark-to-market requires prospective quoted data';out.append(rec);continue
        for contract in contracts:
            chain=[r for r in rows if r['contract']==contract and r['session']=='一般'];strikes=sorted({r['strike'] for r in chain if r['strike'] is not None})
            if not strikes or spot is None:continue
            center=min(range(len(strikes)),key=lambda i:abs(strikes[i]-spot));legs=[]
            for kind,offset,qty in definition:
                index=center+offset
                if not 0<=index<len(strikes):break
                row=next((r for r in chain if r['kind']==kind and r['strike']==strikes[index] and r['quote_valid_for_research']),None)
                if not row:break
                legs.append({'kind':kind,'strike':row['strike'],'quantity':qty,'premium':row['ask'] if qty>0 else row['bid'],'contract':contract,'expiry':row['expiry']})
            if len(legs)!=len(definition):continue
            # Iron-condor / butterfly widths must match; other spacings are explicitly retained.
            result=payoff_summary(legs,50)
            rec.update(legs=legs,contract=contract,theoretical_payoff_before_fees=result,status='daily_quote_scenario_only',quote_date=chain[0]['date'])
            break
        out.append(rec)
    return out

def run(ledger,options,spot,datasets,risk):
    catalog=screen(options,spot);at=now();forecasts=[f for f in ledger.records('forecast') if f['symbol']=='TAIEX'];latest=forecasts[-1] if forecasts else None
    if latest:
        for candidate in catalog:
            if not candidate['legs']:continue
            key=latest['_id']+':'+candidate['strategy_id']+':'+VERSION
            if ledger.has_key('paper_decision',key):continue
            intent={'strategy_id':candidate['strategy_id'],'forecast_id':latest['_id'],'issued_at':at,'prediction_issued_at':latest['issued_at'],
              'legs':candidate['legs'],'risk_action':risk['action'],'distribution_validated':False,'fee_per_contract':None,'tax_rate':None,'slippage_points':None,'naked_short':False}
            # Current official EOD feed has no timestamp/depth. Do not fabricate either field.
            quotes={(r['contract'],r['strike'],r['kind']):dict(r,received_at=datasets.get('options',{}).get('retrieved_at'),listed=True) for r in options.get('chain',[])}
            decision=check_entry(intent,quotes,at);ledger.append('paper_decision',key,dict(decision,strategy_id=candidate['strategy_id'],at=at,forecast_id=latest['_id'],version=VERSION))
    settlement_rows=datasets.get('option_settlements',{}).get('rows',[])
    for position in ledger.records('paper_open'):
        if ledger.has_key('paper_settlement',position['_id']):continue
        result=settle_position(position,settlement_rows)
        if result['status']=='settled':ledger.append('paper_settlement',position['_id'],dict(result,position_id=position['_id'],verified_at=now()))
    closed=ledger.records('paper_settlement')
    return {'version':VERSION,'cost_model_version':COST_VERSION,'cost_model_validation':validation_report(),
      'existing_settlement_cost_versions':sorted(set(r.get('cost_model_version','legacy_unverified') for r in closed)),
      'existing_settlements_recomputed':False,'actual_costs_verified':False,
      'catalog':catalog,'decisions':ledger.records('paper_decision')[-20:],
      'statistics':trade_metrics([r['net_pnl'] for r in closed],1_000_000),'reference_capital_label':'hypothetical research capital; not user funds',
      'open_positions':len(ledger.records('paper_open'))-len(closed),'live_trading':False,
      'automatic_entries_enabled':False,'missing':['licensed timestamped quotes and depth','validated target-specific distribution','cost/margin review']}
