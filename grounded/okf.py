"""OKF concept ingestion and advisory lifecycle signals, without model calls.

This is a bounded consumer, not a complete spec validator or an attestation
executor. It never fetches external resources or runs code from a bundle.
"""

from dataclasses import replace
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
from urllib.parse import unquote, urlsplit

from .checker import MAX_INPUT_CHARS, _validate
from .retrieval import Document


def _timestamp(value):
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else None
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    if not isinstance(value, str):
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        value += "T00:00:00Z"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})", value):
        return None
    try:
        return datetime.fromisoformat(value.upper().replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def signals(metadata, *, now=None):
    """Trust is declared review history, never an authenticated identity proof."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must include a timezone")
    raw_stale = metadata.get("stale_after")
    stale_at = _timestamp(raw_stale)
    freshness = ("unspecified" if raw_stale is None or raw_stale == "" else
                 "malformed" if stale_at is None else "stale" if now >= stale_at else "fresh")
    generated = metadata.get("generated")
    generated_at = _timestamp(generated.get("at")) if isinstance(generated, dict) else None
    events = metadata.get("verified", [])
    if isinstance(events, dict):
        events = [events]
    actors = []
    for event in events if isinstance(events, list) else []:
        if not isinstance(event, dict) or not isinstance(event.get("by"), str) or not event["by"]:
            continue
        at = _timestamp(event.get("at"))
        if at and at <= now and (generated is None or generated_at and at >= generated_at):
            actors.append(event["by"])
    tier = "human-reviewed" if any(actor.startswith("human:") and len(actor) > 6 for actor in actors) else (
        "machine-confirmed" if actors else "unverified")
    return {"trust_tier": tier, "freshness": freshness, "status": metadata.get("status", "stable"),
            "attestation": "not_performed"}


def _json_value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    raise TypeError("unsupported frontmatter value")


def _frontmatter(text, yaml):
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        return None, text
    for index in range(1, len(lines)):
        if lines[index].rstrip("\r\n") == "---":
            try:
                metadata = yaml.load("".join(lines[1:index]))
                if not isinstance(metadata, dict):
                    raise ValueError("frontmatter must be a YAML mapping")
                # Normalize native dates for storage without modifying the file.
                metadata = json.loads(json.dumps(metadata, default=_json_value, allow_nan=False))
            except Exception as error:
                raise ValueError("invalid or unsupported YAML frontmatter") from error
            return metadata, "".join(lines[index + 1:])
    raise ValueError("unterminated YAML frontmatter")


def _target(concept_path, resource):
    if not isinstance(resource, str):
        return None
    uri = urlsplit(resource)
    if uri.scheme or uri.netloc or not uri.path or "\\" in uri.path:
        return None
    path = unquote(uri.path)
    if "\\" in path or "\x00" in path:
        return None
    target = posixpath.normpath(path.lstrip("/") if path.startswith("/") else
                               posixpath.join(posixpath.dirname(concept_path), path))
    if target == ".." or target.startswith("../") or not target.endswith(".md"):
        return None
    return target[:-3]


def load_bundle(root):
    """Read OKF files once for publication, preserving raw text and metadata.

    Links to available concepts are context dependencies for this application.
    Broken links are diagnostics. x-grounded-requires is a stricter application
    extension: publishing fails if a required exception/source is unavailable.
    """
    try:
        from ruamel.yaml import YAML
        from markdown_it import MarkdownIt
    except ImportError as error:
        raise ValueError("OKF ingestion requires: python -m pip install -r requirements-okf.txt") from error
    yaml = YAML(typ="safe", pure=True)
    yaml.version = (1, 2)
    yaml.allow_duplicate_keys = False
    markdown = MarkdownIt("commonmark")
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("bundle root must be a directory")
    concepts = {}
    diagnostics = []
    total = files = 0
    for folder, directories, names in os.walk(root, followlinks=False):
        directories[:] = sorted(name for name in directories
                                if not name.startswith(".") and not (Path(folder) / name).is_symlink())
        for name in sorted(names):
            if name.startswith(".") or not name.endswith(".md"):
                continue
            files += 1
            if files > 20_000:
                raise ValueError("bundle exceeds 20,000 Markdown files")
            path = Path(folder) / name
            if not path.resolve().is_relative_to(root):
                diagnostics.append({"code": "external_symlink_skipped", "path": path.relative_to(root).as_posix()})
                continue
            relative = path.relative_to(root).as_posix()
            with path.open("rb") as stream:
                data = stream.read(MAX_INPUT_CHARS * 4 + 1)
            if len(data) > MAX_INPUT_CHARS * 4:
                raise ValueError(f"{relative}: file exceeds input limit")
            text = data.decode("utf-8")
            _validate(text, relative)
            total += len(text)
            if total > 10_000_000:
                raise ValueError("bundle exceeds 10,000,000 characters")
            metadata, body = _frontmatter(text, yaml)
            if name in ("index.md", "log.md"):
                continue
            if not metadata or not isinstance(metadata.get("type"), str) or not metadata["type"].strip():
                diagnostics.append({"code": "nonconcept_skipped", "path": relative})
                continue
            targets = []
            for token in markdown.parse(body):
                for child in token.children or []:
                    if child.type == "link_open":
                        targets.append(child.attrGet("href"))
            targets.extend(metadata.get(key) for key in ("resource", "computation", "superseded_by"))
            sources = metadata.get("sources", [])
            if isinstance(sources, list):
                targets.extend(source.get("resource") for source in sources if isinstance(source, dict))
            for key in ("executor", "attester"):
                value = metadata.get(key)
                if isinstance(value, dict):
                    targets.append(value.get("resource"))
            required = metadata.get("x-grounded-requires", [])
            if not isinstance(required, list) or any(not isinstance(value, str) for value in required):
                raise ValueError(f"{relative}: x-grounded-requires must be a list of paths")
            digest = sha256(text.encode("utf-8")).hexdigest()
            concepts[relative[:-3]] = (Document(relative[:-3], digest, "okf:/" + relative, text,
                                               {"format": "okf", "frontmatter": metadata,
                                                "body_start": len(text) - len(body)}), targets, required)
    if not concepts:
        raise ValueError("bundle contains no concepts")
    documents = []
    for concept_id, (document, targets, required) in concepts.items():
        related = set()
        for resource in targets + required:
            target = _target(concept_id + ".md", resource)
            if target in concepts:
                related.add(target)
            elif resource in required:
                raise ValueError(f"{concept_id}: required concept is missing or external: {resource}")
            elif target:
                diagnostics.append({"code": "unresolved_concept_link", "concept": concept_id, "target": target})
        documents.append(replace(document, related=tuple(sorted(related))))
    return documents, diagnostics


def describe_context(report, *, now=None):
    """Add time-sensitive signals to retrieved OKF documents without endorsing them."""
    for document in report["documents"]:
        metadata = document.get("metadata", {})
        if metadata.get("format") == "okf" and isinstance(metadata.get("frontmatter"), dict):
            document["knowledge_signals"] = signals(metadata["frontmatter"], now=now)
    return report
