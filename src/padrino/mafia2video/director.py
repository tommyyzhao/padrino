"""Director: an LLM writes the edit (narration + which verbatim lines to show).

The model only *selects and annotates*. Mechanical beats come from the skeleton,
every quote is checked to be an exact substring of the game log, and ordering is
checked against event sequence numbers. Invalid output is sent back for repair.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from padrino.core.agents.contract import extract_json_object
from padrino.mafia2video.schema import (
    QUOTE_JOIN,
    Beat,
    CastBeat,
    CastMember,
    LineBeat,
    NarrationBeat,
    NightBeat,
    OutroBeat,
    PhaseBeat,
    RevealBeat,
    Script,
    TitleBeat,
    VerdictBeat,
    VoteBeat,
)
from padrino.mafia2video.skeleton import build_skeleton, describe, phase_key
from padrino.mafia2video.source import GameRecord

Complete = Callable[[str, str], Awaitable[str]]  # (system, user) -> reply text

DEFAULT_DIRECTOR_MODEL = "cc/claude-opus-5-5"
MAX_SPEECH_WORDS = 700
MAX_REPAIRS = 2
SCENES = ("city", "table", "night", "board", "newspaper")
ROLE_NAMES = {
    "MAFIA_GOON": "Mafia",
    "DETECTIVE": "Detective",
    "DOCTOR": "Doctor",
    "VILLAGER": "Villager",
}

SYSTEM = """\
You are the writer-editor of a short documentary in 1940s film-noir style: a hard-boiled \
narrator (think Double Indemnity voice-over crossed with a modern true-crime doc) tells the \
true story of one game of Mafia played by seven AI language models. You receive the complete \
game log. You return an edit decision list (EDL) as JSON.

Hard rules:
- Never invent facts. Everything the narrator says must be true of the log. Do not guess at \
what a model "felt"; you may quote its own inner notes (rationale summaries) as such.
- Player lines are shown on screen and spoken by that model's voice, verbatim. You choose \
excerpts: each excerpt is an EXACT contiguous substring of the source message (copy-paste, \
same punctuation). Several excerpts of one message are joined with an ellipsis.
- Refer to players by model name (e.g. "Grok 4.7", "Claude Opus") and sometimes by seat.
- Narration lines are short spoken sentences (max ~22 words each), vivid, wry, concrete. \
Explain the rules of Mafia briefly for a general audience early on.
- Mechanical beats (phase cards, votes, nights, reveals, verdict) are drawn by the engine; you \
place them and may add narration over them, but you cannot change them.
- The audience may learn hidden roles before the players do (dramatic irony is encouraged).
- Visual variety: use 2-4 "narration" items with a scene (for example a rainy city \
establishing shot after the cast, a newspaper headline at a turning point, an evidence-board \
recap before the final vote).
- Every seat should get at least one on-screen line or inner note.
- Pacing: the finished film should run about 6-7 minutes. Keep total spoken words (narration \
plus excerpts) under {max_words}. Use roughly 12-20 player lines, the best ones.
"""

FORMAT = """\
Return ONLY a JSON object:
{
  "title": "episode title, noir, max 5 words",
  "subtitle": "one-line tagline",
  "cast_intros": {"P01": "narrator line introducing this seat, max 14 words", ...every seat},
  "edl": [ items in film order ]
}
EDL item kinds:
  {"kind":"beat","id":"<skeleton id>","narration":["..."],"mood":null}
  {"kind":"line","seq":<event seq>,"excerpts":["exact substring", ...],"narration":["optional lead-in"],"emotion":"optional delivery hint"}
  {"kind":"thought","seat":"P06","phase":"<exact phase id>","excerpts":["exact substring of that inner note"],"narration":[]}
  {"kind":"narration","scene":"city|table|night|board|newspaper","caption":"on-screen text (headline for newspaper)","narration":["..."]}
