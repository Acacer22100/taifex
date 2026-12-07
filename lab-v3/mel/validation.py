from __future__ import annotations
import json
from pathlib import Path
from .core import ROOT,digest

def policy():return json.loads((ROOT/'config/policy.json').read_text('utf8'))

def promotion(evidence,p=None):
    p=p or policy();rules=p['promotion'];reasons=[]
    for key in ['point_in_time_audit','shadow_forward','cost_and_regime_review','calibration_passed','stable_folds','independent_review']:
        if evidence.get(key) is not True:reasons.append(key)
    if evidence.get('effective_forward_n',0)<rules['min_nonoverlapping_forward_n']:reasons.append('forward_sample_size')
    if evidence.get('relative_improvement',-1)<rules['min_relative_improvement']:reasons.append('improvement')
    if evidence.get('adjusted_pvalue',1)>rules['familywise_alpha']:reasons.append('multiple_testing')
    return {'decision':'promote' if not reasons else 'reject','reasons':reasons,'policy_version':p['version']}

def champion_action(current,previous,evidence,degraded=False):
    if degraded:return {'decision':'rollback','champion':previous or 'empirical-horizon-v1','reason':'degradation'}
    review=promotion(evidence)
    return dict(review,champion=evidence.get('candidate') if review['decision']=='promote' else current)

def risk_gate(state,p=None):
    p=p or policy();lim=p['simulation_limits'];reasons=[]
    required=['data_fresh','valid_bid_ask','liquid','distribution_validated','edge_after_costs_positive','model_in_domain']
    for key in required:
        if state.get(key) is not True:reasons.append(key)
    checks={'trade_risk':'single_trade_risk_fraction','daily_loss':'daily_loss_fraction','drawdown':'max_drawdown_fraction',
      'margin_fraction':'max_margin_fraction','leverage':'max_gross_leverage','concentration':'max_concentration_fraction',
      'delta_fraction':'max_abs_delta_notional_fraction','gamma_loss_fraction':'max_gamma_scenario_loss_fraction',
      'vega_loss_fraction':'max_vega_10pt_loss_fraction','theta_loss_fraction':'max_theta_day_loss_fraction',
      'tail_loss_fraction':'max_tail_loss_fraction','consecutive_losses':'max_consecutive_losses'}
    for field,key in checks.items():
        value=state.get(field)
        if value is None or abs(value)>lim[key]:reasons.append(field)
    if state.get('naked_short',False):reasons.append('naked_short_isolated_only')
    return {'action':'NO_TRADE' if reasons else 'PAPER_CANDIDATE','reasons':reasons,'live_trading':False}

def check_guards(ledger):
    # Researchers can only choose enumerated models, not mutate policy or execute generated code.
    paths=['config/policy.json','config/products.json','docs/CONSTITUTION.md']
    hashes={p:digest((ROOT/p).read_text('utf8')) for p in paths}
    old=ledger.records('guard_anchor')
    if old and old[0]['hashes']!=hashes:raise RuntimeError('governing configuration changed; human review required')
    if not old:ledger.append('guard_anchor','initial',{'hashes':hashes})
    return hashes
