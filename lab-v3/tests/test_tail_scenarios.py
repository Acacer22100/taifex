import numpy as np
import pytest
from mel.tail_scenarios import complete_tails

def test_distinct_tail_completions_preserve_observed_calls_mass_and_forward():
    # Independent finite distribution: support 0,80,100,120,200; mean 108.
    support=np.array([0,80,100,120,200]);mass=np.array([.1,.2,.3,.2,.2]);forward=float(support@mass)
    strikes=np.array([70.,90.,110.,130.]);calls=np.maximum(support[None,:]-strikes[:,None],0)@mass*.98
    r=complete_tails(strikes,calls,forward,.98)
    assert r['status']=='hypothetical_scenarios_validated' and len(r['scenarios'])>=3
    second=[]
    for s in r['scenarios']:
        x=np.array(s['support']);p=np.array(s['probabilities'])
        assert p.sum()==pytest.approx(1) and x@p==pytest.approx(forward)
        assert np.maximum(x[None,:]-strikes[:,None],0)@p*.98==pytest.approx(calls)
        second.append(s['second_moment'])
    assert max(second)>min(second) and r['right_tail_second_moment_upper_bound'] is None

def test_infeasible_or_inconsistent_forward_is_rejected_without_normalization():
    for calls,f in [([40,50,10],100),([40,30,20],1)]:
        with pytest.raises(ValueError):complete_tails([80,100,120],calls,f)
