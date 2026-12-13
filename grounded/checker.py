"""A small, fail-closed grammar, not a general natural-language reasoner."""

from dataclasses import dataclass
import re

from .text import claims, sentences


MAX_INPUT_CHARS = 100_000


@dataclass(frozen=True)
class Fact:
    kind: str
    subject: str
    condition: str = ""
    deadline: tuple = ()
    positive: bool = True
    exclusive: bool = False


@dataclass(frozen=True)
class Passage:
    text: str
    line: int
    fact: Fact | None


BENEFIT = r"(?P<benefit>refunds?|exchanges?|replacements?)"
CONDITION = r"(?P<condition>unopened|opened|unused|used|damaged|defective|sealed)"
TIME = r"within (?P<number>[0-9]{1,9}) (?P<unit>days?|weeks?|hours?) of (?P<anchor>delivery|purchase|receipt)"

# Full matches are essential: unmatched restrictions must never disappear.
ELIGIBILITY = [
    re.compile(BENEFIT + r" are (?P<negative>not )?available " + TIME
               + r"(?: (?:only )?for " + CONDITION + r" items)?"),
    re.compile(BENEFIT + r" are (?P<negative>not )?available (?:only )?for "
               + CONDITION + r" items " + TIME),
    re.compile(r"(?:" + CONDITION + r" )?items are (?P<negative>not )?eligible for (?:a |an )?"
               + BENEFIT + r" " + TIME),
]


def _parse(text: str) -> Fact | None:
    if text.rstrip().endswith("?"):
        return None
    normalized = re.sub(r"\s+", " ", text.lower()).strip().rstrip(".!")
    for pattern in ELIGIBILITY:
        match = pattern.fullmatch(normalized)
        if match:
            fields = match.groupdict()
            if fields.get("negative") and "only" in normalized.split():
                return None  # Negation plus exclusivity has ambiguous scope.
            return Fact(
                "eligibility", fields["benefit"].removesuffix("s"),
                fields.get("condition") or "",
                (int(fields["number"]), fields["unit"].removesuffix("s"), fields["anchor"]),
                not bool(fields.get("negative")),
                "only" in normalized.split(),
            )
    active = re.fullmatch(r"we (?P<negative>do not )?reimburse (?P<object>[a-z]+(?: [a-z]+){0,4})", normalized)
    passive = re.fullmatch(r"(?P<object>[a-z]+(?: [a-z]+){0,4}) (?:is|are) (?P<negative>not )?reimbursed", normalized)
    match = active or passive
    if match:
        obj = match["object"]
        # Keep the object a plain noun phrase, never a condition or modality.
        reserved = {"and", "or", "if", "unless", "except", "only", "when", "within",
                    "without", "not", "no", "never", "always", "sometimes", "may",
                    "must", "can", "will", "provided", "until"}
        if not reserved.intersection(obj.split()):
            return Fact("reimbursement", obj, positive=not bool(match["negative"]))
    return None


def _evidence(passage: Passage, role: str) -> dict:
    return {"text": passage.text, "line": passage.line, "role": role}


def _validate(text: str, name: str) -> None:
    if not isinstance(text, str):
        raise TypeError(f"{name} must be a string")
    if len(text) > MAX_INPUT_CHARS:
        raise ValueError(f"{name} exceeds the {MAX_INPUT_CHARS:,}-character limit")
    if any(ord(char) < 32 and char not in "\t\r\n" for char in text):
        raise ValueError(f"{name} contains a control character; use plain text")


def check(reference: str, answer: str) -> list[dict]:
    """Return one JSON-serializable record per detected claim, in answer order.

    Only the supplied reference is considered. If any reference sentence falls
    outside the grammar, all verdicts abstain: it might qualify a parsed rule.
    Evidence roles distinguish support, contradiction, and context for abstention.
    """
    return analyze(reference, answer)["claims"]


def analyze(reference: str, answer: str) -> dict:
    """Return a versioned report, including policy coverage and diagnostics.

    check() remains the compact list API. Both functions use the same verdicts.
    All report fields are deterministic; no network, timestamps, or hidden state.
    """
    _validate(reference, "reference")
    _validate(answer, "answer")
    reference_spans = sentences(reference)
    passages = [Passage(span.text, span.line, _parse(span.text)) for span in reference_spans]
    complete_reference = bool(passages) and all(p.fact is not None for p in passages)
    results = []
    for span in claims(answer):
        claim = span.text
        fact = _parse(claim)
        record = {"claim": claim, "verdict": "not_supported", "reason": "", "reason_code": "",
                  "source": span.location(), "evidence": None}
        candidates = [p for p in passages if fact and p.fact
                      and (p.fact.kind, p.fact.subject) == (fact.kind, fact.subject)]
        same_scope = [p for p in candidates
                      if (p.fact.condition, p.fact.deadline) == (fact.condition, fact.deadline)]
        agreeing = [p for p in same_scope if p.fact.positive == fact.positive]
        opposing = [p for p in same_scope if p.fact.positive != fact.positive]
        if not fact:
            record["reason_code"] = "unrecognized_claim"
            record["reason"] = "Claim wording or qualifier is outside the verification grammar."
        elif not complete_reference:
            record["reason_code"] = "incomplete_reference"
            record["reason"] = "Reference is empty or contains unrecognized wording that may qualify its rules."
        elif agreeing and opposing:
            record["reason_code"] = "conflicting_rules"
            record["reason"] = "The reference contains conflicting rules under the same conditions."
        elif same_scope and len(same_scope) != len(candidates):
            record["reason_code"] = "interacting_scopes"
            record["reason"] = "Related policy rules have different scopes; their interaction cannot be verified."
        elif agreeing and fact.exclusive and not any(p.fact.exclusive for p in agreeing):
            record["reason_code"] = "exclusivity_unverified"
            record["reason"] = "The claim says 'only', but the policy does not establish that exclusion."
        elif agreeing:
            record["reason_code"] = "matching_rule"
            establishing = next(p for p in agreeing if not fact.exclusive or p.fact.exclusive)
            record.update(verdict="supported", reason="The policy establishes this rule with matching conditions.",
                          evidence=_evidence(establishing, "supporting"))
        elif opposing:
            record["reason_code"] = "opposite_rule"
            record.update(verdict="contradicted", reason="The policy explicitly states the opposite under the same conditions.",
                          evidence=_evidence(opposing[0], "contradicting"))
        elif candidates:
            record["reason_code"] = "scope_mismatch"
            record["reason"] = "A related rule exists, but the item condition or deadline does not match."
        else:
            record["reason_code"] = "no_matching_rule"
            record["reason"] = "No verifiable policy rule establishes this claim."
        if record["evidence"] is None and candidates:
            record["evidence"] = _evidence(candidates[0], "context")
        results.append(record)
    diagnostics = [
        {"code": "unrecognized_policy", "message": "This policy passage could not be verified; all claims abstain.",
         "text": span.text, "source": span.location()}
        for span, passage in zip(reference_spans, passages) if passage.fact is None
    ]
    if not passages:
        diagnostics.append({"code": "empty_reference", "message": "The reference contains no policy rules."})
    if not results:
        diagnostics.append({"code": "empty_answer", "message": "The answer contains no claims to check."})
    return {
        "schema_version": "1.0",
        "policy": {"passages": len(passages), "recognized": sum(p.fact is not None for p in passages),
                   "fully_recognized": complete_reference},
        "summary": {"claims": len(results), **{
            verdict: sum(r["verdict"] == verdict for r in results)
            for verdict in ("supported", "contradicted", "not_supported")}},
        "diagnostics": diagnostics,
        "claims": results,
    }
