"""Local retrieval benchmark, not an HTTP or model-serving load test.

Run: python -m evaluations.retrieval_load
Writes disposable SQLite files below evaluations/ and a JSON measurement report.
"""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import platform
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from grounded.okf import describe_context, load_bundle
from grounded.retrieval import EvidenceIndex


HERE = Path(__file__).resolve().parent


def main():
    with TemporaryDirectory(dir=HERE) as folder:
        root = Path(folder)
        bundle = root / "bundle"
        bundle.mkdir()
        for number in range(1000):
            (bundle / f"policy-{number}.md").write_text(
                "---\ntype: Policy\nstatus: stable\nx-grounded-requires: [/exceptions.md]\n"
                f"sources: [{{resource: 'https://example.invalid/policies/{number}'}}]\n---\n"
                f"# Returns\n\nRefunds for productcode{number} are available within 30 days.\n\n"
                "See [exceptions](exceptions.md).", encoding="utf-8")
        (bundle / "exceptions.md").write_text("---\ntype: Policy\n---\n# Exceptions\n"
                                              "Clearance items cannot be returned.", encoding="utf-8")
        index = EvidenceIndex(root / "load.sqlite")
        start = perf_counter()
        documents, _ = load_bundle(bundle)
        parsing_seconds = perf_counter() - start
        start = perf_counter()
        published = index.replace(tenant="northstar", collection="support", documents=documents)
        indexing_seconds = perf_counter() - start

        def request(number):
            doc_id = number % 1000
            start = perf_counter()
            report = describe_context(index.search(f"refunds productcode{doc_id}", tenant="northstar", collection="support", limit=1))
            elapsed = (perf_counter() - start) * 1000
            correct = (report["status"] == "retrieved"
                       and {document["id"] for document in report["documents"]} == {f"policy-{doc_id}", "exceptions"}
                       and any("Clearance items cannot be returned." in document["text"] for document in report["documents"]))
            return elapsed, correct

        # Warm up connection/file-system caches outside the measured window.
        request(0)
        start = perf_counter()
        with ThreadPoolExecutor(max_workers=100) as executor:
            requests = list(executor.map(request, range(1000)))
        seconds = perf_counter() - start
    times = sorted(elapsed for elapsed, _ in requests)
    output = {"python": platform.python_version(), "platform": platform.platform(),
              "documents": published["documents"], "passages": published["passages"],
              "okf_parsing_seconds": round(parsing_seconds, 4),
              "indexing_seconds": round(indexing_seconds, 4), "workers": 100, "requests": len(requests),
              "correct_source_and_exception_context": sum(correct for _, correct in requests),
              "elapsed_seconds": round(seconds, 4), "requests_per_second": round(len(requests) / seconds, 2),
              "latency_ms": {"p50": round(median(times), 3), "p95": round(times[int((len(times) - 1) * .95)], 3),
                             "max": round(max(times), 3)},
              "limits": "Synthetic lexical queries, warm cache, one local process. No HTTP, auth, model calls, "
              "network, ingestion contention, or production traffic. Not a customer SLA."}
    (HERE / "retrieval_results.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output, indent=2))
    if not all(correct for _, correct in requests):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
