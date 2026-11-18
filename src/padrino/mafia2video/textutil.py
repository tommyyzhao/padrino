"""Sentence spans, heat and excerpt checks. Pure; every excerpt is an exact slice of its source."""

from __future__ import annotations

import re

Span = tuple[int, int]

_BOUNDARY = re.compile(r"""[.!?]+["')\]]*\s+(?=["'(\[]?[A-Z0-9])|\n\s*\n""")
_PREAMBLE = re.compile(
    r"^(hi|hello|hey|good (morning|evening|afternoon)|thanks|thank you)\b"
    r"|^(P\d\d,?\s+)?(day|round|d\d|r\d)\b[^.!?]{0,24}[.!?]?$",
    re.I,
)
CLAIM = re.compile(
    r"\b(detective|doctor|protect\w*|shield\w*|investigat\w*|claim\w*|confirm\w*|mafia|town|"
    r"hostile|guilty|lynch\w*|kill\w*|vote\w*|alignment|flip\w*|tie|lying|liar|lie|contradict\w*|"
    r"suspicious|innocent|partner|scum|wagon|alibi)\b",
    re.I,
)
SECRECY = re.compile(
    r"\b(withhold\w*|hide|hiding|bluff\w*|my role|reveal\w*|set up|pre-blame|blend\w*|"
    r"low-profile|partner|cover|fake|pretend\w*|without revealing|don't claim|do not claim)\b",
    re.I,
)
_SEAT = re.compile(r"\bP0?\d\b|\bP\d{2}\b")
_SCORE = re.compile(r"\b\d\s?[-\u2013]\s?\d\b")
MIN_WORDS = 6  # a sentence shorter than this is not "substantive"


def words(s: str) -> int:
    return len(s.split())


def sentence_spans(text: str) -> list[Span]:
    """Half-open (start, end) of each sentence, whitespace trimmed; ``text[a:b]`` is verbatim."""
    spans: list[Span] = []
    start = 0
    for m in _BOUNDARY.finditer(text):
        end = m.start() + len(m.group(0).rstrip()) if m.group(0).strip() else m.start()
        spans.append((start, end))
        start = m.end()
    spans.append((start, len(text)))
    out: list[Span] = []
    for a, b in spans:
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if b > a:
            out.append((a, b))
    return out


def substantive(sentence: str) -> bool:
    return words(sentence) >= MIN_WORDS and not _PREAMBLE.search(sentence.strip())


def first_substantive(text: str, spans: list[Span] | None = None) -> int | None:
    """Index of the first substantive sentence; else the first one of >= 3 words; else None."""
    spans = sentence_spans(text) if spans is None else spans
    for i, (a, b) in enumerate(spans):
        if substantive(text[a:b]):
            return i
    for i, (a, b) in enumerate(spans):
        if words(text[a:b]) >= 3 and not _PREAMBLE.search(text[a:b].strip()):
            return i
    return None


def heat(sentence: str) -> float:
    """How much an argument turn matters: claims, named seats, tallies, questions."""
    claims = {m.group(0).lower() for m in CLAIM.finditer(sentence)}
    seats = len({m.group(0) for m in _SEAT.finditer(sentence)})
    score = 2.0 * min(3, len(claims)) + min(3, seats)
    score += 1.0 if _SCORE.search(sentence) else 0.0
    score += 1.0 if "?" in sentence else 0.0
    score += 2.0 if SECRECY.search(sentence) else 0.0
    return score - (2.0 if words(sentence) > 45 else 0.0)


def merge_spans(idx: list[int], spans: list[Span]) -> list[Span]:
    """Sentence indices -> source spans, fusing neighbours into one contiguous slice."""
    out: list[Span] = []
    prev = -2
    for i in sorted(set(idx)):
        a, b = spans[i]
        if i == prev + 1 and out:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
        prev = i
    return out


def check_excerpt(source: str, excerpt: str) -> str | None:
    """Reason an excerpt is not a clean quote of ``source``, or None.

    Each ``QUOTE_JOIN`` part must be an exact slice that starts and ends on sentence boundaries
    (so no subject-less fragment such as "does not read as a real investigator") and the whole
    excerpt must run at least MIN_WORDS words unless it is the entire message.
    """
    from padrino.mafia2video.schema import QUOTE_JOIN

    spans = sentence_spans(source)
    starts = {a for a, _ in spans}
    ends = {b for _, b in spans}
    whole = source.strip()
    pos, total = 0, 0
    for part in excerpt.split(QUOTE_JOIN):
        at = source.find(part, pos)
        if at < 0:
            return f"not an exact slice of its source: {part[:60]!r}"
        pos = at + len(part)
        if at not in starts or pos not in ends:
            return f"does not start and end on sentence boundaries: {part[:60]!r}"
        if words(part) < 3 and part != whole:
            return f"fragment of {words(part)} words: {part[:60]!r}"
        total += words(part)
    if total < MIN_WORDS and excerpt != whole:
        return f"too short to stand alone ({total} words): {excerpt[:60]!r}"
    return None


def chunk_message(text: str, cap: int = 80) -> list[str]:
    """Split a long message into <= ``cap``-word chunks at sentence boundaries, never mid-sentence.

    Chunks are exact slices; only whitespace between them is dropped.
    """
    spans = sentence_spans(text)
    if words(text) <= cap or len(spans) < 2:
        return [text.strip()]
    chunks: list[str] = []
    cur: list[Span] = []
    for sp in spans:
        if cur and words(text[cur[0][0] : sp[1]]) > cap:
            chunks.append(text[cur[0][0] : cur[-1][1]])
            cur = []
        cur.append(sp)
    if cur:
        chunks.append(text[cur[0][0] : cur[-1][1]])
    return chunks
