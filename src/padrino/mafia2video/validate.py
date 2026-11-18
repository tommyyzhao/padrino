"""Script policy, enforced in code (never only in a prompt).

``validate_script`` returns every violation as a string; an empty list means the script may be
voiced. It is the one gate for hand-edited scripts, deterministic plans and director rewrites.
"""

from __future__ import annotations

import re

from padrino.mafia2video.schema import (
    CastBeat,
    LineBeat,
    MafiaChatBeat,
    NarrationBeat,
    NightBeat,
    OutroBeat,
    Script,
    TitleBeat,
    VerdictBeat,
    VoteBeat,
)
from padrino.mafia2video.source import GameRecord
from padrino.mafia2video.textutil import check_excerpt, first_substantive, sentence_spans, words

NARRATION_WPS = 1.85  # measured narrator pace, words per second (r4: 344 words in 189.5 s)
NARRATION_CLIP_PAD_S = 0.35
MAX_NARRATION_S = 60.0
MAX_NARRATION_CLIPS = 8
MAX_NARRATION_WORDS = 100
MIN_THOUGHTS = 20
# Beats that may carry narration, and the mechanic that justifies it.
_ALLOWED = (TitleBeat, CastBeat, NightBeat, VoteBeat, VerdictBeat)
_ROLE_WORDS = re.compile(r"\b(detective|doctor|mafia|goon|villager|killer)s?\b", re.I)


def narration_seconds(script: Script) -> float:
    n = [s for b in script.beats for s in b.narration]
    return sum(words(s) / NARRATION_WPS + NARRATION_CLIP_PAD_S for s in n)


def _norm(s: str) -> str:
    return " ".join(s.split())


def validate_script(
    script: Script, record: GameRecord, *, min_thoughts: int = MIN_THOUGHTS
) -> list[str]:
    errors: list[str] = []
    beats = script.beats
    title_at = next((i for i, b in enumerate(beats) if isinstance(b, TitleBeat)), None)
    if title_at is None:
        return ["script has no title beat"]

    # -- narration policy ---------------------------------------------------------------
    narr = 0
    for b in beats:
        if isinstance(b, NarrationBeat):
            errors.append(f"{b.id}: narration tableaux are not allowed")
            continue
        if isinstance(b, CastBeat) and b.intros:
            errors.append("cast intros are not allowed (they leak roles and cost time)")
        if b.narration and not isinstance(b, _ALLOWED):
            errors.append(f"{b.id}: a {b.kind} beat may not carry narration")
        if isinstance(b, NightBeat) and b.narration and not (b.split or b.saved):
            errors.append(f"{b.id}: night narration only to explain a split or a save")
        if isinstance(b, VoteBeat) and b.narration and b.reason != "tie":
            errors.append(f"{b.id}: vote narration only to explain a tie")
        if isinstance(b, TitleBeat | CastBeat) and any(_ROLE_WORDS.search(s) for s in b.narration):
            pass  # the generic rules line names roles on purpose; it names no player
        narr += len(b.narration)
    if narr > MAX_NARRATION_CLIPS:
        errors.append(f"{narr} narration clips, limit {MAX_NARRATION_CLIPS}")
    n_words = sum(words(s) for b in beats for s in b.narration)
    if n_words > MAX_NARRATION_WORDS:
        errors.append(f"{n_words} narration words, limit {MAX_NARRATION_WORDS}")
    secs = narration_seconds(script)
    if secs > MAX_NARRATION_S:
        errors.append(f"narration is about {secs:.0f}s, limit {MAX_NARRATION_S:.0f}s")
    for b in beats:
        if isinstance(b, OutroBeat) and (b.facts or b.narration):
            errors.append("outro is credits only: no facts, no narration")

    # -- cold open ----------------------------------------------------------------------
    for b in beats[:title_at]:
        if not (isinstance(b, LineBeat) and b.channel == "public"):
            errors.append(f"{b.id}: before the title only public lines (the cold open)")

    # -- verbatim floor -----------------------------------------------------------------
    body = beats[title_at + 1 :]
    lines = {b.seq: b for b in body if isinstance(b, LineBeat) and b.seq is not None}
    for e in record.events:
        if e.type == "PublicMessageSubmitted" and e.phase.startswith("DAY_"):
            src = str(e.payload.get("text", "")).strip()
            if not src:
                continue
            ln = lines.get(e.seq)
            if ln is None:
                errors.append(f"public message seq {e.seq} ({e.actor}) is not voiced")
                continue
            why = check_excerpt(src, ln.text)
            if why:
                errors.append(f"{ln.id}: {why}")
                continue
            spans = sentence_spans(src)
            i = first_substantive(src, spans)
            if i is not None and src[spans[i][0] : spans[i][1]] not in ln.text:
                errors.append(f"{ln.id}: first substantive sentence missing")
    mafia = {b.id: b for b in body if isinstance(b, MafiaChatBeat)}
    said = [(m.seat, m.seq, m.text) for b in mafia.values() for m in b.messages]
    for e in record.events:
        if e.type == "PrivateMessageSubmitted" and e.phase.startswith("NIGHT_"):
            src = _norm(str(e.payload.get("text", "")))
            got = _norm(" ".join(t for s, q, t in said if q == e.seq))
            if got != src:
                errors.append(f"Mafia message seq {e.seq} is not voiced whole")
    for b in body:
        if isinstance(b, LineBeat) and b.channel == "thought":
            note = record.thought(b.seat, b.phase)
            if note is None or b.text not in note:
                errors.append(f"{b.id}: not a verbatim slice of {b.seat}'s note for {b.phase}")
    n_thoughts = sum(1 for b in body if isinstance(b, LineBeat) and b.channel == "thought")
    if n_thoughts < min_thoughts:
        errors.append(f"{n_thoughts} inner-thought beats, at least {min_thoughts} required")

    # -- order: lines in log order, engine beats where the engine put them ----------------------
    from padrino.mafia2video.plan import _anchors

    anchors = _anchors(record)
    last = -1.0
    for b in body:
        at = float(b.seq) if isinstance(b, LineBeat) and b.seq is not None else anchors.get(b.id)
        if at is None or at == float("inf"):
            continue
        if at < last:
            errors.append(f"{b.id}: event seq {at:g} plays after seq {last:g} (log order broken)")
        last = max(last, at)
    return errors
