"""Explicit research costs; current-source arithmetic is not actual paid tax."""
import json
from datetime import datetime
from decimal import Decimal,InvalidOperation,ROUND_HALF_UP
from .core import TPE,ROOT
from .reviewed_history import read_snapshot

VERSION='paper-costs-per-contract-v2'
SNAPSHOT='tw-tax-guidance-observed-20261212'
OBSERVED_DATE='2026-12-12'
SOURCE_IDS=['tax_ntbt_20261212','tax_mof_871953260','tax_taifex_products_20261212','tax_taifex_fees_20261212']


def tax_evidence_verified():
    try:
        specs={s['id']:s for s in json.loads((ROOT/'config/reviewed-history.json').read_text('utf8'))['sources']}
        for key in SOURCE_IDS:
            s=specs[key]
            if s.get('observed_scope_date')!=OBSERVED_DATE or s.get('historical_application_certified') is not False:return False
            read_snapshot(ROOT,s)
        return True
    except (OSError,ValueError,KeyError,TypeError,EOFError):return False


def number(value):
    if value is None or isinstance(value,bool):raise ValueError('missing/invalid explicit cost input')
    try:v=Decimal(str(value))
    except (InvalidOperation,TypeError,ValueError):raise ValueError('invalid decimal cost input')
    if not v.is_finite() or v<0:raise ValueError('finite nonnegative cost input required')
    return v


def per_contract_tax(amount,rate,contracts):
    """Round one contract before quantity; do not decide low-amount ordering."""
    amount,rate=number(amount),number(rate);q=number(contracts)
    if q!=q.to_integral_value() or q<1:raise ValueError('positive integral contract quantity required')
    raw=amount*rate
    if 0<raw<=1:return {'status':'low_amount_order_unverified','total':None,'unrounded_per_contract':str(raw)}
    rounded=raw.quantize(Decimal('1'),rounding=ROUND_HALF_UP)
    return {'status':'calculated','amount_per_contract':str(amount),'rate':str(rate),'contracts':int(q),
        'unrounded_per_contract':str(raw),'rounded_per_contract':str(rounded),'total':str(rounded*q),'rounding':'per_contract_TWD_half_up'}


