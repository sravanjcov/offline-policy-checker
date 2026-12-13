"""Behavioral regressions for the public API, source tracing, and CLI contract."""

import json
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from grounded import analyze, check
from grounded.checker import MAX_INPUT_CHARS
from grounded.__main__ import main
from grounded.presentation import render


ROOT = Path(__file__).resolve().parent.parent
POLICY = (ROOT / "policy.txt").read_text(encoding="utf-8")


class VerificationRegressions(unittest.TestCase):
    def test_exclusivity_cannot_be_added(self):
        policy = "Refunds are available within 30 days of delivery for unopened items."
        answer = "Refunds are available within 30 days of delivery only for unopened items."
        record = check(policy, answer)[0]
        self.assertEqual(record["verdict"], "not_supported")
        self.assertEqual(record["reason_code"], "exclusivity_unverified")
        self.assertEqual(record["evidence"], {"text": policy, "line": 1, "role": "context"})

    def test_explicit_exclusivity_can_be_repeated(self):
        sentence = POLICY.splitlines()[0]
        self.assertEqual(check(POLICY, sentence)[0]["verdict"], "supported")

    def test_evidence_must_establish_claimed_exclusivity(self):
        exclusive = POLICY.splitlines()[0]
        policy = exclusive.replace("only for", "for") + "\n" + exclusive
        record = check(policy, exclusive)[0]
        self.assertEqual(record["verdict"], "supported")
        self.assertEqual(record["evidence"], {"text": exclusive, "line": 2, "role": "supporting"})

    def test_conditions_and_values_matrix(self):
        # The same safety property must hold across subjects and variable values.
        for benefit in ("refund", "exchange", "replacement"):
            for condition in ("unopened", "unused", "damaged"):
                for number in (7, 45):
                    for anchor in ("purchase", "receipt"):
                        with self.subTest(benefit=benefit, condition=condition, number=number, anchor=anchor):
                            policy = (f"{benefit.title()}s are available within {number} days of {anchor} "
                                      f"only for {condition} items.")
                            answer = (f"{condition.title()} items are eligible for a {benefit} "
                                      f"within {number} days of {anchor}.")
                            result = check(policy, answer)
                            self.assertEqual(len(result), 1)
                            self.assertEqual(result[0]["verdict"], "supported")
                            self.assertEqual(result[0]["evidence"]["text"], policy)
                            dropped = answer.replace(condition.title() + " items", "Items")
                            changed = answer.replace(f"{number} days", f"{number + 1} days")
                            extra = answer[:-1] + " without a receipt."
                            for near_match in (dropped, changed, extra):
                                self.assertEqual(check(policy, near_match)[0]["verdict"], "not_supported")

    def test_wrapped_policy_retains_restriction_and_exact_evidence(self):
        policy = "\nRefunds are available within 30 days of delivery\nonly for unopened items.\n"
        answer = "Unopened items are eligible for a refund within 30 days of delivery."
        record = check(policy, answer)[0]
        self.assertEqual(record["verdict"], "supported")
        self.assertEqual(record["evidence"], {
            "text": "Refunds are available within 30 days of delivery\nonly for unopened items.",
            "line": 2, "role": "supporting"})
        dropped = answer.replace("Unopened items", "Items")
        self.assertEqual(check(policy, dropped)[0]["verdict"], "not_supported")

    def test_wrapped_unknown_qualifier_blocks_support(self):
        for qualifier in ("only if a receipt is provided", "unless the item was on sale", "except international orders"):
            policy = "We reimburse return shipping\n" + qualifier + "."
            with self.subTest(qualifier=qualifier):
                report = analyze(policy, "We reimburse return shipping.")
                self.assertEqual(report["claims"][0]["verdict"], "not_supported")
                self.assertFalse(report["policy"]["fully_recognized"])
                self.assertIn(qualifier, report["diagnostics"][0]["text"])

    def test_qualifier_before_wrapped_independent_clause_stays_attached(self):
        for answer in ("Unless\nwe reimburse return shipping.",
                       "We reimburse return shipping only if\nwe approve the return.",
                       "Only if the item is defective\nwe reimburse return shipping."):
            with self.subTest(answer=answer):
                result = check("We reimburse return shipping.", answer)
                self.assertEqual(len(result), 1)
                self.assertEqual(result[0]["claim"], answer)
                self.assertEqual(result[0]["verdict"], "not_supported")

    def test_headings_are_not_silently_discarded(self):
        for heading in ("# International orders", "International orders:"):
            with self.subTest(heading=heading):
                report = analyze(heading + "\nWe reimburse return shipping.", "We reimburse return shipping.")
                self.assertEqual(report["claims"][0]["verdict"], "not_supported")
                self.assertEqual(report["diagnostics"][0]["text"], heading)

    def test_list_markers_do_not_change_policy_meaning(self):
        policy = "- We do not reimburse return shipping.\n- We reimburse postage."
        result = check(policy, "We reimburse return shipping, but we reimburse postage.")
        self.assertEqual([r["verdict"] for r in result], ["contradicted", "supported"])
        self.assertEqual(result[1]["evidence"], {
            "text": "We reimburse postage.", "line": 2, "role": "supporting"})

    def test_plural_passive_reimbursement(self):
        record = check("Delivery fees are not reimbursed.", "We reimburse delivery fees.")[0]
        self.assertEqual(record["verdict"], "contradicted")

    def test_long_deadline_does_not_crash_or_verify(self):
        claim = "Unopened items are eligible for a refund within " + "9" * 5000 + " days of delivery."
        self.assertEqual(check(POLICY, claim)[0]["verdict"], "not_supported")


