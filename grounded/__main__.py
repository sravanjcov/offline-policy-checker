"""Offline CLI. Verdicts are data; --strict optionally makes them an exit status."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys

from . import __version__, analyze
from .checker import MAX_INPUT_CHARS
from .presentation import render
from .retrieval import Document, EvidenceIndex


def _read(path: Path) -> str:
    # Bound reads before decoding, including four-byte UTF-8 characters and a BOM.
    byte_limit = MAX_INPUT_CHARS * 4 + 3
    with path.open("rb") as stream:
        data = stream.read(byte_limit + 1)
    if len(data) > byte_limit:
        raise ValueError(f"{path}: input exceeds the {MAX_INPUT_CHARS:,}-character limit")
    return data.decode("utf-8-sig")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="grounded", description="Offline Policy Checker: verify support claims against a local policy.")
    parser.add_argument("--version", action="version", version=f"Offline Policy Checker {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="Show the supported, unsupported, and mixed examples")
    file_check = commands.add_parser("check", help="Check UTF-8 reference and answer files")
    file_check.add_argument("--reference", required=True, type=Path, help="Local UTF-8 policy file")
    file_check.add_argument("--answer", required=True, type=Path, help="Local UTF-8 answer file")
    file_check.add_argument("--strict", action="store_true",
                            help="Exit 1 if any claim is unverified, or the input has no claims")
    index = commands.add_parser("index", help="Publish a collection of versioned policy documents")
    index.add_argument("--documents", required=True, type=Path, help="UTF-8 JSON list of id/version/source/text objects")
    okf_index = commands.add_parser("index-okf", help="Publish a linked Open Knowledge Format bundle")
    okf_index.add_argument("--bundle", required=True, type=Path)
    search = commands.add_parser("search", help="Retrieve source evidence; does not verify claims")
    search.add_argument("--query", required=True)
    search.add_argument("--limit", type=int, default=5)
    search.add_argument("--context-chars", type=int, default=100_000)
    for command in (index, okf_index, search):
        command.add_argument("--database", required=True, type=Path)
        command.add_argument("--tenant", required=True)
        command.add_argument("--collection", required=True)
    for command in (demo, file_check):
        command.add_argument("--json", action="store_true", help="Print JSON instead of a readable report")
        command.add_argument("--report", action="store_true",
                             help="Include policy diagnostics and summary in JSON (requires --json)")
    args = parser.parse_args(argv)
    if getattr(args, "report", False) and not args.json:
        parser.error("--report requires --json")
    try:
        if args.command in ("index", "index-okf", "search"):
            evidence_index = EvidenceIndex(args.database)
            if args.command == "index-okf":
                from .okf import load_bundle
                documents, diagnostics = load_bundle(args.bundle)
                output = evidence_index.replace(tenant=args.tenant, collection=args.collection, documents=documents)
                output["diagnostics"] = diagnostics
                exit_code = 0
            elif args.command == "index":
                # The CLI manifest is bounded like other input files. The
                # library supports larger collections without one giant JSON.
                data = json.loads(_read(args.documents))
                fields = {"id", "version", "source", "text"}
                if not isinstance(data, list) or any(not isinstance(item, dict) or not fields <= set(item)
                                                    or set(item) - fields - {"metadata", "related"}
                                                    or any(not isinstance(item[field], str) for field in fields)
                                                    for item in data):
                    raise ValueError("manifest must be a list of id/version/source/text objects")
                output = evidence_index.replace(tenant=args.tenant, collection=args.collection,
                                                documents=[Document(**item) for item in data])
                exit_code = 0
            else:
                from .okf import describe_context
                output = evidence_index.search(args.query, tenant=args.tenant, collection=args.collection,
                                               limit=args.limit, context_chars=args.context_chars)
                output = describe_context(output)
                exit_code = 0 if output["status"] == "retrieved" else 1
            print(json.dumps(output, indent=2, ensure_ascii=True))
            return exit_code
        if args.command == "demo":
            root = Path(__file__).resolve().parent.parent
            reference = _read(root / "policy.txt")
            examples = [(name, analyze(reference, _read(root / "examples" / filename)))
                        for name, filename in [("Supported", "supported.txt"),
                                               ("Unsupported", "unsupported.txt"), ("Mixed", "mixed.txt")]]
            if args.json:
                output = [{"example": name, **({"report": report} if args.report
                                               else {"claims": report["claims"]})}
                          for name, report in examples]
            else:
                output = "\n\n".join(render(report, f"Demo / {name}") for name, report in examples)
            exit_code = 0
        else:
            report = analyze(_read(args.reference), _read(args.answer))
            output = report if args.report else report["claims"]
            if not args.json:
                output = render(report)
            summary = report["summary"]
            passed = (summary["claims"] > 0 and summary["supported"] == summary["claims"]
                      and report["policy"]["fully_recognized"])
            exit_code = 1 if args.strict and not passed else 0
        print(json.dumps(output, indent=2, ensure_ascii=True) if args.json else output)
        return exit_code
    except (OSError, UnicodeError, ValueError, sqlite3.Error) as error:
        print(f"grounded: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
