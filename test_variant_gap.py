import importlib.util
from pathlib import Path
HERE=Path(__file__).resolve().parent
s=importlib.util.spec_from_file_location("vg",HERE/"variant_gap.py"); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
def test_no_gap_recycles():
    r=m.classify(["leak-a"],["leak-a"]); assert r["gap"]==0.0 and r["disposition"]=="recycle"
def test_full_gap_priority():
    r=m.classify(["leak-a"],[]); assert r["gap"]==1.0 and r["disposition"]=="priority"
def test_empty_both_zero():
    assert m.score_variant([],[])==0.0
def test_batch_counts():
    b=m.classify_batch([{"id":"v1","expected":["a"],"actual":["a"]},{"id":"v2","expected":["a"],"actual":[]}])
    assert b["total"]==2 and b["priority"]==1 and b["recycle"]==1
