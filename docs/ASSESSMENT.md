# Assessment notes

The submission implements the core of **Grounded or not**: compare claims in a
support answer with a reference policy, return per-claim decisions, provide three
handwritten examples, and test them. The review entry point is
`python -m grounded demo`; no setup or third-party packages are needed.

## Brief coverage

| Brief requirement | Implementation / evidence |
| --- | --- |
| Function or CLI taking reference and answer | `grounded.check`, `grounded.analyze`, and `python -m grounded check`. |
| Verdict for each claim | Ordered detected claim spans with verdict, reason, source location, and available evidence. |
| Supported, unsupported, and mixed examples | `examples/supported.txt`, `unsupported.txt`, and `mixed.txt`, sharing `policy.txt`. |
| Tests running the examples | `CheckerTests.test_readable_examples_table` checks claim text, verdict order, count, and exact evidence; CLI tests run the demo. |
| Runs with one command | `python -m grounded demo`. |
| Explain a limitation / change | README's known false negative and next deadline-paraphrase improvement. |
| Use Codex | Codex assisted implementation, tests, evaluation, and documentation; see below. |

Explicit contradiction is implemented as an optional stretch. Omission detection
is not implemented: the inputs do not specify which facts the customer's question
required. There is no claim that the checker handles arbitrary natural language.

## Approach and Codex use

The implementation was developed with Codex through an iterative conversation.
The initial approach used a narrow deterministic grammar to keep decisions
inspectable and the runtime offline. Follow-up work challenged the approach with
changed restrictions, conflicts, additional wording, and a larger synthetic
retailer policy rather than relying on the three demo cases alone.

That evaluation exposed a substantial limitation: the checker abstains on all
19 claims in the larger retailer workflow. The documentation reports the failure
instead of treating conservative abstention or successful execution as semantic
accuracy. The next improvement is deliberately small and testable: support one
new deadline paraphrase without losing conditions or changing anchors.

The repository also includes later OKF/retrieval experiments beyond the brief's
suggested one-hour scope. They are separate from the core verdict path and are
not required to review the submission. No claim is made that all repository work
was completed within an hour. The frty2 inspiration stretch was not implemented.

## Where implementation stopped

The core CLI, examples, tests, source tracing, and limitations are implemented.
Verification remains restricted to the documented grammar. No general entailment
model, omission detector, customer-facing server, or production deployment was
built. The OKF experiment retrieves context but does not decide claim support.

The recorded core run passed 44 tests on Python 3.12.10. A separate run with the
optional OKF packages passed 66 tests across the repository. These are regression
results, not an independent accuracy estimate. Reproduction commands and the
broader evaluation's failure cases are linked from the README.

## Public repository

The application uses synthetic fixtures, and runtime databases, virtual
environments, bytecode, and common credential files are excluded from Git.
Publishing still requires choosing the public repository destination. Repository
visibility and the final pushed contents must be checked at publication time;
documentation alone does not establish that a repository has been published.
