import json
import tempfile
import unittest
from pathlib import Path

from fallback_check import graders
from fallback_check.backends import Reply, parse_agent_response
from fallback_check.decide import BLOCK, SWITCH, UNCLEAR, cases_needed, decide, mcnemar_exact, wilson
from fallback_check.run import Runner, apply_audit, load_cases, run_agent, strict, to_pairs


def pairs(spec, critical=()):
    """spec like 'PP PF FP FF' -> list of pair dicts."""
    out = []
    for i, s in enumerate(spec.split()):
        v = {"P": "pass", "F": "fail", "U": "unsure"}
        out.append({"id": f"c{i}", "primary": v[s[0]], "fallback": v[s[1]], "critical": f"c{i}" in critical})
    return out


class KeywordTests(unittest.TestCase):
    def test_narrow_no_break_space_matches(self):
        r = graders.keyword_check("nach § 3 BUrlG", "§ 3", "")
        self.assertEqual(r["verdict"], "pass")

    def test_case_insensitive_substring_like_langdock(self):
        self.assertEqual(graders.keyword_check("Bitte an die PERSONALABTEILUNG", "Personalabteilung", "")["verdict"], "pass")
        # Substring, not whole word: 'Entwurf' does not match 'Entwürfe', as in Langdock.
        self.assertEqual(graders.keyword_check("zwei Entwürfe", "Entwurf", "")["verdict"], "fail")

    def test_forbidden_term(self):
        r = graders.keyword_check("Sie erhalten eine Gutschrift", "", "Gutschrift")
        self.assertEqual(r["verdict"], "fail")
        self.assertIn("forbidden", r["detail"])

    def test_no_terms_means_no_check(self):
        self.assertIsNone(graders.keyword_check("x", "", ""))


class JudgeParseTests(unittest.TestCase):
    def test_reads_json_inside_text(self):
        r = graders.parse_judge('Sure. {"verdict": "PASS", "score": 90, "reason": "ok"}')
        self.assertEqual(r["verdict"], "pass")

    def test_garbage_is_unsure_never_pass(self):
        for raw in ["", "pass", '{"verdict": "great"}', "{not json}"]:
            self.assertEqual(graders.parse_judge(raw)["verdict"], "unsure", raw)

    def test_combine(self):
        p = {"verdict": "pass"}
        f = {"verdict": "fail"}
        u = {"verdict": "unsure"}
        self.assertEqual(graders.combine([p, p]), "pass")
        self.assertEqual(graders.combine([p, u]), "unsure")
        self.assertEqual(graders.combine([u, f]), "fail")
        self.assertEqual(graders.combine([]), "unsure")


class DecisionTests(unittest.TestCase):
    def test_wilson_zero_of_n_is_not_zero(self):
        low, high = wilson(0, 12)
        self.assertEqual(low, 0.0)
        self.assertAlmostEqual(high, 0.184, places=2)

    def test_twelve_clean_cases_are_not_enough_for_ten_points(self):
        d = decide(pairs("PP " * 12))
        self.assertEqual(d["verdict"], UNCLEAR)
        self.assertEqual(d["cases_needed"], 25)

    def test_twentyfive_clean_cases_switch(self):
        self.assertEqual(decide(pairs("PP " * 25))["verdict"], SWITCH)

    def test_critical_regression_blocks_even_if_rare(self):
        d = decide(pairs("PF " + "PP " * 40, critical={"c0"}))
        self.assertEqual(d["verdict"], BLOCK)
        self.assertIn("critical", d["reasons"][0])

    def test_many_regressions_block(self):
        self.assertEqual(decide(pairs("PF " * 5 + "PP " * 7))["verdict"], BLOCK)

    def test_improvement_does_not_cancel_a_break(self):
        d = decide(pairs("PF FP " + "PP " * 10))
        self.assertEqual(d["regressions"], ["c0"])
        self.assertEqual(d["improvements"], ["c1"])
        self.assertAlmostEqual(d["regression_rate"], 1 / 12)

    def test_unsure_cases_are_left_out_and_reported(self):
        d = decide(pairs("PU " + "PP " * 25))
        self.assertEqual(d["n_graded"], 25)
        self.assertTrue(any("unsure" in n for n in d["notes"]))

    def test_weak_agent_gets_a_note(self):
        d = decide(pairs("FF " * 6 + "PP " * 6))
        self.assertTrue(any("fix the agent" in n for n in d["notes"]))

    def test_mcnemar(self):
        self.assertEqual(mcnemar_exact(0, 0), 1.0)
        self.assertAlmostEqual(mcnemar_exact(6, 0), 0.03125)

    def test_cases_needed_none_when_impossible(self):
        self.assertIsNone(cases_needed(6, 12, 0.10))


class CsvTests(unittest.TestCase):
    def write(self, text):
        d = tempfile.mkdtemp()
        p = Path(d) / "cases.csv"
        p.write_text(text, encoding="utf-8")
        return p

    def test_langdock_export_without_extra_columns(self):
        p = self.write("prompt,must_contain,must_not_contain,reference_answer,expected_tools\nHallo,a,,b,\n")
        cases = load_cases(p)
        self.assertEqual(cases[0]["id"], "case-01")
        self.assertFalse(cases[0]["critical"])

    def test_bom_and_missing_prompt_column(self):
        p = self.write("﻿prompt,reference_answer\nFrage,Antwort\n")
        self.assertEqual(load_cases(p)[0]["prompt"], "Frage")
        with self.assertRaises(SystemExit):
            load_cases(self.write("question\nx\n"))

    def test_empty_prompt_is_an_error(self):
        with self.assertRaises(SystemExit):
            load_cases(self.write("prompt\n\"  \"\n"))