Rules for the EDL:
- Every skeleton id appears exactly once, in the given order.
- Items before the "title" beat are a cold open (a teaser) and may use any line.
- After the title, each line/thought must sit between the skeleton beats that bracket its \
event sequence (lines stay inside their own day or night).
- "mood" (optional) overrides the music: overture, lineup, day, backroom, night, tension, \
sting, triumph, doom, outro.
"""


class DirectorError(Exception):
    pass


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------


def _role(role: str) -> str:
    return ROLE_NAMES.get(role, role.title())


def build_prompt(record: GameRecord, cast: Sequence[CastMember], skeleton: Sequence[Beat]) -> str:
    lines = ["## Cast (hidden roles shown to you, not to the players)"]
    for c in cast:
        fate = "survived" if c.fate is None else f"{c.fate.cause} on {c.fate.phase}"
        lines.append(
            f"- {c.seat}: {c.model_name} ({c.lab}) | role {_role(c.role)} ({c.faction}) | {fate}"
        )
    lines += ["", "## Skeleton beats (ids, in order)"]
    lines += [f"- {b.id}: {describe(b, tuple(cast))}" for b in skeleton]
    lines += ["", "## Game log (seq | phase | speaker | channel: text)"]
    for e in record.events:
        if e.type == "PublicMessageSubmitted":
            lines.append(f"{e.seq} | {e.phase} | {e.actor} | public: {e.payload.get('text', '')}")
        elif e.type == "PrivateMessageSubmitted":
            lines.append(
                f"{e.seq} | {e.phase} | {e.actor} | MAFIA PRIVATE: {e.payload.get('text', '')}"
            )
        elif e.type in ("DayVoteResolved", "NightResolved", "PlayerEliminated", "GameTerminated"):
            lines.append(f"{e.seq} | {e.phase} | engine | {e.type}: {json.dumps(e.payload)}")
    lines += ["", "## Inner notes (each model's own rationale summary per phase)"]
    lines += [f"- {t.seat} | {t.phase}: {t.text}" for t in record.thoughts]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

_ELLIPSIS = re.compile(r"^(\.\.\.|…)\s*|\s*(\.\.\.|…)$")
_FOLD = str.maketrans(  # typographic quotes, dashes, ellipsis -> ASCII
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2014": "-",
        "\u2013": "-",
        "\u2026": "...",
    }
)


def _norm_map(s: str) -> tuple[str, list[int]]:
    """Fold quotes/dashes/whitespace; return folded text and index map to the original."""
    out: list[str] = []
    idx: list[int] = []
    prev_space = False
    for i, ch in enumerate(unicodedata.normalize("NFC", s)):
        ch = ch.translate(_FOLD)
        if ch.isspace():
            if prev_space:
                continue
            ch, prev_space = " ", True
        else:
            prev_space = False
        for c in ch:
            out.append(c.lower())
            idx.append(i)
    return "".join(out), idx


def locate(excerpt: str, source: str) -> str | None:
    """Return the exact source substring matching ``excerpt`` (tolerant of typography)."""
    excerpt = _ELLIPSIS.sub("", excerpt).strip()
    if not excerpt:
        return None
    if excerpt in source:
        return excerpt
    ns, idx = _norm_map(source)
    ne, _ = _norm_map(excerpt)
    pos = ns.find(ne)
    if pos < 0:
        return None
    return source[idx[pos] : idx[pos + len(ne) - 1] + 1]


def _anchor(beat: Beat, record: GameRecord) -> float:
    ev = record.events
    if isinstance(beat, TitleBeat | CastBeat):
        return -1
    if isinstance(beat, OutroBeat):
        return float("inf")
    if isinstance(beat, PhaseBeat):
        return next(e.seq for e in ev if phase_key(e.phase) == beat.phase)
    if isinstance(beat, VoteBeat):
        return next(
            e.seq for e in ev if e.type == "DayVoteResolved" and phase_key(e.phase) == beat.phase
        )
    if isinstance(beat, NightBeat):
        return next(
            e.seq for e in ev if e.type == "NightResolved" and phase_key(e.phase) == beat.phase
        )
    if isinstance(beat, RevealBeat):
        return next(
            e.seq
            for e in ev
            if e.type == "PlayerEliminated" and e.payload.get("public_player_id") == beat.seat
        )
    if isinstance(beat, VerdictBeat):
        return next((e.seq for e in ev if e.type == "GameTerminated"), ev[-1].seq)
    return -1


def _excerpts(item: dict[str, Any], source: str, where: str, errors: list[str]) -> str | None:
    found: list[str] = []
    for x in item.get("excerpts") or []:
        hit = locate(str(x), source)
        if hit is None:
            errors.append(f"{where}: excerpt not found verbatim: {str(x)[:80]!r}")
            return None
        found.append(hit)
    if not found:
        errors.append(f"{where}: no excerpts")
        return None
    return QUOTE_JOIN.join(found)


def _strs(v: Any) -> tuple[str, ...]:
    return tuple(str(s).strip() for s in (v or []) if str(s).strip())


def assemble(
    reply: dict[str, Any],
    record: GameRecord,
    cast: tuple[CastMember, ...],
    skeleton: Sequence[Beat],
    *,
    max_words: int = MAX_SPEECH_WORDS,
) -> tuple[Script | None, list[str]]:
    """Validate a director reply and turn it into a Script; return (script, errors)."""
    errors: list[str] = []
    by_id = {b.id: b for b in skeleton}
    seats = {c.seat for c in cast}
    events = {e.seq: e for e in record.events}
    phase_start: dict[str, int] = {}
    for e in record.events:
        phase_start.setdefault(e.phase, e.seq)

    items = reply.get("edl")
    if not isinstance(items, list):
        return None, ["'edl' must be a list"]
    ids = [str(i.get("id")) for i in items if isinstance(i, dict) and i.get("kind") == "beat"]
    if ids != [b.id for b in skeleton]:
        missing = [b.id for b in skeleton if b.id not in ids]
        errors.append(f"skeleton ids must appear once each in order; missing={missing}")

    beats: list[Beat] = []
    anchors: list[float | None] = []
    used: dict[str, int] = {}
    seen_title = False
    for n, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"edl[{n}] is not an object")
            continue
        kind, narr, mood = item.get("kind"), _strs(item.get("narration")), item.get("mood") or None
        extra: dict[str, Any] = {"narration": narr, "mood": mood}
        where = f"edl[{n}] ({kind})"
        if kind == "beat":
            b = by_id.get(str(item.get("id")))
            if b is None:
                errors.append(f"{where}: unknown skeleton id {item.get('id')!r}")
                continue
            if isinstance(b, TitleBeat):
                seen_title = True
                extra |= {
                    "title": str(reply.get("title") or b.title),
                    "subtitle": str(reply.get("subtitle") or b.subtitle),
                }
            if isinstance(b, CastBeat):
                intros = reply.get("cast_intros") or {}
                extra["intros"] = tuple(str(intros.get(c.seat, "")) for c in cast)
            beats.append(b.model_copy(update=extra))
            anchors.append(_anchor(b, record))
        elif kind == "line":
            seq = item.get("seq")
            ev = events.get(seq) if isinstance(seq, int) else None
            if ev is None or ev.type not in ("PublicMessageSubmitted", "PrivateMessageSubmitted"):
                errors.append(f"{where}: seq {seq!r} is not a chat message")
                continue
            e, seq = ev, ev.seq
            text = _excerpts(item, str(e.payload.get("text", "")), where, errors)
            if text is None or e.actor not in seats:
                continue
            bid = f"line-{seq}"
            used[bid] = used.get(bid, 0) + 1
            beats.append(
                LineBeat(
                    id=bid if used[bid] == 1 else f"{bid}-{used[bid]}",
                    seat=e.actor,
                    channel="public" if e.type == "PublicMessageSubmitted" else "mafia",
                    text=text,
                    phase=e.phase,
                    seq=seq,
                    emotion=str(item.get("emotion") or ""),
                    **extra,
                )
            )
            anchors.append(None if not seen_title else float(seq))
        elif kind == "thought":
            seat, phase = str(item.get("seat")), str(item.get("phase"))
            note = record.thought(seat, phase)
            if note is None:
                errors.append(f"{where}: no inner note for {seat} in {phase}")
                continue
            text = _excerpts(item, note, where, errors)
            if text is None:
                continue
            bid = f"thought-{seat.lower()}-{phase.lower()}"
            beats.append(
                LineBeat(id=bid, seat=seat, channel="thought", text=text, phase=phase, **extra)
            )
            anchors.append(None if not seen_title else float(phase_start.get(phase, 0)))
        elif kind == "narration":
            scene = item.get("scene")
            if scene not in SCENES or not narr:
                errors.append(f"{where}: needs scene in {SCENES} and narration")
                continue
            beats.append(
                NarrationBeat(
                    id=f"narr-{n}", scene=scene, caption=str(item.get("caption") or ""), **extra
                )
            )
            anchors.append(None)
        else:
            errors.append(f"{where}: unknown kind")

    # Lines must sit between the skeleton beats that bracket them.
    sk = [
        (i, a)
        for i, (b, a) in enumerate(zip(beats, anchors, strict=True))
        if b.id in by_id and a is not None
    ]
    for i, (b, a) in enumerate(zip(beats, anchors, strict=True)):
        if a is None or b.id in by_id:
            continue
        prev = max((x for j, x in sk if j < i), default=-1)
        nxt = min((x for j, x in sk if j > i), default=float("inf"))
        if not prev <= a <= nxt:
            errors.append(f"{b.id}: event seq {a:g} placed outside its beats ({prev:g}..{nxt:g})")

    words = sum(len(s.split()) for b in beats for s in (*b.narration, getattr(b, "text", "")))
    words += sum(len(s.split()) for b in beats if isinstance(b, CastBeat) for s in b.intros)
    if words > max_words:
        errors.append(f"too long: {words} spoken words, limit {max_words}; cut {words - max_words}")
    if errors:
        return None, errors
    title = next((b.title for b in beats if isinstance(b, TitleBeat)), "PADRINO")
    beats = [_fill_outro(b, record, cast) if isinstance(b, OutroBeat) else b for b in beats]
    return Script(game=record.meta, title=title, cast=cast, beats=tuple(beats)), []


def _fill_outro(beat: OutroBeat, record: GameRecord, cast: tuple[CastMember, ...]) -> OutroBeat:
    ev = record.events

    def count(t: str) -> int:
        return sum(1 for e in ev if e.type == t)

    saves = sum(
        1
        for e in ev
        if e.type == "NightResolved"
        and e.payload.get("mafia_kill_target")
        and e.payload.get("mafia_kill_target") == e.payload.get("protected")
    )
    hits = sum(
        1
        for e in ev
        if e.type == "DetectiveResultDelivered" and e.payload.get("finding") == "MAFIA"
    )
    facts = (
        f"{count('PublicMessageSubmitted')} public messages · {count('PrivateMessageSubmitted')} Mafia whispers",
        f"{count('VoteSubmitted')} ballots over {record.meta.days} days",
        f"{saves} Doctor saves · {count('DetectiveResultDelivered')} investigations, {hits} found Mafia",
        f"Every line spoken by a player is verbatim from the game log ({len(ev)} hash-chained events)",
    )
    credits = (
        "THE CAST",
        *(f"{c.seat} · {c.model_name} ({c.lab}) as the {_role(c.role)}" for c in cast),
        "",
        "Game engine · Padrino",
        f"Game {record.meta.seed} · ruleset {record.meta.ruleset_id}",
        "Voices · Google Gemini text-to-speech",
        "Score · Google Lyria RealTime",
        "Provider logos · LobeHub Icons (MIT)",
    )
    return beat.model_copy(
        update={"facts": beat.facts or facts, "credits": beat.credits or credits}
    )


# ---------------------------------------------------------------------------
# Fact check (a second pass, ideally by a different model)
# ---------------------------------------------------------------------------

FACTCHECK_SYSTEM = """\
You are a meticulous fact-checker for a documentary about one game of Mafia played by AI \
models. You get the full game log and the narrator's script. Flag every narrator sentence \
that is false, unsupported by the log, or misleading (wrong seat, wrong model, wrong vote, \
wrong night, claims about motives not stated in the log). Cast intros count as narration. \
Style and opinion are fine; only check facts. Return ONLY JSON: \
{"problems": [{"beat": "<beat id>", "sentence": "...", "why": "...", "fix": "..."}]} \
with an empty list when everything checks out."""


