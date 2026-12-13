"""OKF ingestion, context closure and declared trust/freshness behavior."""

from datetime import datetime, timezone
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from grounded.okf import describe_context, load_bundle, signals
from grounded.retrieval import EvidenceIndex


def dependencies_available():
    try:
        return importlib.util.find_spec("ruamel.yaml") and importlib.util.find_spec("markdown_it")
    except ModuleNotFoundError:
        return False


NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


class SignalTests(unittest.TestCase):
    def test_review_is_invalidated_by_content_update(self):
        metadata = {"generated": {"at": "2026-12-12"},
                    "verified": [{"by": "human:reviewer", "at": "2026-12-10"},
                                 {"by": "process:checker", "at": "2026-12-12"}]}
        self.assertEqual(signals(metadata, now=NOW)["trust_tier"], "machine-confirmed")
        metadata["verified"].append({"by": "human:reviewer", "at": "2026-12-12"})
        self.assertEqual(signals(metadata, now=NOW)["trust_tier"], "human-reviewed")

    def test_single_verifier_future_events_and_malformed_generation(self):
        metadata = {"verified": {"by": "human:reviewer", "at": "2026-12-12"}}
        self.assertEqual(signals(metadata, now=NOW)["trust_tier"], "human-reviewed")
        metadata["generated"] = {"at": "invalid"}
        self.assertEqual(signals(metadata, now=NOW)["trust_tier"], "unverified")
        self.assertEqual(signals({"verified": {"by": "human:reviewer", "at": "2030-01-01"}}, now=NOW)
                         ["trust_tier"], "unverified")

    def test_staleness_boundary_unknown_and_invalid_values(self):
        for value, expected in ((None, "unspecified"), ("", "unspecified"), ("tomorrow", "malformed"),
                                ("2026-12-13", "stale"), ("2026-12-14T00:00:00Z", "fresh"),
                                ("2026-12-14T00:00:00", "malformed")):
            with self.subTest(value=value):
                self.assertEqual(signals({"stale_after": value}, now=NOW)["freshness"], expected)
        self.assertEqual(signals({}, now=NOW)["attestation"], "not_performed")


@unittest.skipUnless(dependencies_available(), "install requirements-okf.txt for bundle ingestion tests")
class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "policies").mkdir()

    def write(self, path, text):
        target = self.root / path
        target.write_text(text, encoding="utf-8")

    def test_real_bundle_preserves_metadata_and_linked_exceptions(self):
        sample = Path(__file__).resolve().parent.parent / "knowledge" / "northstar"
        documents, diagnostics = load_bundle(sample)
        self.assertEqual(len(documents), 3)
        self.assertEqual(diagnostics, [])
        index = EvidenceIndex(self.root / "knowledge.sqlite")
        index.replace(tenant="northstar", collection="support", documents=documents)
        report = describe_context(index.search("unopened refund", tenant="northstar", collection="support", limit=1), now=NOW)
        self.assertEqual({d["id"] for d in report["documents"]}, {"policies/refunds", "policies/exceptions"})
        for document in report["documents"]:
            self.assertEqual(document["knowledge_signals"]["trust_tier"], "unverified")
            self.assertEqual(document["metadata"]["frontmatter"]["sources"][0]["id"], "returns-policy")
        self.assertEqual(report["verification"], "not_performed")
        self.assertIn("Refunds are available within 30 days", report["matches"][0]["text"])

    def test_yaml12_unknown_keys_reserved_and_nonconcept_files(self):
        self.write("policies/a.md", "---\ntype: Unknown Custom Type\nx-example: {switch: on, flag: true}\n---\n# Test\nBody.")
        self.write("index.md", "---\nokf_version: '0.3'\ntype: Never A Concept\n---\n# Contents")
        self.write("README.md", "# README")
        self.write("log.md", "# Changes")
        documents, diagnostics = load_bundle(self.root)
        self.assertEqual(len(documents), 1)
        extra = documents[0].metadata["frontmatter"]["x-example"]
        self.assertEqual(extra, {"switch": "on", "flag": True})
        self.assertEqual(diagnostics[0]["code"], "nonconcept_skipped")

    def test_root_relative_reference_links_and_external_traversal(self):
        self.write("policies/a.md", "---\ntype: Policy\n---\n# A\nSee [B](/policies/b.md#scope), [also][ref], and [outside](../../secret.md).\n\n[ref]: b.md\n")
        self.write("policies/b.md", "---\ntype: Policy\n---\n# B\nRule.")
        documents, _ = load_bundle(self.root)
        self.assertEqual(documents[0].related, ("policies/b",))

    def test_missing_required_exception_blocks_publication(self):
        self.write("policies/a.md", "---\ntype: Policy\nx-grounded-requires: [/policies/missing.md]\n---\n# Rule\nRefunds.")
        with self.assertRaisesRegex(ValueError, "required concept"):
            load_bundle(self.root)

    def test_broken_ordinary_links_are_reported(self):
        self.write("policies/a.md", "---\ntype: Policy\n---\n# Rule\nSee [unwritten](missing.md).")
        documents, diagnostics = load_bundle(self.root)
        self.assertEqual(len(documents), 1)
        self.assertEqual(diagnostics[0]["code"], "unresolved_concept_link")

    def test_duplicate_keys_and_unsafe_yaml_rejected(self):
        for metadata in ("type: Policy\ntype: Other", "type: !!python/object/apply:os.system ['echo bad']"):
            with self.subTest(metadata=metadata):
                self.write("policies/a.md", f"---\n{metadata}\n---\nBody.")
                with self.assertRaisesRegex(ValueError, "frontmatter"):
                    load_bundle(self.root)
