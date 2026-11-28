"""Turn paired case results into a recommendation for "When limits are reached".

The question an owner has is not "is the fallback worse on average" but "how often does the
fallback break a case my agent handles today". So the core number is the regression rate:
cases that pass on the agent's model and fail on the fallback, divided by all graded cases.
A fallback win on another case does not cancel a break, because the user who gets the
broken answer is not the user who got the better one.

Rules (tolerance t, default 10 percentage points, set by the owner):
- Block usage: a case marked critical regresses, or even the optimistic bound of the
  regression rate is above t.
- Switch model: no critical regression and the pessimistic (upper) bound is at most t.
- Not enough evidence: everything in between. The report says how many more cases with no
  new breaks would settle it, because 12 clean cases cannot prove a 10-point tolerance.
Bounds are 90% Wilson score intervals, which stay sensible at 0 of n.
"""
import math

Z90 = 1.6448536269514722
SWITCH, BLOCK, UNCLEAR = "switch", "block", "unclear"


def wilson(k, n, z=Z90):
    if n == 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def mcnemar_exact(b, c):
    """Two-sided exact McNemar p-value for b regressions and c improvements."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def cases_needed(k, n, tolerance, z=Z90, limit=50):
    """Smallest total n' >= n so that k regressions in n' cases give an upper bound <= tolerance.

    Assumes the extra cases add no new regressions. Returns None if even `limit` cases
    (Langdock's maximum per test set) would not be enough.
    """
    for m in range(max(n, 1), limit + 1):
        if wilson(k, m, z)[1] <= tolerance:
            return m
    return None


def decide(pairs, tolerance=0.10, min_primary_pass=0.7):
    """pairs: list of dicts with primary, fallback ('pass'|'fail'|'unsure') and critical (bool)."""
    graded = [p for p in pairs if p["primary"] != "unsure" and p["fallback"] != "unsure"]
    n = len(graded)
    regress = [p for p in graded if p["primary"] == "pass" and p["fallback"] == "fail"]
    improve = [p for p in graded if p["primary"] == "fail" and p["fallback"] == "pass"]
    both_fail = [p for p in graded if p["primary"] == "fail" and p["fallback"] == "fail"]
    b, c = len(regress), len(improve)
    low, high = wilson(b, n)
    primary_pass = sum(p["primary"] == "pass" for p in graded) / n if n else 0.0
    fallback_pass = sum(p["fallback"] == "pass" for p in graded) / n if n else 0.0
    critical = [p for p in regress if p.get("critical")]

    reasons = []
    if critical:
        verdict = BLOCK
        reasons.append(f"{len(critical)} critical case(s) break on the fallback: "
                       + ", ".join(p["id"] for p in critical))
    elif n and low > tolerance:
        verdict = BLOCK
        reasons.append(f"the fallback breaks at least {low:.0%} of cases (90% bound), above the {tolerance:.0%} tolerance")
    elif n and high <= tolerance:
        verdict = SWITCH
        reasons.append(f"at most {high:.0%} of cases break on the fallback (90% bound), within the {tolerance:.0%} tolerance")
    else:
        verdict = UNCLEAR
        reasons.append(f"{b} of {n} cases break; the 90% range {low:.0%} to {high:.0%} straddles the {tolerance:.0%} tolerance")

    need = cases_needed(b, n, tolerance) if verdict == UNCLEAR and not critical else None
    if verdict == UNCLEAR and need is None:
        # No test set Langdock allows (50 cases) could clear the fallback, so waiting for
        # more evidence would only delay the same answer.
        verdict = BLOCK
        reasons[:] = [f"{b} of {n} cases break on the fallback (90% range {low:.0%} to {high:.0%})",
                      f"even with 50 cases, {b} breaks could not show the fallback stays within {tolerance:.0%}, "
                      "so more cases would not change the answer unless you accept a higher tolerance"]
    notes = []
    if n and primary_pass < min_primary_pass:
        notes.append(f"the agent passes only {primary_pass:.0%} of its own cases on its own model; fix the agent or the cases first")
    skipped = len(pairs) - n
    if skipped:
        notes.append(f"{skipped} case(s) stayed unsure after re-runs and are left out")

    return {
        "verdict": verdict,
        "reasons": reasons,
        "notes": notes,
        "n_graded": n,
        "regressions": [p["id"] for p in regress],
        "improvements": [p["id"] for p in improve],
        "both_fail": [p["id"] for p in both_fail],
        "regression_rate": b / n if n else None,
        "regression_bounds": [low, high],
        "primary_pass_rate": primary_pass,
        "fallback_pass_rate": fallback_pass,
        "mcnemar_p": mcnemar_exact(b, c),
        "cases_needed": need,
        "tolerance": tolerance,
    }
