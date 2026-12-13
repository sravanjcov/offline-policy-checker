import json
from pathlib import Path
import subprocess
import sys
import unittest
import uuid

from grounded import check


ROOT = Path(__file__).resolve().parent.parent
POLICY = (ROOT / "policy.txt").read_text(encoding="utf-8")
REFUND = {"text": "Refunds are available within 30 days of delivery only for unopened items.",
          "line": 1, "role": "supporting"}
SHIPPING = {"text": "We do not reimburse return shipping.", "line": 2, "role": "contradicting"}


class CheckerTests(unittest.TestCase):
    def test_readable_examples_table(self):
        cases = [
            ("supported.txt", ["supported"],
             ["Unopened items are eligible for a refund within 30 days of delivery."], [REFUND]),
            ("unsupported.txt", ["not_supported"],
             ["Refunds are issued as store credit."], [None]),
            ("mixed.txt", ["supported", "contradicted"],
             ["Unopened items are eligible for a refund within 30 days of delivery", "we reimburse return shipping."],
             [REFUND, SHIPPING]),
        ]
        for filename, verdicts, claims, evidence in cases:
            with self.subTest(example=filename):
                result = check(POLICY, (ROOT / "examples" / filename).read_text(encoding="utf-8"))
                self.assertEqual(len(result), len(verdicts))
                self.assertEqual([r["verdict"] for r in result], verdicts)
                self.assertEqual([r["claim"] for r in result], claims)
                self.assertEqual([r["evidence"] for r in result], evidence)
                self.assertTrue(all(r["reason"] for r in result))
                json.dumps(result)

    def test_dropped_condition_regression(self):
        claim = "Items are eligible for a refund within 30 days of delivery."
        result = check(POLICY, claim)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["claim"], claim)
        self.assertEqual(result[0]["verdict"], "not_supported")
        self.assertEqual(result[0]["evidence"], {**REFUND, "role": "context"})

    def test_different_wording_values_and_passive_voice(self):
        policy = "Exchanges are available for unused items within 14 days of purchase.\nDelivery fee is reimbursed."
        answer = "Unused items are eligible for an exchange within 14 days of purchase; we do not reimburse delivery fee."
        result = check(policy, answer)
        self.assertEqual(len(result), 2)
        self.assertEqual([r["verdict"] for r in result], ["supported", "contradicted"])
        self.assertEqual(result[0]["evidence"], {
            "text": "Exchanges are available for unused items within 14 days of purchase.",
            "line": 1, "role": "supporting"})
        self.assertEqual(result[1]["evidence"], {
            "text": "Delivery fee is reimbursed.", "line": 2, "role": "contradicting"})

    def test_additional_values_are_parsed_as_data(self):
        policy = "Replacements are available within 48 hours of receipt only for damaged items."
        result = check(policy, "Damaged items are eligible for a replacement within 48 hours of receipt.")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["verdict"], "supported")
        self.assertEqual(result[0]["evidence"], {"text": policy, "line": 1, "role": "supporting"})

    def test_negation_plus_only_has_ambiguous_scope(self):
        policy = "Refunds are not available within 30 days of delivery only for unopened items."
        result = check(policy, "Unopened items are not eligible for a refund within 30 days of delivery.")
        self.assertEqual(result[0]["verdict"], "not_supported")

    def test_near_matches_do_not_get_support(self):
        for claim in [
            "Unopened items are eligible for a refund within 60 days of delivery.",
            "Opened items are eligible for a refund within 30 days of delivery.",
            "Unopened items are eligible for a refund within 30 days of purchase.",
            "Unopened items are eligible for a refund within 30 weeks of delivery.",
            "Unopened items are eligible for a refund within 30 days of delivery without a receipt.",
            "We may reimburse return shipping.",
            "We reimburse return shipping sometimes.",
            "We reimburse return shipping?",
        ]:
            with self.subTest(claim=claim):
                result = check(POLICY, claim)
                self.assertEqual(len(result), 1)
                self.assertEqual(result[0]["verdict"], "not_supported")

    def test_qualifiers_stay_attached(self):
        for qualifier in ["only if the box is sealed", "unless the box is opened", "except for sale items"]:
            claim = "We reimburse return shipping " + qualifier + ", and we reimburse postage."
            with self.subTest(qualifier=qualifier):
                result = check(POLICY, claim)
                self.assertEqual(len(result), 1)
                self.assertEqual(result[0]["claim"], claim)
                self.assertEqual(result[0]["verdict"], "not_supported")

    def test_reference_exception_blocks_apparent_support(self):
        result = check(POLICY + "\nExcept for clearance items.",
                       "Unopened items are eligible for a refund within 30 days of delivery.")
        self.assertEqual(result[0]["verdict"], "not_supported")
        self.assertEqual(result[0]["evidence"]["role"], "context")

    def test_conflicting_reference_abstains(self):
        result = check("We reimburse postage. We do not reimburse postage.", "We reimburse postage.")
        self.assertEqual(result[0]["verdict"], "not_supported")

    def test_interacting_scopes_abstain(self):
        policy = ("Refunds are available within 30 days of delivery.\n"
                  "Opened items are not eligible for a refund within 30 days of delivery.")
        result = check(policy, "Items are eligible for a refund within 30 days of delivery.")
        self.assertEqual(result[0]["verdict"], "not_supported")

    def test_negation_and_claim_order(self):
        result = check(POLICY, "We do not reimburse return shipping. We reimburse return shipping.")
        self.assertEqual(len(result), 2)
        self.assertEqual([r["verdict"] for r in result], ["supported", "contradicted"])
        self.assertEqual(result[0]["evidence"], {**SHIPPING, "role": "supporting"})

    def test_line_numbers_and_verbatim_excerpts(self):
        policy = "\n  We DO NOT reimburse return shipping.\n"
        result = check(policy, "Return shipping is not reimbursed.")
        self.assertEqual(result[0]["verdict"], "supported")
        self.assertEqual(result[0]["evidence"], {
            "text": "We DO NOT reimburse return shipping.", "line": 2, "role": "supporting"})
        self.assertIn(result[0]["evidence"]["text"], policy.splitlines()[1])

    def test_empty_inputs_and_unrecognized_text(self):
        self.assertEqual(check(POLICY, " \n"), [])
        self.assertEqual(check("", "We reimburse postage.")[0]["verdict"], "not_supported")
        self.assertEqual(check("Hello.", "Hello.")[0]["verdict"], "not_supported")

    def test_conjunction_inside_object_is_not_independent_claim(self):
        result = check(POLICY, "We reimburse shipping and postage.")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["verdict"], "not_supported")

    def test_known_false_negative(self):
        result = check(POLICY, "You can get a refund for an unopened item up to 30 days after delivery.")
        self.assertEqual(result[0]["verdict"], "not_supported")


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-m", "grounded", *args], cwd=ROOT,
                              capture_output=True, text=True)

    def test_demo(self):
        process = self.run_cli("demo", "--json")
        self.assertEqual(process.returncode, 0, process.stderr)
        data = json.loads(process.stdout)
        self.assertEqual([row["example"] for row in data], ["Supported", "Unsupported", "Mixed"])
        self.assertEqual([[r["verdict"] for r in row["claims"]] for row in data],
                         [["supported"], ["not_supported"], ["supported", "contradicted"]])

    def test_file_input(self):
        process = self.run_cli("check", "--reference", "policy.txt", "--answer", "answer.txt", "--json")
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(json.loads(process.stdout), check(POLICY, (ROOT / "answer.txt").read_text()))

    def test_missing_file_is_readable_error(self):
        missing = ROOT / ("missing-" + uuid.uuid4().hex + ".txt")
        process = self.run_cli("check", "--reference", str(missing), "--answer", "answer.txt")
        self.assertEqual(process.returncode, 2)
        self.assertIn("grounded:", process.stderr)
        self.assertNotIn("Traceback", process.stderr)


if __name__ == "__main__":
    unittest.main()
