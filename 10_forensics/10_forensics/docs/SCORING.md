# Scoring method

The score (0-100) measures how much supporting evidence was gathered. It is a hand-set rule
system, **not calibrated and not a probability**.

| Component | Max | Rule |
|---|---|---|
| detection_quality | 30 | 30 x best quality of a registered detection |
| registered_match | 25 | exactly one registered assignment |
| document_integrity | 10 | 10, or 5 if any directly observed difference |
| blockchain | 15 | 15 x share of records VERIFIED |
| distribution | 10 | distribution record consistent |
| completeness | 10 | 10 x share of checks performed |

Outcome, first rule that applies:
1. Integrity verification failed: invalid fingerprint authentication, a commitment MISMATCH,
   or (analysis aborted) the preserved evidence hash changed.
2. Inconclusive: fingerprint check not performed.
3. No matching fingerprint detected: no registered match.
4. Inconclusive: more than one assignment, quality below 0.60, or inconsistent distribution.
5. Confirmed: authenticated detection with quality >= 0.90, assignment record VERIFIED,
   distribution consistent.
6. Otherwise Probable.

Outcomes other than Confirmed and Probable cap the score at 30 and attribute no centre.
"Confirmed" confirms the fingerprint match only, never who leaked the paper. Other
commitments (paper, blueprint and so on) that are missing or unconfirmed lower the score
and are reported, but do not by themselves block "Confirmed".
