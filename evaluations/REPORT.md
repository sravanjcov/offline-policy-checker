# Checker evaluation — 13 December 2026

The current implementation is a working, conservative offline verifier for a
small policy grammar. This evaluation does **not** establish readiness for general
customer-support traffic. The largest practical gap is useful language coverage,
followed by document-wide abstention. Input size alone is not the main obstacle.

## What happens inside

`grounded/__main__.py` reads bounded UTF-8 files and calls `analyze()` in
`grounded/checker.py`. `grounded/text.py` segments the reference and answer while
preserving source positions. The checker full-matches a few eligibility and
reimbursement sentence patterns, compares conditions/deadlines/polarity, and
attaches evidence. Unknown wording causes abstention. There is no model call,
retrieval service, database, or deployed application in this verification path.

This exploratory run evaluates the checker contract and a broader synthetic
business scenario. It is not an independent accuracy estimate. Project scope and
development context are in [development notes](../docs/DEVELOPMENT.md). The
verifier implementation was left unchanged by this evaluation.

## Reproduce

```sh
python -m unittest tests.test_grounded tests.test_product -v
python -m evaluations.run
python -m grounded check --reference evaluations/retailer_policy.txt --answer evaluations/retailer_response.txt --json --report --strict
```

The first command passed **44 tests**. The evaluation runner writes
`evaluations/results.json`; its successful exit indicates completion, not semantic
acceptance. The last command intentionally exits **1**, with all six claims
unverified, and demonstrates the actual CLI workflow on the larger policy.

## Business scenario and expectations

The fictional Northstar retailer has returns, exchanges, replacements, shipping,
clearance exclusions, international duties, receipt requirements, holiday
extensions, refund destinations, damaged-item procedures, subscriptions, and gift
cards. The document contains 15 detected passages, of which just five are
recognized. It includes ordinary headings and exceptions on purpose.

`retailer_answers.json` defines 17 manually labeled responses containing 19
claims: 12 supported, five contradicted, and two unsupported. Labels describe what
the supplied policy establishes, independently of the implementation's grammar.
There are exact copies as well as paraphrases and invented promises. The refund
examples refer to ordinary eligible items; the clearance and holiday cases are
tested separately. Changed deadlines in the controlled suite expect abstention
because the contract does not infer contradiction from a changed number.

| Evaluation | Result | Interpretation |
| --- | --- | --- |
| Existing regression suite | 44/44 pass | Documented behavior remains consistent. |
| Controlled mutations | 2,835/3,402 exact case matches | All 567 natural paraphrases abstained. |
| Controlled support recall | 567/1,134 = 50% | The supported template passes; the natural paraphrase does not. |
| Controlled contradiction recall | 567/567 = 100% | Explicit opposite polarity works in the supported grammar. |
| Realistic retailer workflow | 1/17 exact response matches | All 19 claims abstained; one response consisted solely of an unsupported claim. |
| Retailer support / contradiction recall | 0/12 and 0/5 | Neither true support nor explicit contradiction was identified. |
| Adversarial and coverage probes | 5/7 exact case matches | A heading and an unrelated rule blocked otherwise supported claims. |
| False support across aligned labeled claims | 0 observed | Limited evidence from these fixtures, not a general safety guarantee. |
| Claim offsets, evidence excerpts/roles, segmentation counts | No errors in these fixtures | Counts and provenance checks passed; this does not establish semantic segmentation generally. |

The controlled suite has 567 combinations of benefit, condition, deadline, unit,
and anchor. Each has six variants: supported wording, opposite polarity, missing
condition, changed deadline, added qualifier, and a supported natural paraphrase.
These 3,402 cases share templates; they are **not 3,402 independent real-world
examples**. Reported percentages describe this constructed set only. The JSON
contains confusion matrices and up to 25 mismatch examples per suite; segmentation
mismatches would be counted separately rather than silently zipped into a matrix.

## Scale measurements

Serial API measurements on this machine, using Python 3.12. Independent generated
reimbursement subjects exercise matching across many rules. Each rule-count
measurement is the median of three runs; limit probes are single runs.

| Input shape | Measured time | Outcome |
| --- | --- | --- |
| 100 rules × 100 claims | 0.0061 s | All supported |
| 500 rules × 500 claims | 0.0820 s | All supported |
| 1,000 rules × 1,000 claims | 0.2785 s | All supported |
| 100,000-character reference, mostly padding | 0.0102 s | Accepted |
| 100,000-character answer, mostly padding | 0.0108 s | Accepted |
| 100,000-character dense answer, 4,545 claims | 1.8943 s | All supported |
| 100,001 characters in either input | — | Rejected with `ValueError` |

All eight scale/boundary checks passed. Padding probes validate boundaries rather
than complex reasoning. These timings exclude CLI startup and rendering and do
not measure concurrent traffic, peak memory, production throughput, or an SLA.
The maximum reference and maximum answer were not tested densely together.

Code inspection explains potential scaling costs: `analyze()` scans policy
passages for every claim, and `_line_at()` repeatedly scans source prefixes.
The observed timings are consistent with those costs but are not a complexity
proof or a profiler result.

## Findings and next work

1. **Document-wide abstention prevents ordinary policy use.** The single
   `complete_reference` flag gates every recognizable claim. Even a heading or an
   unrelated gift-card sentence blocks shipping verification. This is documented
   conservative behavior, but it makes the broader workflow ineffective. Do not
   simply discard unknown passages: exceptions can materially change a rule.
2. **Natural paraphrases remain unsupported.** Every controlled `You can get ...`
   paraphrase abstained. Expand language coverage with paired positive and
   restriction-changing examples before accepting them as equivalent.
3. **Abstention hides useful contradiction signals.** The retailer policy clearly
   denies return-shipping reimbursement, yet the opposite claim gets
   `not_supported` because the document is only partly parsed. Consumers need to
   treat abstention as unresolved review, never as correctness.
4. **Large synthetic inputs work, with increasing latency.** Consider indexing
   parsed subjects and precomputing line boundaries if size is a requirement.
   Reuse the measurements to establish whether an optimization actually helps.

The current project needs explicit scope and reproducible evaluation. For a
broader product, first add policy scope and exception handling,
then measure useful coverage and false support on a separately labeled, held-out
set of realistic responses. Add deployment and concurrent-load testing only when
a service exists. Expanding infrastructure alone will not solve the measured
language and abstention gaps.