class ReportContractTests(unittest.TestCase):
    def test_compact_api_and_report_use_identical_results(self):
        answer = (ROOT / "answer.txt").read_text(encoding="utf-8")
        report = analyze(POLICY, answer)
        self.assertEqual(report["schema_version"], "1.0")
        self.assertEqual(report["claims"], check(POLICY, answer))
        self.assertEqual(report["summary"], {
            "claims": 2, "supported": 1, "contradicted": 1, "not_supported": 0})
        self.assertEqual(report["policy"], {"passages": 2, "recognized": 2, "fully_recognized": True})
        self.assertEqual(report["diagnostics"], [])
        self.assertEqual(report, analyze(POLICY, answer))
        self.assertEqual(json.loads(json.dumps(report)), report)

    def test_claim_offsets_select_original_text(self):
        answer = "\n  Unopened items are eligible for a refund\nwithin 30 days of delivery, and we reimburse return shipping.\n"
        report = analyze(POLICY, answer)
        self.assertEqual(len(report["claims"]), 2)
        for record in report["claims"]:
            start, end = record["source"]["start"], record["source"]["end"]
            self.assertEqual(answer[start:end], record["claim"])
        self.assertEqual(report["claims"][0]["source"]["line"], 2)
        self.assertEqual(report["claims"][0]["source"]["end_line"], 3)

    def test_line_endings_preserve_exact_locations(self):
        for ending in ("\n", "\r\n", "\r"):
            with self.subTest(ending=repr(ending)):
                policy = ending + "We reimburse postage." + ending + "We do not reimburse return shipping."
                record = check(policy, "We reimburse return shipping.")[0]
                self.assertEqual(record["verdict"], "contradicted")
                self.assertEqual(record["evidence"]["line"], 3)

    def test_context_and_policy_diagnostics_cannot_look_like_support(self):
        answer = "Items are eligible for a refund within 30 days of delivery."
        text = render(analyze(POLICY, answer))
        self.assertIn("[NOT SUPPORTED]", text)
        self.assertIn("Context only - NOT supporting evidence", text)
        self.assertNotIn("Supporting policy:", text)
        text = render(analyze(POLICY + "\nExcept clearance items.", answer))
        self.assertIn("ATTENTION", text)
        self.assertIn("Except clearance items.", text)

    def test_diagnostic_identifies_unparsed_policy_excerpt(self):
        policy = POLICY + "\nExcept for clearance items."
        report = analyze(policy, "We reimburse return shipping.")
        diagnostic = report["diagnostics"][0]
        self.assertEqual(diagnostic["code"], "unrecognized_policy")
        self.assertEqual(diagnostic["source"]["line"], 4)
        start, end = diagnostic["source"]["start"], diagnostic["source"]["end"]
        self.assertEqual(policy[start:end], diagnostic["text"])
        self.assertEqual(report["claims"][0]["reason_code"], "incomplete_reference")

    def test_empty_inputs_are_explicit(self):
        report = analyze("", "")
        self.assertEqual(report["summary"]["claims"], 0)
        self.assertEqual([d["code"] for d in report["diagnostics"]], ["empty_reference", "empty_answer"])

    def test_wrong_types_are_rejected(self):
        for reference, answer in ((None, ""), ("", b"answer"), ([], "")):
            with self.subTest(reference=reference, answer=answer):
                with self.assertRaises(TypeError):
                    check(reference, answer)

    def test_input_limits_and_control_characters(self):
        for reference, answer in (("x" * (MAX_INPUT_CHARS + 1), ""),
                                  ("", "x" * (MAX_INPUT_CHARS + 1)),
                                  ("\x1b[31mWe reimburse postage.", ""), ("", "bad\x00text")):
            with self.subTest(lengths=(len(reference), len(answer))):
                with self.assertRaises(ValueError):
                    analyze(reference, answer)


class ProductCliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-m", "grounded", *args], cwd=ROOT,
                              capture_output=True, text=True)

    def test_default_demo_is_readable_without_color(self):
        result = self.run_cli("demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        for label in ("Demo / Supported", "Demo / Unsupported", "Demo / Mixed",
                      "[SUPPORTED]", "[NOT SUPPORTED]", "[CONTRADICTED]",
                      "L1: Refunds are available", "L2: We do not reimburse", "Reason:"):
            self.assertIn(label, result.stdout)
        self.assertNotIn("\x1b", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_default_file_check_is_readable(self):
        result = self.run_cli("check", "--reference", "policy.txt", "--answer", "answer.txt")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("01  [SUPPORTED]", result.stdout)
        self.assertIn("02  [CONTRADICTED]", result.stdout)

    def test_json_full_report(self):
        result = self.run_cli("check", "--reference", "policy.txt", "--answer", "answer.txt", "--json", "--report")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["schema_version"], "1.0")
        self.assertEqual(json.loads(result.stdout)["summary"]["claims"], 2)

    def test_strict_success_and_failure(self):
        for filename, expected in (("examples/supported.txt", 0), ("examples/unsupported.txt", 1),
                                   ("examples/mixed.txt", 1)):
            with self.subTest(filename=filename):
                result = self.run_cli("check", "--reference", "policy.txt", "--answer", filename,
                                      "--strict", "--json")
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertIsInstance(json.loads(result.stdout), list)

    def test_report_requires_json(self):
        result = self.run_cli("demo", "--report")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--report requires --json", result.stderr)

    def test_version_and_help(self):
        version = self.run_cli("--version")
        self.assertEqual(version.returncode, 0)
        self.assertIn("Offline Policy Checker", version.stdout)
        help_result = self.run_cli("check", "--help")
        self.assertEqual(help_result.returncode, 0)
        self.assertIn("--strict", help_result.stdout)

    def test_file_encoding_empty_and_limit_errors(self):
        # Mock the file boundary, exercising real UTF-8 decoding and CLI handling.
        # This keeps error tests portable to restricted Windows environments.
        cases = [
            (b"", 1, "--strict"),
            (b"\xff\xfe", 2, "--json"),
            (b"x" * (MAX_INPUT_CHARS + 1), 2, "--json"),
            (b"x" * (MAX_INPUT_CHARS * 4 + 4), 2, "--json"),
            (b"\xef\xbb\xbfWe do not reimburse return shipping.", 0, "--strict"),
        ]
        for content, status, flag in cases:
            with self.subTest(size=len(content), status=status):
                def open_fixture(path, *args, **kwargs):
                    return BytesIO(POLICY.encode("utf-8") if path.name == "reference.txt" else content)

                stdout, stderr = StringIO(), StringIO()
                with patch.object(Path, "open", autospec=True, side_effect=open_fixture):
                    with redirect_stdout(stdout), redirect_stderr(stderr):
                        result = main(["check", "--reference", "reference.txt", "--answer", "answer.txt", flag])
                self.assertEqual(result, status, stderr.getvalue())
                self.assertNotIn("Traceback", stderr.getvalue())
                if status == 2:
                    self.assertEqual(stdout.getvalue(), "")
                    self.assertIn("grounded:", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
