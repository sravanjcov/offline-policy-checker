# Offline Policy Checker

A personal project exploring offline verification of claims in customer-support
answers against a supplied policy. It returns a verdict, a reason, and an available
policy excerpt. The implementation uses a small deterministic grammar for refund,
exchange, replacement, and reimbursement rules.

**This is a scoped rule-based checker, not a general natural-language entailment
system.** Wording outside the grammar remains unverified, even when a person
could establish support. No model, API key, paid service, or runtime network
access is used.

## Run

From the repository root, with Python 3.10+:

```sh
python -m grounded demo
```

No installation or third-party packages are needed for the core checker. The
demo runs the three handwritten examples against [policy.txt](policy.txt):

| Case | Answer | Expected verdicts |
| --- | --- | --- |
| [Supported](examples/supported.txt) | Unopened items are eligible for a refund within 30 days of delivery. | `supported` |
| [Unsupported](examples/unsupported.txt) | Refunds are issued as store credit. | `not_supported` |
| [Mixed](examples/mixed.txt) | Eligible unopened-item refund, plus a promise to reimburse return shipping. | `supported`, `contradicted` |

Check different UTF-8 files:

```sh
python -m grounded check --reference policy.txt --answer answer.txt
python -m grounded check --reference policy.txt --answer answer.txt --json
```

Or call the same verification path from Python:

```python
from grounded import check

records = check(
    reference="We do not reimburse return shipping.",
    answer="We reimburse return shipping.",
)
assert records[0]["verdict"] == "contradicted"
```

## What a verdict means

| Verdict | Meaning within the supported grammar |
| --- | --- |
| `supported` | A policy rule establishes the claim with matching scope and polarity. |
| `contradicted` | A policy rule explicitly establishes the opposite polarity under matching scope. |
| `not_supported` | The checker cannot establish either result. This includes missing facts, unfamiliar wording, scope differences, and ambiguity. |

Support is relative to the supplied document; it does not establish that the
document is true, current, or authoritative. Every verdict applies to a detected
claim span. Claim segmentation is heuristic.

## Design

The core has four steps: **preserve claim spans → parse structured facts → compare
scope and polarity → attach evidence**. Parsing uses full matches so a condition
such as `unopened` cannot disappear during normalization. Evidence keeps the
original policy text and line number; excerpts explaining abstention are labeled
as context rather than supporting evidence.

The main tradeoff is conservative coverage: **any unrecognized policy passage
makes all claims abstain**. This avoids silently ignoring an exception but also
means a heading or unrelated sentence can block otherwise verifiable claims.
It is a design choice with a measured cost, not a correctness guarantee.

See [architecture and decisions](docs/ARCHITECTURE.md) and the
[interface contract and grammar](docs/INTERFACE.md).

## Check the work

Run the dependency-free core tests:

```sh
python -m unittest tests.test_grounded tests.test_product -v
```

**44 core tests passed on Python 3.12.10.** They cover the three examples, dropped
conditions, changed deadlines, negation, exceptions, conflicting rules, source
offsets, file errors, JSON output, and strict exit status. Example tests assert
claim text, verdict order, and exact evidence—not just successful execution.

Additional evaluation is reproducible with:

```sh
python -m evaluations.run
```

The evaluation found 2,835/3,402 exact case matches on controlled template
variations. All 567 supported natural paraphrases abstained. On a more realistic
synthetic policy, all 19 claims abstained, including 12 supported claims and five
contradictions. These findings expose limited coverage; the generated cases do
not establish general accuracy. See [the evaluation report](evaluations/REPORT.md).
The runner reports semantic mismatches as findings; exit zero means it completed.

## One thing I would change

Add the deadline paraphrase `up to N days after delivery`, with paired tests that
change the item condition and deadline anchor. Currently, “You can get a refund
for an unopened item up to 30 days after delivery” is policy-supported but returns
`not_supported`. I would improve that measured coverage gap before adding more
infrastructure.

## Review guide

| Read | Purpose |
| --- | --- |
| [Development notes](docs/DEVELOPMENT.md) | Project scope, AI-assisted development, and unfinished work. |
| [Architecture](docs/ARCHITECTURE.md) | Module responsibilities, decision order, tradeoffs, and performance limits. |
| [Interface](docs/INTERFACE.md) | Output schema, grammar, input validation, and CLI behavior. |
| [Evaluation](evaluations/REPORT.md) | Reproduction commands, measured failures, and measurement limits. |

An **optional follow-up experiment** explores versioned evidence retrieval and
Open Knowledge Format (OKF). It is not needed to run the core checker,
and its search results are not claim verdicts. It uses optional local parsing
packages; the application still runs offline. See the
[OKF experiment](evaluations/OKF_PLAN.md) for setup and its separate benchmark.
