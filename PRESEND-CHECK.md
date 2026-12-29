# STAGED SOLO — pre-send checking pass (g-AMIE ADAPT), Samus's side only

Source: GOOGLE-GAMIE-PHYSICIAN-OVERSIGHT-2026.md — a separate checker
checks outputs before they leave; the accountable human reviews
asynchronously and artefact-based.

Adaptation (mechanism differs: content stripping / privacy checks,
not clinical guardrails; nothing here is sent to Aether):

1. Any Crunch material leaving Samus's side first passes a checker
   that is NOT the code that produced it (the B7-staged
   `strip_verify.py` is the existing instance of this shape).
2. The check result is an artefact (a file), reviewed by Andy
   asynchronously — no synchronous in-line approval is assumed.
3. Summarisation/reporting of a check is kept separate from the
   strip inference itself.

Status: PROPOSAL-grade document. The verifier code already exists
in the Google-150 B7 staged package; this pass adds only the
review-artefact discipline. No new row is invented for the
deliberate-break gate standard (limb (c) remains unmet).
