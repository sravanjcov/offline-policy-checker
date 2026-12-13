"""Source-preserving sentence and conservative independent-clause splitting."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Span:
    text: str
    start: int
    end: int
    line: int
    end_line: int

    def location(self) -> dict:
        """Offsets use Python string indexes; end is exclusive, lines start at 1."""
        return {"start": self.start, "end": self.end,
                "line": self.line, "end_line": self.end_line}


CLAUSE_START = re.compile(
    r"^(?:we\b|(?:\w+\s+){0,4}(?:items|refunds|exchanges|replacements)\s+are\b|"
    r"(?:\w+\s+){1,5}(?:is|are)\b)", re.I
)
QUALIFIER = re.compile(r"\b(?:if|unless|except|provided|only|when|until)\b", re.I)
JOIN = re.compile(r",?\s+(?:and|but)\s+|;\s*", re.I)
SENTENCE_END = re.compile(r"(?<=[.!?])(?=\s|$)")
BULLET = re.compile(r"(?:[-*+] |\d+[.)] )\s*")


def _line_at(source: str, offset: int) -> int:
    # Match splitlines() for accepted line endings; count CRLF as one break.
    return (1 + sum(source.count(char, 0, offset) for char in ("\n", "\r", "\x85", "\u2028", "\u2029"))
            - source.count("\r\n", 0, offset))


def _span(source: str, start: int, end: int) -> Span:
    while start < end and source[start].isspace():
        start += 1
    while end > start and source[end - 1].isspace():
        end -= 1
    return Span(source[start:end], start, end, _line_at(source, start),
                _line_at(source, max(start, end - 1)))


def sentences(source: str) -> list[Span]:
    """Allow wrapped lines, but retain headings and unknown prose for validation.

    List markers delimit passages. Headings are *not* discarded: they may scope
    a rule (for example, 'International orders') and must cause abstention.
    """
    blocks = []
    start = end = None
    offset = 0
    for raw in source.splitlines(keepends=True):
        line_start, line_end = offset, offset + len(raw)
        offset = line_end
        if not raw.strip():
            if start is not None:
                blocks.append((start, end))
                start = end = None
            continue
        content_start = line_start + len(raw) - len(raw.lstrip())
        content = source[content_start:line_end].rstrip()
        bullet = BULLET.match(content)
        if bullet:
            content_start += bullet.end()
            content = source[content_start:line_end].rstrip()
        heading = content.startswith("#") or content.endswith(":")
        previous = source[start:end].rstrip() if start is not None else ""
        if start is not None and (bullet or heading or previous.endswith((".", "!", "?", ":"))
                                  or previous.startswith("#")
                                  or (CLAUSE_START.match(content) and not QUALIFIER.search(previous))):
            blocks.append((start, end))
            start = end = None
        if start is None:
            start = content_start
        end = line_end
    if start is not None:
        blocks.append((start, end))

    result = []
    for start, end in blocks:
        cursor = start
        for boundary in SENTENCE_END.finditer(source, start, end):
            span = _span(source, cursor, boundary.start())
            if span.text:
                result.append(span)
            cursor = boundary.end()
        span = _span(source, cursor, end)
        if span.text:
            result.append(span)
    return result


def claims(answer: str) -> list[Span]:
    result = []
    for sentence in sentences(answer):
        if QUALIFIER.search(sentence.text):
            result.append(sentence)
            continue
        start = sentence.start
        for join in JOIN.finditer(answer, sentence.start, sentence.end):
            if CLAUSE_START.match(answer[join.end():sentence.end]):
                result.append(_span(answer, start, join.start()))
                start = join.end()
        result.append(_span(answer, start, sentence.end))
    return result
