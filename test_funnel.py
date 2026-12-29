import importlib.util
from pathlib import Path
HERE=Path(__file__).resolve().parent
s=importlib.util.spec_from_file_location("fn",HERE/"funnel.py"); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
EV=[{"flagged":True,"shown":True,"accepted":True},{"flagged":True,"shown":True,"accepted":False},
    {"flagged":True,"shown":False,"accepted":False},{"flagged":False,"shown":False,"accepted":False}]
def test_funnel_whole():
    r=m.funnel_report(EV); assert r["total_events"]==4 and r["counts"]=={"flagged":3,"shown":2,"accepted":1}
    assert r["shown_of_flagged"]==2/3 and r["accepted_of_shown"]==0.5 and r["applied_of_all_events"]==0.25
def test_empty_denominator_is_none():
    r=m.funnel_report([]); assert r["shown_of_flagged"] is None and r["applied_of_all_events"] is None