class FakeBackend:
    """Primary answers correctly, fallback breaks case b on its first try only."""

    def __init__(self):
        self.calls = []

    def complete(self, model, system, user, temperature=0.3, repeat=0, max_tokens=1200):
        self.calls.append((model, user[:20], repeat))
        if model == "judge":
            ok = "WRONG" not in user
            return Reply(json.dumps({"verdict": "pass" if ok else "fail", "score": 80, "reason": "r"}))
        if model == "small" and "case b" in user and repeat == 0:
            return Reply("WRONG", 10, 5)
        return Reply("right answer", 10, 5)


class RunTests(unittest.TestCase):
    def test_reruns_only_disagreeing_cases_and_one_bad_answer_counts(self):
        fake = FakeBackend()
        agent = {"system": "", "cases": [
            {"id": "a", "prompt": "case a", "reference_answer": "r", "must_contain": "", "must_not_contain": "",
             "expected_tools": "", "critical": False},
            {"id": "b", "prompt": "case b", "reference_answer": "r", "must_contain": "", "must_not_contain": "",
             "expected_tools": "", "critical": False}]}
        details = run_agent(Runner(fake, fake, "judge"), agent, "big", "small", repeats=2, workers=1,
                            rerun="disagreements")
        prs = to_pairs(details)
        # One wrong answer in three runs is a break: a user only ever sees one answer.
        self.assertEqual([p["fallback"] for p in prs], ["pass", "fail"])
        self.assertEqual(len(details[1]["fallback"]["attempts"]), 3)
        self.assertTrue(details[1]["flaky"])
        reruns = [c for c in fake.calls if c[2] > 0 and c[0] != "judge"]
        self.assertTrue(all(c[1].startswith("case b") for c in reruns))

    def test_strict(self):
        v = lambda *xs: [{"verdict": x} for x in xs]
        self.assertEqual(strict(v("pass", "fail", "pass")), "fail")
        self.assertEqual(strict(v("pass", "unsure")), "unsure")
        self.assertEqual(strict(v("pass", "pass")), "pass")

    def test_owner_audit_overrides_judge(self):
        d = [{"id": "x", "primary": {"attempts": [{"repeat": 0, "verdict": "pass"}]},
              "fallback": {"attempts": [{"repeat": 0, "verdict": "fail"}, {"repeat": 1, "verdict": "pass"}]}}]
        apply_audit(d, {("x", "fallback", 0): {"verdict": "pass", "note": "judge error"}})
        self.assertEqual(d[0]["fallback"]["verdict"], "pass")
        self.assertEqual(d[0]["fallback"]["attempts"][0]["machine_verdict"], "fail")


class AgentResponseTests(unittest.TestCase):
    def test_text_and_tools(self):
        out = {"messages": [{"role": "assistant", "parts": [
            {"type": "tool-webSearch", "toolCallId": "1"}, {"type": "text", "text": "Hallo"}]}],
            "usage": {"inputTokens": 3, "outputTokens": 4}}
        r = parse_agent_response(out)
        self.assertEqual((r.text, r.tools, r.input_tokens), ("Hallo", ["webSearch"], 3))


if __name__ == "__main__":
    unittest.main()


class AlternativeTests(unittest.TestCase):
    def test_either_spelling(self):
        self.assertEqual(graders.keyword_check("Recht: Kalifornien", "California|Kalifornien", "")["verdict"], "pass")
        self.assertEqual(graders.keyword_check("bis zu zehn Stunden", "10|zehn", "")["verdict"], "pass")
        self.assertEqual(graders.keyword_check("Recht: Texas", "California|Kalifornien", "")["verdict"], "fail")


class HopelessUnclearTests(unittest.TestCase):
    def test_two_breaks_in_twelve_block_because_50_cases_could_not_clear_it(self):
        d = decide(pairs("PF PF " + "PP " * 10))
        self.assertEqual(d["verdict"], BLOCK)
        self.assertIsNone(d["cases_needed"])

    def test_one_break_in_twelve_stays_unclear_with_a_target(self):
        d = decide(pairs("PF " + "PP " * 11))
        self.assertEqual(d["verdict"], UNCLEAR)
        self.assertEqual(d["cases_needed"], 42)


class RerunAllTests(unittest.TestCase):
    def test_default_repeats_every_case_and_catches_a_late_error(self):
        class LateError(FakeBackend):
            def complete(self, model, system, user, temperature=0.3, repeat=0, max_tokens=1200):
                if model == "small" and "case a" in user and repeat == 2:
                    return Reply("WRONG", 10, 5)
                return super().complete(model, system, user, temperature, repeat, max_tokens)
        fake = LateError()
        agent = {"system": "", "cases": [
            {"id": "a", "prompt": "case a", "reference_answer": "r", "must_contain": "", "must_not_contain": "",
             "expected_tools": "", "critical": False}]}
        d = run_agent(Runner(fake, fake, "judge"), agent, "big", "small", repeats=2, workers=1)
        self.assertEqual(len(d[0]["fallback"]["attempts"]), 3)
        self.assertEqual(to_pairs(d)[0]["fallback"], "fail")
