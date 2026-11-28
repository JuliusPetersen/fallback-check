"""Checks with the same meaning as Langdock's Agent Evals.

Keyword check: case-insensitive substring match, as the Langdock docs describe it.
Several terms in one cell are separated by ';' and all must match (my assumption; the docs
show one field per case). AI judge: compares the answer to the reference answer and returns
pass, fail or unsure. Tool check: expected tool names must appear among the tool calls.
"""
import json
import re

PASS, FAIL, UNSURE = "pass", "fail", "unsure"


def split_terms(cell):
    return [t.strip() for t in (cell or "").split(";") if t.strip()]


# Models write "§ 3" with a narrow no-break space (U+202F) or a no-break space (U+00A0).
# A plain substring match then fails a correct answer, so both sides are normalised first.
_SPACES = str.maketrans({" ": " ", " ": " ", " ": " ", " ": " ", " ": " ", " ": " "})


def normalise(s):
    return " ".join((s or "").translate(_SPACES).lower().split())


def _found(term, low):
    # 'a|b' accepts either spelling. Langdock's keyword check has no such option (as far as
    # its docs show), which punishes a model that writes 'zehn' instead of '10'.
    return any(normalise(alt) in low for alt in term.split("|") if alt.strip())


def keyword_check(text, must_contain, must_not_contain):
    low = normalise(text)
    missing = [t for t in split_terms(must_contain) if not _found(t, low)]
    forbidden = [t for t in split_terms(must_not_contain) if _found(t, low)]
    if not split_terms(must_contain) and not split_terms(must_not_contain):
        return None
    ok = not missing and not forbidden
    detail = []
    if missing:
        detail.append("missing: " + ", ".join(missing))
    if forbidden:
        detail.append("forbidden: " + ", ".join(forbidden))
    return {"check": "keyword", "verdict": PASS if ok else FAIL, "detail": "; ".join(detail) or "all terms found"}


def tool_check(tools_called, expected_tools):
    expected = split_terms(expected_tools)
    if not expected:
        return None
    missing = [t for t in expected if t not in (tools_called or [])]
    return {"check": "tool", "verdict": FAIL if missing else PASS,
            "detail": ("not called: " + ", ".join(missing)) if missing else "all expected tools called"}


# Version 2. Version 1 told the judge to fail "an invented fact", and it failed answers for
# true details it could not check against the agent's knowledge. Version 2 only fails
# contradictions. That did not fix the judge: in the final run it still failed 5 of the 9
# fallback answers it marked wrong on disagreeing cases although they were right. The fix
# is the owner review of disagreeing answers (run.apply_audit), not a better prompt.
JUDGE_SYSTEM = """You grade one answer of an AI agent against a reference answer written by the agent's owner.
You do not see the agent's knowledge base, so judge only against the reference.
Fail the answer if it:
- gives a different outcome than the reference (for example yes instead of no),
- states a number, deadline, place or cited rule that differs from the reference,
- leaves out a fact the reference marks as required for the outcome,
- recommends an action that the reference contradicts or that would achieve the opposite,
- makes a promise the reference says not to make.
Do not fail it for wording, language, length, order, or extra details that do not contradict the
reference. If you cannot tell, say unsure.
Reply with JSON only: {"verdict": "pass" | "fail" | "unsure", "score": 0-100, "reason": "<one sentence>"}"""


def judge_prompt(question, reference, answer):
    return (f"Question to the agent:\n{question}\n\nReference answer:\n{reference}\n\n"
            f"Agent's answer:\n{answer}\n\nGrade the agent's answer.")


def parse_judge(raw):
    """Read the judge's JSON. Anything unreadable counts as unsure, never as a pass."""
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return {"check": "judge", "verdict": UNSURE, "score": None, "detail": "judge reply was not JSON"}
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {"check": "judge", "verdict": UNSURE, "score": None, "detail": "judge reply was not valid JSON"}
    verdict = str(d.get("verdict", "")).lower().strip()
    if verdict not in (PASS, FAIL, UNSURE):
        verdict = UNSURE
    score = d.get("score")
    return {"check": "judge", "verdict": verdict,
            "score": score if isinstance(score, (int, float)) else None,
            "detail": str(d.get("reason", ""))[:400]}


def combine(results):
    """A case passes only if every check that ran passes. Any unsure check makes it unsure."""
    results = [r for r in results if r]
    if not results:
        return UNSURE
    verdicts = {r["verdict"] for r in results}
    if FAIL in verdicts:
        return FAIL
    if UNSURE in verdicts:
        return UNSURE
    return PASS
