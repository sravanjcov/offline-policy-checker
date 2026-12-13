"""Versioned local evidence retrieval. Search matches are never verification.

The caller must authenticate users and authorize their tenant/collection before
calling this module. Tenant strings are filters, not authentication credentials.
"""

from contextlib import closing
from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from .checker import _validate


@dataclass(frozen=True)
class Document:
    id: str
    version: str
    source: str
    text: str
    metadata: dict = field(default_factory=dict)
    related: tuple[str, ...] = ()


def _identifier(value, name):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
        raise ValueError(f"{name} must be a 1–128 character identifier")


def _chunks(text):
    """Line-aligned excerpts, with headings as metadata and no lost characters.

    Full parent documents are returned separately, including all exceptions.
    A single line over 2,000 characters is retained whole, up to the input limit.
    """
    headings = []
    offset = 0
    start = end = None
    start_line = end_line = None
    current_heading = ""
    for line_number, raw in enumerate(text.splitlines(keepends=True), 1):
        left, right = offset, offset + len(raw)
        offset = right
        content = raw.strip()
        heading = re.fullmatch(r"(#{1,6})\s+(.+)", content)
        if heading or not content or (start is not None and right - start > 2000):
            if start is not None:
                yield start, end, start_line, end_line, current_heading
                start = None
        if heading:
            level = len(heading[1])
            headings = [(depth, title) for depth, title in headings if depth < level]
            headings.append((level, heading[2]))
            continue
        if not content:
            continue
        if start is None:
            start = left + len(raw) - len(raw.lstrip())
            start_line = line_number
            current_heading = " / ".join(title for _, title in headings)
        end = right - (len(raw) - len(raw.rstrip()))
        end_line = line_number
    if start is not None:
        yield start, end, start_line, end_line, current_heading


SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    tenant TEXT NOT NULL, collection TEXT NOT NULL, id TEXT NOT NULL,
    version TEXT NOT NULL, source TEXT NOT NULL, content_hash TEXT NOT NULL,
    text TEXT NOT NULL, metadata TEXT NOT NULL DEFAULT '{}',
    related TEXT NOT NULL DEFAULT '[]', PRIMARY KEY (tenant, collection, id)
);
CREATE TABLE IF NOT EXISTS revisions (
    tenant TEXT NOT NULL, collection TEXT NOT NULL, id TEXT NOT NULL,
    version TEXT NOT NULL, source TEXT NOT NULL, content_hash TEXT NOT NULL,
    PRIMARY KEY (tenant, collection, id, version)
);
CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(
    tenant UNINDEXED, collection UNINDEXED, document_id UNINDEXED,
    start UNINDEXED, end UNINDEXED, line UNINDEXED, end_line UNINDEXED,
    heading, text, tokenize='porter unicode61'
);
"""

STOPWORDS = frozenset("a an the is are was were can could do does i we you my your our "
                      "what which how when where to for of in on at it be please tell me".split())


class EvidenceIndex:
    """Build once, query many times; each call uses its own SQLite connection.

    replace() atomically publishes a complete collection. Search sees either the
    prior snapshot or the replacement. No silent top-k context truncation: a
    search exceeding the parent-document budget returns no usable context.
    """

    def __init__(self, path):
        self.path = Path(path)

    def _connect(self, *, read_only=False):
        if read_only:
            connection = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        else:
            connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def replace(self, *, tenant, collection, documents):
        _identifier(tenant, "tenant")
        _identifier(collection, "collection")
        documents = list(documents)
        if not documents or len(documents) > 10_000:
            raise ValueError("a collection must contain 1–10,000 documents")
        ids = set()
        total = 0
        prepared = []
        for document in documents:
            if not isinstance(document, Document):
                raise TypeError("documents must contain Document objects")
            _validate(document.id, "document id")
            if not document.id.strip() or len(document.id) > 512:
                raise ValueError("document id must contain 1–512 characters")
            _identifier(document.version, "document version")
            _validate(document.text, "document text")
            _validate(document.source, "document source")
            if not document.text.strip() or not document.source.strip() or len(document.source) > 2048:
                raise ValueError("documents need nonempty text and a source of at most 2,048 characters")
            if document.id in ids:
                raise ValueError("duplicate document id in collection")
            ids.add(document.id)
            total += len(document.text)
            if total > 10_000_000:
                raise ValueError("collection exceeds 10,000,000 characters")
            if not isinstance(document.metadata, dict):
                raise ValueError("document metadata must be a mapping")
            chunks = list(_chunks(document.text))
            if document.metadata.get("format") == "okf":
                body_start = document.metadata.get("body_start", 0)
                if type(body_start) is not int or not 0 <= body_start <= len(document.text):
                    raise ValueError("OKF body_start must be an offset into the original document")
                chunks = [chunk for chunk in chunks if chunk[0] >= body_start and not all(
                    re.match(r"\s*\[\^[^]]+\]:", line) for line in document.text[chunk[0]:chunk[1]].splitlines()
                    if line.strip())]
            if not chunks:
                raise ValueError("document must contain policy content beyond Markdown headings")
            prepared.append((document, sha256(document.text.encode("utf-8")).hexdigest(), chunks))
        for document in documents:
            if not isinstance(document.metadata, dict):
                raise ValueError("document metadata must be a mapping")
            if not isinstance(document.related, (tuple, list)) or any(
                not isinstance(target, str) or target not in ids for target in document.related
            ):
                raise ValueError("related documents must exist in the same published collection")
            try:
                json.dumps(document.metadata, allow_nan=False)
            except (ValueError, TypeError, RecursionError) as error:
                raise ValueError("document metadata must be JSON-compatible") from error
        with closing(self._connect()) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(SCHEMA)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(documents)")}
            for name, default in (("metadata", "{}"), ("related", "[]")):
                if name not in columns:
                    connection.execute(f"ALTER TABLE documents ADD COLUMN {name} TEXT NOT NULL DEFAULT '{default}'")
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                # Version identity survives replacement and removal. Reusing
                # a published version with different bytes is rejected.
                for document, digest, _ in prepared:
                    old = connection.execute(
                        "SELECT content_hash, source FROM revisions WHERE tenant=? AND collection=? AND id=? AND version=?",
                        (tenant, collection, document.id, document.version)).fetchone()
                    if old and (
                        old["content_hash"] != digest or old["source"] != document.source
                    ):
                        raise ValueError("changed content/source requires a new document version")
                connection.execute("DELETE FROM passages WHERE tenant=? AND collection=?", (tenant, collection))
                connection.execute("DELETE FROM documents WHERE tenant=? AND collection=?", (tenant, collection))
                for document, digest, chunks in prepared:
                    connection.execute("INSERT OR IGNORE INTO revisions VALUES (?,?,?,?,?,?)",
                                       (tenant, collection, document.id, document.version, document.source, digest))
                    connection.execute("INSERT INTO documents (tenant, collection, id, version, source, content_hash, text, metadata, related) "
                                       "VALUES (?,?,?,?,?,?,?,?,?)",
                                       (tenant, collection, document.id, document.version,
                                        document.source, digest, document.text,
                                        json.dumps(document.metadata), json.dumps(document.related)))
                    connection.executemany("INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?)", [
                        (tenant, collection, document.id, start, end, line, end_line,
                         heading, document.text[start:end])
                        for start, end, line, end_line, heading in chunks
                    ])
        return {"documents": len(prepared), "passages": sum(len(chunks) for _, _, chunks in prepared)}

    def search(self, query, *, tenant, collection, limit=5, context_chars=100_000):
        _identifier(tenant, "tenant")
        _identifier(collection, "collection")
        _validate(query, "query")
        if len(query) > 2000:
            raise ValueError("query exceeds 2,000 characters")
        if type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError("limit must be an integer from 1 to 20")
        if type(context_chars) is not int or not 1 <= context_chars <= 500_000:
            raise ValueError("context_chars must be an integer from 1 to 500,000")
        terms = list(dict.fromkeys(term for term in re.findall(r"[^\W_]+", query.lower())
                                   if term not in STOPWORDS))
        if len(terms) > 64:
            raise ValueError("query exceeds 64 search terms")
        response = {"schema_version": "1.0", "status": "no_results", "matches": [],
                    "documents": [], "verification": "not_performed",
                    "selected_documents_complete": False, "sufficiency": "not_assessed"}
        if not terms:
            return response
        # Token quoting prevents user text from becoming FTS operators. All
        # authorization scope constraints apply before ORDER BY / LIMIT.
        expression = " OR ".join('"' + term + '"' for term in terms)
        with closing(self._connect(read_only=True)) as connection:
            with connection:
                connection.execute("BEGIN")
                rows = connection.execute("""
                    SELECT document_id, start, end, line, end_line, heading, text,
                           bm25(passages) AS score
                    FROM passages WHERE passages MATCH ? AND tenant=? AND collection=?
                    ORDER BY score, document_id, CAST(start AS INTEGER) LIMIT ?
                """, (expression, tenant, collection, limit)).fetchall()
                if not rows:
                    return response
                parents = {}
                pending = list(dict.fromkeys(row["document_id"] for row in rows))
                required = 0
                while pending:
                    doc_id = pending.pop()
                    if doc_id not in parents:
                        parents[doc_id] = dict(connection.execute(
                            "SELECT id, version, source, content_hash, text, metadata, related FROM documents "
                            "WHERE tenant=? AND collection=? AND id=?", (tenant, collection, doc_id)).fetchone())
                        parent = parents[doc_id]
                        parent["metadata"] = json.loads(parent["metadata"])
                        parent["related"] = json.loads(parent["related"])
                        required += len(parent["text"])
                        if required > context_chars:
                            response.update(status="context_budget_exceeded", minimum_required_context_chars=required)
                            return response
                        pending.extend(target for target in parent["related"] if target not in parents)
        for row in rows:
            parent = parents[row["document_id"]]
            start, end = int(row["start"]), int(row["end"])
            response["matches"].append({
                "document_id": parent["id"], "version": parent["version"], "source": parent["source"],
                "content_hash": parent["content_hash"], "heading": row["heading"],
                "text": row["text"], "location": {"start": start, "end": end,
                                                     "line": int(row["line"]), "end_line": int(row["end_line"])},
            })
        response.update(status="retrieved", documents=list(parents.values()), selected_documents_complete=True)
        return response
