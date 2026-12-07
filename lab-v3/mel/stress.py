from .derivatives import option_price,payoff_summary

def stress_portfolio(spot,legs,multiplier,t,r,sigma,capital,margin=0,fee=0,slippage=0):
    if capital<=0:raise ValueError('positive scenario capital required')
    premium=sum(l['quantity']*l['premium']*multiplier for l in legs)
    scenarios=[]
    for move in [-.10,-.05,-.03,0,.03,.05,.10]:
        for volshock in [-.10,0,.20]:
            marks=sum(l['quantity']*option_price(spot*(1+move),l['strike'],t,r,max(.001,sigma+volshock),l['kind'])*multiplier for l in legs)
            costs=sum(abs(l['quantity'])*(fee+slippage*multiplier) for l in legs)
            pnl=marks-premium-costs
            scenarios.append({'spot_move':move,'iv_absolute_shock':volshock,'pnl':pnl,'loss_fraction':max(0,-pnl)/capital,'assumes_exit_available':True})
    compound=(1-.10)**3-1
    marks=sum(l['quantity']*option_price(spot*(1+compound),l['strike'],t,r,sigma+.3,l['kind'])*multiplier for l in legs)
    scenarios.extend([
      {'name':'three_consecutive_minus10pct','spot_move':compound,'pnl':marks-premium},
      {'name':'margin_doubled','margin_fraction':margin*2/capital},
      {'name':'spread_tripled','extra_cost':sum(abs(l['quantity'])*2*slippage*multiplier for l in legs)},
      {'name':'liquidity_disappears','exit_price':None,'action':'NO_TRADE','stop_fill_guaranteed':False},
      {'name':'overnight_gap_stop_missed','stop_fill_guaranteed':False,'action':'revalue_using_gap_scenarios'},
      {'name':'source_outage','action':'NO_TRADE'},
      {'name':'model_total_failure','action':'NO_TRADE'}])
    return {'classification':'theoretical stress scenarios, not observed P&L','scenarios':scenarios,'capital_assumption':capital,'actual_user_risk_tolerance':None}
