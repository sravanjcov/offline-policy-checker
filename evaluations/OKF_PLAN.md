# Optional experiment: OKF evidence retrieval

This follow-up experiment explores **Open Knowledge Format** and a local
100-worker retrieval workload. It goes beyond the assessment's required scope
and is not part of the core claim-verification path. This document separates
implemented retrieval from possible future customer-serving work.
The runtime is **entirely offline**. No hosted model,
remote embedding generation, external source fetching, or paid model request is
part of this implementation. The existing deterministic verifier remains the
verification runtime; unresolved natural-language claims continue to abstain.
The assessment asks for the small checker, examples, and tests; see
[assessment notes](../docs/ASSESSMENT.md). A 100-worker retrieval benchmark is
not a requirement of the brief or evidence of production readiness.

Google Cloud introduced OKF in June 2026. The current upstream specification is
v0.3, now maintained at
[open-knowledge-format/open-knowledge-format](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md).
The older Google repository points to this successor. OKF organizes concepts as
Markdown with structured frontmatter, provenance, lifecycle information, and links.
It does not prescribe the query infrastructure or make a factual correctness guarantee.

## Implemented

`grounded/okf.py` reads concept files with YAML 1.2 and CommonMark parsers. It
preserves complete original text and metadata, skips reserved/nonconcept files,
and resolves root-relative, relative, and reference links. It does not read files
outside the bundle, fetch URLs, or execute bundle code. Unknown types/keys remain
available. Broken links are diagnostics. This is a bounded ingestion profile,
not a complete OKF validator, asset resolver, or attestation implementation.

The application extension `x-grounded-requires` names mandatory concept paths.
The sample refund concept requires its exception concept. A missing required
concept blocks publication. Ordinary concept links and available provenance
concepts also become context dependencies. The search loads the complete
transitive dependency set from one database snapshot, including cycles safely.
If the context cannot fit, it returns no usable context rather than dropping
exceptions silently. An undeclared or missing relationship can still be missed;
the format cannot reconstruct knowledge nobody encoded.

`grounded/retrieval.py` provides a persistent SQLite FTS5/BM25 index. Collections
are replaced atomically, customer/collection filters precede result limiting,
and each operation owns its database connection. Search results retain version,
source identifier, content hash, exact text offsets, full selected concepts,
frontmatter, and related concepts. Review/freshness signals are advisory and
time-sensitive. A declared `human:` reviewer is not authenticated by the file.
No synthetic fixture pretends to have a human review.

The existing `check` command remains the narrow offline rule checker. The new
`search` command explicitly returns `verification: not_performed` and
`sufficiency: not_assessed`. Search rank and OKF metadata are not entailment.

## Try it

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-okf.txt
.\.venv\Scripts\python.exe -m grounded index-okf --bundle knowledge/northstar --database knowledge.sqlite --tenant northstar --collection support
.\.venv\Scripts\python.exe -m grounded search --database knowledge.sqlite --tenant northstar --collection support --query "unopened refund" --limit 1
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe -m evaluations.retrieval_load
```

The sample bundle contains three curated concepts and an original source asset.
Its source is a **synthetic assessment fixture**, not a customer policy. Curation
currently covers refunds, exceptions, and shipping; other policy topics have not
been converted. The source asset is preserved on disk, not automatically read as
verified evidence or snapshotted into the search database.

OKF ingestion has optional dependencies in `requirements-okf.txt`. Existing
offline demo/check commands need no additional packages. Core search uses SQLite
FTS5, which must be available in the Python build. The JSON manifest interface is
bounded to 100,000 characters; the library accepts collections up to 10 million
characters, with up to 100,000 characters per document and 10,000 documents.

## Evidence before a customer launch

The local benchmark uses 100 retrieval workers against 1,001 synthetic OKF
concepts, including a shared mandatory exception. It checks that each of 1,000
queries returns its intended concept and exception. Measurements are saved in
`retrieval_results.json`. This measures local indexing/search/context assembly;
it does **not** establish 100-user end-to-end capacity. Real traffic includes
network, authentication, claim extraction, model latency, quotas, and contention.
In the recorded run, all 1,000 queries returned the correct concept and exception;
p50 was 112 ms and p95 was 213 ms, with approximately 760 local searches/second.
These measurements do not include claim verification and are not production capacity.

Proposed serving flow:

```mermaid
flowchart LR
    S[Authoritative policies] --> C[Curated OKF bundle]
    C --> V[Validate and review changes]
    V --> I[Publish versioned index]
    U[Customer request] --> A[Authenticate and authorize]
    A --> R[Retrieve concepts and linked exceptions]
    I --> R
    R --> E[Check context sufficiency and claim entailment]
    E --> O[Cited verdict or unresolved review]
```

Next work, in dependency order:

1. **Keep the verifier offline and constrained.** Retain the current rule grammar
   and abstention contract. Add only explicit semantic patterns that can be
   verified with paired restriction-changing examples. Retrieval must not bypass
   the existing unknown-policy safeguard. OKF source metadata and search scores
   must not be promoted to a supported verdict. Source excerpts alone do not
   establish entailment. Broader claim verification remains future offline work.
2. **Define customer-specific scope.** Add approved authoritative sources,
   publishing/review ownership, applicability by region/product/date, source
   snapshots, and invalidation when source content changes. Do not auto-publish
   facts derived from customer conversations.
3. **Build the authenticated serving module.** Resolve tenant/collection from
   server-side authorization; a caller-supplied tenant string is not an identity.
   Add request/body limits, deadlines, bounded concurrency, rate limits, and
   explicit overload behavior. Keep ingestion separate from serving. Choose the
   deployment platform and persistence/backup strategy before opening an endpoint.
4. **Run held-out quality evaluation.** Measure retrieval recall, exception
   coverage, false support, contradiction recall, citation accuracy, freshness
   handling, and useful coverage. Use independently labeled real examples, not
   just generated templates. Re-evaluate the 19-claim retailer workflow after the
   verifier is connected; OKF ingestion alone does not fix its current abstentions.
5. **Run sustained 100-user HTTP/model tests.** Include representative query and
   document sizes, continuous arrivals, policy publication during traffic,
   dependency failures, and cross-tenant attempts. Measure throughput, p50/p95/p99,
   timeouts, error rate, cost, memory, queue depth, and freshness lag. Establish
   product-specific acceptance targets before interpreting pass/fail. Test the
   selected offline runtime, without introducing hosted inference to meet a metric.

The current SQLite module is useful for local development and a measured pilot.
It is not an Internet-facing production service, and no deployment or paid model
requests were performed.
