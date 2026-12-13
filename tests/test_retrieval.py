"""Evidence integrity, tenant scope, publication and real CLI regressions."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from grounded.retrieval import Document, EvidenceIndex


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "policies.sqlite"
        self.index = EvidenceIndex(self.path)
        self.policy = "# Returns\n\nRefunds are available within 30 days.\n\n## Exceptions\nClearance items are final sale."
        self.doc = Document("returns", "v1", "https://example.invalid/policies/returns", self.policy)
        self.index.replace(tenant="northstar", collection="support", documents=[self.doc])

    def search(self, query="refunds", **kwargs):
        return self.index.search(query, tenant="northstar", collection="support", **kwargs)

    def test_source_offsets_and_parent_keep_exception(self):
        report = self.search()
        self.assertEqual(report["status"], "retrieved")
        self.assertEqual(report["verification"], "not_performed")
        self.assertEqual(report["sufficiency"], "not_assessed")
        self.assertTrue(report["selected_documents_complete"])
        self.assertEqual(report["documents"][0]["text"], self.policy)
        self.assertIn("Clearance items", report["documents"][0]["text"])
        match = report["matches"][0]
        self.assertEqual(match["heading"], "Returns")
        location = match["location"]
        self.assertEqual(location["line"], 3)
        self.assertEqual(self.policy[location["start"]:location["end"]], match["text"])
        self.assertEqual(match["source"], self.doc.source)
        self.assertEqual(len(match["content_hash"]), 64)

    def test_heading_search_retains_hierarchy(self):
        match = self.search("exceptions")["matches"][0]
        self.assertEqual(match["heading"], "Returns / Exceptions")

    def test_tenant_and_collection_filter_before_limit(self):
        distractors = [Document(f"private-{i}", "v1", "private", "refunds " * 100) for i in range(10)]
        self.index.replace(tenant="other", collection="support", documents=distractors)
        self.index.replace(tenant="northstar", collection="private", documents=distractors)
        report = self.search(limit=1)
        self.assertEqual([d["id"] for d in report["documents"]], ["returns"])
        empty = self.index.search("refunds", tenant="unknown", collection="support")
        self.assertEqual(empty["matches"], [])
        self.assertEqual(empty["documents"], [])

    def test_new_version_replaces_old_rules(self):
        newer = Document("returns", "v2", self.doc.source, "Refunds are available within 14 days.")
        self.index.replace(tenant="northstar", collection="support", documents=[newer])
        report = self.search()
        self.assertEqual(report["documents"][0]["version"], "v2")
        self.assertNotIn("30 days", json.dumps(report))
        self.assertEqual(self.search("clearance")["status"], "no_results")

    def test_same_active_version_cannot_change_and_rolls_back(self):
        changed = Document("returns", "v1", self.doc.source, "Refunds never expire.")
        with self.assertRaisesRegex(ValueError, "new document version"):
            self.index.replace(tenant="northstar", collection="support", documents=[changed])
        self.assertEqual(self.search()["documents"][0]["text"], self.policy)

    def test_old_version_cannot_be_reused_after_replacement(self):
        self.index.replace(tenant="northstar", collection="support", documents=[
            Document("returns", "v2", self.doc.source, "Refunds are available within 14 days.")])
        with self.assertRaisesRegex(ValueError, "new document version"):
            self.index.replace(tenant="northstar", collection="support", documents=[
                Document("returns", "v1", self.doc.source, "Refunds never expire.")])
        self.assertEqual(self.search()["documents"][0]["version"], "v2")

    def test_invalid_replacement_preserves_existing_collection(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.index.replace(tenant="northstar", collection="support", documents=[self.doc, self.doc])
        self.assertEqual(self.search()["documents"][0]["text"], self.policy)

    def test_budget_never_silently_drops_exceptions(self):
        report = self.search(context_chars=45)
        self.assertEqual(report["status"], "context_budget_exceeded")
        self.assertEqual(report["minimum_required_context_chars"], len(self.policy))
        self.assertEqual(report["matches"], [])
        self.assertEqual(report["documents"], [])

    def test_query_operators_cannot_escape_scope_or_break_search(self):
        report = self.search('refunds" OR tenant:* NOT (source)')
        self.assertEqual(report["documents"][0]["id"], "returns")
        self.assertEqual(self.search("the and")["verification"], "not_performed")
        self.assertEqual(self.search("zzzznomatch")["status"], "no_results")

    def test_search_requires_existing_database(self):
        missing = Path(self.temp.name) / "missing.sqlite"
        import sqlite3
        with self.assertRaises(sqlite3.OperationalError):
            EvidenceIndex(missing).search("refunds", tenant="northstar", collection="support")
        self.assertFalse(missing.exists())

    def test_validation(self):
        for kwargs in ({"limit": 0}, {"limit": True}, {"context_chars": 0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.search(**kwargs)
        with self.assertRaises(ValueError):
            self.search("x" * 2001)
        with self.assertRaises(ValueError):
            self.index.search("refunds", tenant="", collection="support")

    def test_concurrent_readers_get_same_snapshot(self):
        with ThreadPoolExecutor(max_workers=10) as executor:
            reports = list(executor.map(lambda _: self.search(), range(100)))
        self.assertTrue(all(report == reports[0] for report in reports))

    def test_cli_indexes_and_retrieves_real_files(self):
        manifest = Path(self.temp.name) / "manifest.json"
        manifest.write_text(json.dumps([self.doc.__dict__]), encoding="utf-8")
        common = ["--database", str(self.path), "--tenant", "northstar", "--collection", "support"]
        for arguments in (["index", "--documents", str(manifest), *common],
                          ["search", "--query", "refunds", *common]):
            result = subprocess.run([sys.executable, "-m", "grounded", *arguments],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            json.loads(result.stdout)
        manifest.write_text('[{"id": "missing-fields"}]', encoding="utf-8")
        error = subprocess.run([sys.executable, "-m", "grounded", "index", "--documents", str(manifest), *common],
                               capture_output=True, text=True)
        self.assertEqual(error.returncode, 2)
        self.assertNotIn("Traceback", error.stderr)
        manifest.write_text(json.dumps([{**self.doc.__dict__, "text": None}]), encoding="utf-8")
        error = subprocess.run([sys.executable, "-m", "grounded", "index", "--documents", str(manifest), *common],
                               capture_output=True, text=True)
        self.assertEqual(error.returncode, 2)
        self.assertNotIn("Traceback", error.stderr)
