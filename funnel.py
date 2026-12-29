"""STAGED SOLO (Samus's side only). Smart Paste ADAPT: report the
full funnel for Crunch's stripping/suggestion behaviour --
flagged -> shown -> accepted/applied -- never a single favourable
rate, and keep the strip precision-first.
Source: GOOGLE-SMART-PASTE-2026.md (production funnel reported whole).
"""
STAGES=("flagged","shown","accepted")
def funnel_report(events):
    """events: iterable of dicts with boolean flagged/shown/accepted.
    Every rate carries its denominator; a stage with denominator 0
    reports None, never a fabricated 0% or 100%."""
    ev=list(events); n=len(ev)
    counts={s:sum(1 for e in ev if e.get(s)) for s in STAGES}
    def rate(num,den): return (num/den) if den else None
    return {"total_events":n,"counts":counts,
            "shown_of_flagged":rate(counts["shown"],counts["flagged"]),
            "accepted_of_shown":rate(counts["accepted"],counts["shown"]),
            "applied_of_all_events":rate(counts["accepted"],n)}
def precision_first_note():
    return "precision over coverage: a wrong strip costs more than a missing one"