def position_costs(position,*,exit_prices=None,settlement_index=None,exit_at=None):
    """TXO C/P research only; no inferred tariffs, historical rates or fills."""
    meta={'cost_model_version':VERSION,'tax_rule_snapshot':SNAPSHOT,'rules_observed_date':OBSERVED_DATE,
        'actual_tax_paid_known':False,'actual_fees_paid_known':False,'historical_tax_applicability_certified':False,
        'cost_label':'explicit hypothetical fees/slippage; source-scoped tax arithmetic, not actual charged costs'}
    def unknown(reason):return dict(meta,status=reason,net_pnl=None,net_pnl_decimal=None)
    try:
        if position.get('product','TXO')!='TXO':return unknown('cost_product_unverified')
        multiplier=number(position.get('multiplier'))
        if multiplier!=50:return unknown('cost_multiplier_unverified')
        fee=number(position.get('fee_per_contract'));slip=number(position.get('slippage_points'));rate=number(position.get('tax_rate'))
        cash=settlement_index is not None
        settle_fee=number(position.get('settlement_fee_per_contract')) if cash else Decimal(0)
        settle_rate=number(position.get('settlement_tax_rate')) if cash else Decimal(0)
        if rate not in [Decimal(0),Decimal('.001')] or (cash and settle_rate not in [Decimal(0),Decimal('.00002')]):return unknown('tax_rate_unverified')
        if rate or settle_rate:
            if not tax_evidence_verified():return unknown('tax_sources_unverified')
            if position.get('cost_rule_snapshot')!=SNAPSHOT:return unknown('tax_rule_snapshot_unverified')
            stamp=position.get('opened_at') or position.get('issued_at')
            if not stamp:return unknown('tax_event_date_unverified')
            opened=datetime.fromisoformat(stamp)
            if opened.tzinfo is None or str(opened.astimezone(TPE).date())<OBSERVED_DATE:return unknown('historical_tax_date_unverified')
            if exit_at:
                exited=datetime.fromisoformat(exit_at)
                if exited.tzinfo is None or str(exited.astimezone(TPE).date())<OBSERVED_DATE:return unknown('historical_tax_date_unverified')
        legs=position.get('legs',[])
        if not legs:return unknown('cost_legs_missing')
        if not cash and (exit_prices is None or len(exit_prices)!=len(legs)):return unknown('exit_cost_prices_missing')
        index=number(settlement_index) if cash else None;gross=Decimal(0);fees=Decimal(0);slippage=Decimal(0);taxes=Decimal(0);events=[]
        for i,leg in enumerate(legs):
            qty=Decimal(str(leg['quantity']));count=abs(qty)
            if not qty.is_finite() or count<1 or qty!=qty.to_integral_value() or leg['kind'] not in ['C','P']:return unknown('cost_leg_unverified')
            strike=number(leg['strike']);premium=number(leg['premium'])
            if strike<=0:return unknown('cost_leg_unverified')
            intrinsic=max(index-strike if leg['kind']=='C' else strike-index,Decimal(0)) if cash else None
            terminal=intrinsic if cash else number(exit_prices[i])
            gross+=qty*(terminal-premium)*multiplier
            fees+=count*(fee+settle_fee if cash else 2*fee)
            slippage+=count*slip*multiplier*(1 if cash else 2)
            entry=per_contract_tax(premium*multiplier,rate,count)
            if entry['total'] is None:return unknown(entry['status'])
            events.append(dict(entry,leg=i,side='buy' if qty>0 else 'sell',event='entry_premium'));taxes+=Decimal(entry['total'])
            if cash and intrinsic==0:
                last={'status':'not_exercised_nonpositive_intrinsic','total':'0','amount_per_contract':'0','contracts':int(count)}
            else:last=per_contract_tax(index*multiplier if cash else terminal*multiplier,settle_rate if cash else rate,count)
            if last['total'] is None:return unknown(last['status'])
            events.append(dict(last,leg=i,side=('long' if qty>0 else 'short') if cash else ('sell' if qty>0 else 'buy'),event='cash_settlement_contract_amount' if cash else 'exit_premium'))
            taxes+=Decimal(last['total'])
        net=gross-fees-slippage-taxes
        return dict(meta,status='calculated',net_pnl=float(net),net_pnl_decimal=str(net),gross_pnl_decimal=str(gross),
            tax_total=str(taxes),tax_events=events,explicit_fee_total=str(fees),slippage_assumption_total=str(slippage),
            zero_rate_synthetic_assumption=bool(rate==0 or (cash and settle_rate==0)),
            exchange_and_broker_fees_separately_verified=False,exercise_assumption='automatic ITM cash settlement; exceptions unverified' if cash else None)
    except (ValueError,InvalidOperation,TypeError,KeyError,ArithmeticError):return unknown('invalid_cost_inputs')


def validation_report():
    """Synthetic evidence only; no position, forecast, training or ledger writes."""
    examples=[]
    for qty in [3,-3]:
        p={'product':'TXO','legs':[{'kind':'C','strike':8650,'premium':175,'quantity':qty}],
            'multiplier':50,'fee_per_contract':0,'slippage_points':0,'tax_rate':'.001','settlement_fee_per_contract':0,
            'settlement_tax_rate':'.00002','cost_rule_snapshot':SNAPSHOT,'opened_at':OBSERVED_DATE+'T10:00:00+08:00'}
        for event,kwargs in [('premium_exit',{'exit_prices':[215],'exit_at':OBSERVED_DATE+'T10:01:00+08:00'}),('cash_settlement',{'settlement_index':8750})]:
            costs=position_costs(p,**kwargs);examples.append({'event':event,'side':'long' if qty>0 else 'short','quantity':qty,
                'synthetic_only':True,'status':costs['status'],'tax_total':costs.get('tax_total'),'net_pnl_decimal':costs['net_pnl_decimal']})
    return {'version':VERSION,'snapshot':SNAPSHOT,'observed_date':OBSERVED_DATE,'source_ids':SOURCE_IDS,'source_artifacts_verified':tax_evidence_verified(),'synthetic_only':True,
        'single_side_three_contracts':per_contract_tax('437500','.00002',3),
        'entry_three_contracts':per_contract_tax('8750','.001',3),'exit_three_contracts':per_contract_tax('10750','.001',3),
        'cash_settlement_three_contracts':per_contract_tax('437500','.00002',3),
        'scenario_checks':examples,
        'tax_basis':'TXO entry/exit premium amount; ITM cash settlement official final index times contract multiplier',
        'rounding':'each contract and each event/side separately; then sum legs, never net quantities',
        'unknown_low_amount':'0 < unrounded tax per contract <= 1 TWD: unresolved exemption/rounding order; net PnL unavailable',
        'actual_tax_paid_known':False,'actual_fee_tariff_known':False,'historical_applicability_certified':False,
        'historical_2008_2013_originals_obtained':False,'full_cost_acceptance':False}