def narration_for_review(script: Script) -> str:
    lines: list[str] = []
    for b in script.beats:
        if isinstance(b, LineBeat):
            lines.append(f"[{b.id}] (on screen, {b.seat} {b.channel}: {b.text})")
        for n in b.narration:
            lines.append(f"[{b.id}] NARRATOR: {n}")
        if isinstance(b, CastBeat):
            lines += [f"[cast] NARRATOR: {i}" for i in b.intros]
    return "\n".join(lines)


async def factcheck(record: GameRecord, script: Script, complete: Complete) -> list[str]:
    skeleton = build_skeleton(record, script.cast)
    user = (
        build_prompt(record, script.cast, skeleton)
        + "\n\n## Script to check\n"
        + narration_for_review(script)
    )
    raw = extract_json_object(await complete(FACTCHECK_SYSTEM, user))
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return []
    problems = data.get("problems") if isinstance(data, dict) else None
    return [
        f"fact-check [{p.get('beat')}]: {p.get('sentence')!r} -- {p.get('why')} Fix: {p.get('fix')}"
        for p in problems or []
        if isinstance(p, dict)
    ]


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def gateway_complete(
    model: str, *, base_url: str, api_key: str, max_tokens: int = 24000
) -> Complete:
    import litellm

    from padrino.showcase import GATEWAY_HEADERS

    async def complete(system: str, user: str) -> str:
        resp = await litellm.acompletion(
            model="openai/" + model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            max_tokens=max_tokens,
            timeout=900,
            api_base=base_url,
            api_key=api_key,
            extra_headers=GATEWAY_HEADERS,
        )
        return str(resp.choices[0].message.content or "")

    return complete


