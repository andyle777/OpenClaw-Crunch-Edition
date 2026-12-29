"""STAGED SOLO (Samus's side only; nothing sent to Aether).
CodecLM ADAPT: score each synthetic Flash-leak variant by the gap
between expected (reference) and actual strip behaviour.
Large gap -> priority test case (strip handles it badly).
No gap -> recycle for further complication instead of padding.
Source: GOOGLE-CODECLM-SYNTHETIC-DATA-2026.md (Contrastive Filtering).
"""
PRIORITY="priority"; RECYCLE="recycle"
def score_variant(expected, actual):
    """expected/actual: iterables of strip-behaviour tokens for one
    variant (e.g. leak-family outcomes). Gap = symmetric-difference
    size normalised by the larger side; 0.0 when both empty."""
    e,a=set(expected),set(actual)
    if not e and not a: return 0.0
    return len(e ^ a)/max(len(e),len(a))
def classify(expected, actual, threshold=0.5):
    gap=score_variant(expected,actual)
    return {"gap":gap,"disposition":PRIORITY if gap>=threshold else RECYCLE,
            "next_step":"keep as priority test case" if gap>=threshold
                        else "recycle for further complication (new encodings, nesting, format mixes)"}
def classify_batch(variants, threshold=0.5):
    out=[dict(variant=v["id"], **classify(v["expected"],v["actual"],threshold)) for v in variants]
    return {"total":len(out),
            "priority":sum(1 for r in out if r["disposition"]==PRIORITY),
            "recycle":sum(1 for r in out if r["disposition"]==RECYCLE),
            "results":out}
