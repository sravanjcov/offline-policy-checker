# Architecture

The core verifies a small set of policy assertions without a model or external
service. Its public interface accepts two strings; policy interpretation and
claim decisions live behind that interface. Both the CLI and Python callers use
the same decision path.

## Data flow and responsibilities

```mermaid
flowchart LR
    I[Reference and answer] --> V[Validate inputs]
    V --> S[Segment with original offsets]
    S --> P[Parse structured facts]
    P --> D[Compare scope and polarity]
    D --> R[Report with evidence and diagnostics]
    R --> J[JSON or Python records]
    R --> T[Plain-text rendering]
```

| Module | Responsibility | Deliberately excluded |
| --- | --- | --- |
| `grounded/text.py` | Detect passages and claim spans; retain offsets and line numbers. | Deciding support or rewriting source text. |
| `grounded/checker.py` | Validate strings, parse facts, compare rules, produce verdicts and diagnostics. | File I/O, network calls, presentation, and retrieval. |
| `grounded/presentation.py` | Render an existing report, including evidence roles. | Changing verdicts or reinterpreting policy. |
| `grounded/__main__.py` | Read bounded files, parse arguments, call the library, select output and exit status. | A separate verification algorithm. |

`check()` returns claim records from `analyze()`; it does not implement another
checker. `analyze()` also returns policy coverage, counts, and diagnostics. No
cache, mutable policy store, timestamps, or hidden context affect core verdicts.

The CLI additionally registers the optional indexing/search commands. Those use
`retrieval.py` and `okf.py`; the core checker does not import either module or use
their results as evidence. See [the optional experiment](../evaluations/OKF_PLAN.md).

## Representation

`Span` contains the original substring, half-open character offsets, and line
numbers. Normalization is used only for parsing; output retains the original
claim and policy wording.

`Fact` holds a rule kind, subject, condition, deadline tuple, polarity, and
exclusivity flag. A deadline records its number, unit, and anchor independently.
Thus `30 days of delivery` and `30 days of purchase` cannot match accidentally.
Reimbursement subjects are exact noun phrases rather than embedding similarities.

`Passage` couples an original policy excerpt and line number to its parsed fact,
or to `None` when its wording is unrecognized. This keeps parsing failures visible
instead of dropping them before verification.

## Verification decision order

For each detected claim, related rules share a fact kind and subject. Rules under
the same scope additionally share condition and deadline. The decision order is:

1. Unrecognized claim → abstain.
2. Empty or partly unrecognized policy → abstain.
3. Agreeing and opposing rules under the same scope → abstain.
4. A matching scope coexists with other related scopes → abstain.
5. The claim adds exclusivity that the policy does not establish → abstain.
6. An agreeing rule remains → supported.
7. An opposing rule remains → contradicted.
8. Otherwise → abstain for a scope mismatch or absent rule.

Abstention is represented as `not_supported`, with a machine-readable reason
code. A claim outside the grammar can therefore receive `unrecognized_claim`
even when the policy is also incomplete. Different deadline numbers do not imply
contradiction; no interval reasoning is implemented.

## Decisions and costs

| Decision | Reason | Cost |
| --- | --- | --- |
| Deterministic grammar | Offline, reproducible decisions with inspectable scope matching. | Narrow paraphrase and domain coverage. |
| Full-match parsing | Extra qualifiers cannot be discarded to make a sentence fit. | Even harmless extra wording can cause abstention. |
| Whole-policy coverage gate | An unparsed sentence could qualify an otherwise valid rule. | A heading or unrelated passage blocks all claim verdicts. |
| Conservative clause splitting | Qualifiers remain attached rather than guessing their scope. | Some compound statements remain one unverified span. |
| Explicit evidence roles | Context for an abstention must not look like proof of support. | Consumers must respect the role, not merely the presence of an excerpt. |
| No omission detection | Two texts do not identify which facts a particular customer required. | The checker does not assess answer completeness. |

This is a preference for abstention, not proof that false support is impossible.
The grammar and segmentation heuristics still require behavioral evaluation.
Policy coverage reports parseability, not factual accuracy or completeness.

## Complexity and operational limits

Each claim scans the parsed policy passages: approximately `O(C × P)` rule
comparisons for `C` claims and `P` policy passages. Source-location calculation
repeatedly counts line breaks in prefixes, which can approach quadratic work on
dense inputs. Neither path is optimized as a production serving engine.

Each core input is limited to 100,000 characters. The CLI bounds byte reads before
UTF-8 decoding; the library validates decoded length and rejects C0 controls
other than tabs and normal line endings. Calls return in-memory reports. The
core stores no inputs and performs no runtime network access.

Tests establish the exercised examples, not universal guarantees. Local
large-input measurements and their exclusions are in the
[evaluation report](../evaluations/REPORT.md). The separate 100-worker retrieval
benchmark excludes claim verification and does not establish end-to-end customer
capacity.

## Next change

The first improvement would expand one documented deadline paraphrase, with
negative cases for changed conditions, units, and anchors. A larger redesign
would need explicit policy scope and exception relationships before replacing
the whole-policy abstention gate. Selecting a plausible excerpt and ignoring the
rest of the policy would weaken the current contract.