async def direct(
    record: GameRecord,
    cast: tuple[CastMember, ...],
    complete: Complete,
    *,
    checker: Complete | None = None,
    notes: str = "",
    max_words: int = MAX_SPEECH_WORDS,
    log: Callable[[str], None] = lambda _: None,
) -> tuple[Script, list[dict[str, Any]]]:
    """Write, validate and fact-check the script with repair rounds.

    Returns the script and the transcript of every exchange (for the archive).
    """
    skeleton = build_skeleton(record, cast)
    system = SYSTEM.replace("{max_words}", str(max_words))
    user = build_prompt(record, cast, skeleton) + "\n\n" + FORMAT
    if notes:
        user += "\n\n## Editor's notes\n" + notes
    transcript: list[dict[str, Any]] = []
    messages = user
    for attempt in range(MAX_REPAIRS + 1):
        reply_text = await complete(system, messages)
        transcript.append({"attempt": attempt, "prompt": messages, "reply": reply_text})
        raw = extract_json_object(reply_text)
        try:
            reply = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            reply = None
        if not isinstance(reply, dict):
            errors = ["reply was not a JSON object"]
        else:
            script, errors = assemble(reply, record, cast, skeleton, max_words=max_words)
            if script is not None and checker is not None and attempt < MAX_REPAIRS:
                errors = await factcheck(record, script, checker)
                transcript.append({"attempt": attempt, "factcheck": errors})
            if script is not None and not errors:
                return script, transcript
        log(f"director attempt {attempt}: {len(errors)} problems")
        messages = (
            user
            + "\n\n## Your previous reply\n"
            + reply_text
            + "\n\n## Problems to fix (return the full corrected JSON)\n"
            + "\n".join(f"- {e}" for e in errors[:40])
        )
    raise DirectorError("director output still invalid after repairs: " + "; ".join(errors[:5]))
