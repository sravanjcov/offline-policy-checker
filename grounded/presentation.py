"""Plain-text presentation, separate from verification and JSON contracts."""

import textwrap


WIDTH = 88


def _wrapped(label: str, text: str) -> list[str]:
    return textwrap.wrap(text, width=WIDTH, initial_indent=label,
                         subsequent_indent=" " * len(label)) or [label]


def render(report: dict, title: str = "Policy check") -> str:
    summary = report["summary"]
    policy = report["policy"]
    claim_label = "claim" if summary["claims"] == 1 else "claims"
    lines = [f"OFFLINE POLICY CHECKER | {title}", "=" * 64,
             f"{summary['claims']} {claim_label}  |  {summary['supported']} SUPPORTED  |  "
             f"{summary['contradicted']} CONTRADICTED  |  {summary['not_supported']} NOT SUPPORTED",
             f"Policy: {policy['recognized']}/{policy['passages']} passages recognized.", ""]
    for number, record in enumerate(report["claims"], 1):
        verdict = record["verdict"].replace("_", " ").upper()
        lines.append(f"{number:02d}  [{verdict}]")
        lines.extend(_wrapped("    Claim:  ", record["claim"]))
        lines.extend(_wrapped("    Reason: ", record["reason"]))
        evidence = record["evidence"]
        if evidence:
            role = {"supporting": "Supporting policy", "contradicting": "Contradicting policy",
                    "context": "Context only - NOT supporting evidence"}[evidence["role"]]
            lines.append(f"    {role}:")
            for offset, text in enumerate(evidence["text"].splitlines()):
                lines.append(f"      L{evidence['line'] + offset}: {text}")
        lines.append("")
    if report["diagnostics"]:
        lines.append("ATTENTION")
        for diagnostic in report["diagnostics"]:
            location = diagnostic.get("source")
            label = f"  Policy L{location['line']}: " if location else "  "
            lines.extend(_wrapped(label, diagnostic["message"]))
            if "text" in diagnostic:
                lines.extend(_wrapped("    Passage: ", diagnostic["text"]))
        lines.append("")
    lines.append("Judged only against the supplied policy. Unverified wording stays NOT SUPPORTED.")
    return "\n".join(lines)
