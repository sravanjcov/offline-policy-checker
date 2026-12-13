# Interface contract

The core requires Python 3.10+ and the standard library. Run commands from the
repository root. This document describes `check`, `analyze`, `demo`, and `check`
CLI behavior; the optional search interface is documented separately.

## Python

```python
from grounded import analyze, check

records = check(reference="We do not reimburse return shipping.",
                answer="We reimburse return shipping.")
report = analyze(reference="We do not reimburse return shipping.",
                 answer="We reimburse return shipping.")
assert report["claims"] == records
```

`check(reference: str, answer: str) -> list[dict]` returns one record per detected
claim, in answer order. Empty answers return an empty list. No exception is
raised merely because a verdict is unfavorable.

| Claim field | Contract |
| --- | --- |
| `claim` | Original answer substring, including internal wrapped newlines. |
| `verdict` | `supported`, `contradicted`, or `not_supported`. |
| `reason` | Human-readable explanation; wording may evolve. |
| `reason_code` | Machine-readable explanation; see below. |
| `source` | Location in the **answer**: `start`, `end`, `line`, `end_line`. |
| `evidence` | `null`, or an object with original policy `text`, one-based `line`, and `role`. |

Offsets use Python string indexes, starting at zero, with an exclusive `end`.
They are not UTF-8 byte offsets. `answer[start:end] == claim`. Line numbers start
at one. Leading and trailing excerpt whitespace is excluded; internal policy
text remains verbatim.

Evidence roles are `supporting`, `contradicting`, and `context`. The first two
correspond to established verdicts. `context` explains an abstention and must
not be displayed or consumed as supporting evidence. Evidence can be absent.

`analyze(reference: str, answer: str) -> dict` adds:

| Report field | Contents |
| --- | --- |
| `schema_version` | Currently `"1.0"`. |
| `policy` | Passage count, recognized count, and `fully_recognized`. |
| `summary` | Claim count and counts for each verdict. |
| `diagnostics` | Unrecognized policy passages, empty reference, or empty answer. Policy diagnostic locations refer to the reference. |
| `claims` | The same records returned by `check()`. |

Reports are deterministic and JSON-serializable. Core reports contain no random
IDs or timestamps. Consumers should tolerate additive fields and new reason
codes within schema version 1. Recognition counts measure grammar coverage only.

## Reason codes

| Code | Meaning |
| --- | --- |
| `matching_rule` | Matching scope and polarity establish the claim. |
| `opposite_rule` | Matching scope and opposite polarity contradict it. |
| `scope_mismatch` | A related rule has a different condition or deadline. |
| `exclusivity_unverified` | The claim adds `only` without policy support. |
| `unrecognized_claim` | Claim wording is outside the grammar. |
| `incomplete_reference` | The policy is empty or partly unrecognized. |
| `conflicting_rules` | Opposite rules exist under the same scope. |
| `interacting_scopes` | Related scopes cannot be safely reconciled. |
| `no_matching_rule` | No parsed rule establishes the claim's subject. |

All codes other than `matching_rule` and `opposite_rule` produce `not_supported`.
That verdict means unverified, not necessarily false.

## Supported grammar

The semantic patterns below are exhaustive; examples do not expand the grammar.
Each complete sentence must match one pattern after narrow normalization.

- `BENEFITS are [not] available within N UNITS of ANCHOR [[only] for CONDITION items].`
- `BENEFITS are [not] available [only] for CONDITION items within N UNITS of ANCHOR.`
- `[CONDITION] items are [not] eligible for [a/an] BENEFIT within N UNITS of ANCHOR.`
- `We [do not] reimburse OBJECT.`
- `OBJECT is/are [not] reimbursed.`

| Variable | Accepted values |
| --- | --- |
| `BENEFIT(S)` | refund, exchange, replacement; singular/plural normalization. |
| `CONDITION` | unopened, opened, unused, used, damaged, defective, sealed. |
| `N` | One to nine ASCII digits; leading zeros normalize numerically. |
| `UNITS` | day(s), week(s), hour(s); units are not converted. |
| `ANCHOR` | delivery, purchase, receipt. |
| `OBJECT` | An exact one-to-five-word alphabetic phrase, subject to reserved-word rejection. |

Case, whitespace, and terminal periods/exclamation marks normalize. Questions
remain unverified. The parser rejects negation combined with exclusivity as
ambiguous. Reimbursement objects reject conjunction, condition, modality, and
negation keywords; arbitrary noun phrases are not semantically interpreted.

The checker does not equate `unused` and `unopened`, resolve pronouns, convert
weeks to days, reason about intervals, or infer customer-specific eligibility.

Segmentation handles punctuation, paragraphs, ordinary wrapped lines, and plain
list markers. Independent-looking answer clauses can split at `and`, `but`, or
semicolons. Sentences containing `if`, `unless`, `except`, `provided`, `only`,
`when`, or `until` remain intact to avoid guessing qualifier scope. Abbreviations,
quotes, nested clauses, and ambiguous line breaks can be segmented poorly.

## CLI

```sh
python -m grounded demo
python -m grounded demo --json
python -m grounded check --reference policy.txt --answer answer.txt
python -m grounded check --reference policy.txt --answer answer.txt --json
python -m grounded check --reference policy.txt --answer answer.txt --json --report
python -m grounded check --reference policy.txt --answer answer.txt --strict
```

Plain text is the default. `--json` emits the compact claim list for `check`;
`--json --report` emits the full report. The demo emits one result per example.
`--report` without `--json` is an argument error. Diagnostics accompany reports;
errors go to stderr without a traceback for handled input/file errors.

| Exit | Meaning |
| --- | --- |
| `0` | Completed; ordinary checks do not fail the process because of claim verdicts. |
| `1` | With `--strict`, at least one claim is unverified/contradicted, there are no claims, or the policy is not fully recognized. |
| `2` | Invalid arguments, file errors, encoding errors, or invalid input. |

The bundled mixed answer intentionally exits 1 with `--strict`, while printing
the full result. `--help` and `--version` are available.

Both inputs must be strings of at most 100,000 characters. API calls raise
`TypeError` for other types and `ValueError` for excessive length or prohibited
control characters. CLI files must be UTF-8, optionally with a BOM. File reads
are bounded to handle the maximum UTF-8 expansion before length validation.
