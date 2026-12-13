# Development notes

Offline Policy Checker is a personal project exploring deterministic verification
of customer-support claims against policy text. The primary interface accepts a
reference and an answer, then returns ordered claim spans, decisions, reasons,
and available policy evidence.

## Scope

The project includes a Python interface, a local CLI, three handwritten examples,
and regression tests. The examples demonstrate supported wording, an unsupported
promise, and a response mixing a supported claim with an explicit contradiction.
Run them with `python -m grounded demo`; the core needs no third-party packages.

The checker intentionally supports a small grammar. It does not interpret
arbitrary natural language, detect omitted facts, establish source authority, or
determine which policies apply to a particular customer.

## Development approach

Codex assisted implementation, tests, evaluation, and documentation through an
iterative development conversation. The implementation uses deterministic
patterns to make scope matching inspectable and keep the runtime offline.

Follow-up evaluation challenged the initial examples with changed restrictions,
conflicts, additional wording, and a larger synthetic retailer policy. The
checker abstained on all 19 claims in that broader workflow. This failure is
documented because successful execution and conservative abstention do not
establish useful semantic coverage.

The next improvement would support one additional deadline paraphrase while
retaining conditions and deadline anchors, with paired negative examples.

## Experimental retrieval

A separate experiment reads linked Open Knowledge Format concepts into a local
SQLite evidence index. It preserves source locations and retrieves declared
exception relationships. Retrieval does not produce claim-support verdicts.
The experiment is not required to run the core checker.

The [evaluation report](../evaluations/REPORT.md) records quality failures and
scale measurements. The [OKF notes](../evaluations/OKF_PLAN.md) explain the
retrieval implementation and its local benchmark. Neither establishes production
readiness or general natural-language accuracy.

## Current status

The core CLI, examples, tests, and source tracing are implemented. Verification
remains restricted to the documented grammar. No general entailment model,
omission detector, customer-facing server, or production deployment was built.

The core regression run passed 44 tests on Python 3.12.10. A separate run with the
optional OKF packages passed 66 tests across the repository. Fixtures are
synthetic, and generated databases and local environments are excluded from Git.
