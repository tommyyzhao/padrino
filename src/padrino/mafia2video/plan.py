"""Deterministic script plan: no LLM, no clock, no randomness.

The plan is the film's floor. Every public message is voiced (its first substantive sentence,
plus heat-ranked extra sentences inside a word budget), every Mafia message is voiced whole, a
spread of the models' own ``rationale_summary`` notes become the inner-thoughts diary, and the
narrator speaks only the few templated lines the mechanics need. A director may re-word
narration inside the policy but can never remove any of this (``validate.validate_script``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from padrino.mafia2video.schema import (
    QUOTE_JOIN,
    Beat,
    CastBeat,
    CastMember,
    ChatMessage,
    LineBeat,
    MafiaChatBeat,
    NightBeat,
    OutroBeat,
    Script,
    TitleBeat,
    VerdictBeat,
)
from padrino.mafia2video.skeleton import build_skeleton, chat_key
from padrino.mafia2video.source import EventRecord, GameRecord
from padrino.mafia2video.textutil import (
    SECRECY,
    chunk_message,
    first_substantive,
    heat,
    merge_spans,
    sentence_spans,
    words,
)

CHAT_CHUNK_WORDS = 80  # a Mafia message longer than this is voiced as consecutive clips
_PHASE = re.compile(r"^(DAY|NIGHT)_(\d+)")
# The cold open plays before the title: no outcome, no role claim, no hidden-role talk.
SPOILER = re.compile(
    r"\b(detective|doctor|mafia|claim\w*|investigat\w*|protect\w*|shield\w*|kill\w*|dead|die\w*|"
    r"eliminat\w*|won|win|wins|lose|lost|lynch\w*|guilty|hostile|innocent|town|confirm\w*)\b",
    re.I,
)


@dataclass(frozen=True)
class PlanConfig:
    extra_words: int = 300  # heat-ranked words added on top of the first-sentence floor
    window_cap: int = 70  # most words of one public message that are voiced
    max_thoughts: int = 24  # diary notes in the whole film
    thoughts_per_slot: int = 4  # at most this many notes per day or per night
    min_thoughts: int = 20  # validation floor for the diary
    cold_open: bool = True


def _day_night(phase: str) -> tuple[str, int] | None:
    m = _PHASE.match(phase)
    return (m.group(1), int(m.group(2))) if m else None


def _is_discussion(e: EventRecord) -> bool:
    return e.type == "PublicMessageSubmitted" and e.phase.startswith("DAY_")


# ---------------------------------------------------------------------------
# Public lines
# ---------------------------------------------------------------------------


def _floor_index(text: str) -> tuple[list[tuple[int, int]], int]:
    spans = sentence_spans(text)
    i = first_substantive(text, spans)
    return spans, (0 if i is None else i)


def select_public(
    record: GameRecord, cfg: PlanConfig, *, exclude: dict[int, set[int]] | None = None
) -> dict[int, str]:
    """seq -> voiced text for every public message (an exact, boundary-clean excerpt)."""
    exclude = exclude or {}
    msgs = [e for e in record.events if _is_discussion(e)]
    chosen: dict[int, set[int]] = {}
    spans: dict[int, list[tuple[int, int]]] = {}
    texts: dict[int, str] = {}
    for e in msgs:
        t = str(e.payload.get("text", "")).strip()
        texts[e.seq] = t
        sp, i = _floor_index(t)
        spans[e.seq] = sp
        chosen[e.seq] = {i} if sp else set()
    by_day: dict[int, list[EventRecord]] = {}
    for e in msgs:
        dn = _day_night(e.phase)
        by_day.setdefault(dn[1] if dn else 0, []).append(e)
    total = sum(len(v) for v in by_day.values()) or 1
    for evs in by_day.values():
        budget = cfg.extra_words * len(evs) // total
        cands: list[tuple[float, int, int]] = []
        for e in evs:
            if "VOTE" in e.phase or "NOMINATION" in e.phase:
                continue  # ballot-phase messages are one-line reasons: the floor is enough
            t = texts[e.seq]
            for i, (a, b) in enumerate(spans[e.seq]):
                s = t[a:b]
                if i in chosen[e.seq] or i in exclude.get(e.seq, set()) or words(s) < 6:
                    continue
                h = heat(s)
                if h >= 4:
                    cands.append((h, e.seq, i))
        cands.sort(key=lambda c: (-c[0], c[1], c[2]))
        for _, seq, i in cands:
            a, b = spans[seq][i]
            n = words(texts[seq][a:b])
            used = sum(words(texts[seq][x:y]) for x, y in (spans[seq][j] for j in chosen[seq]))
            if n > budget or used + n > cfg.window_cap:
                continue
            chosen[seq].add(i)
            budget -= n
    out: dict[int, str] = {}
    for e in msgs:
        t, sp = texts[e.seq], spans[e.seq]
        idx = sorted(chosen[e.seq])
        if not sp:
            if t:
                out[e.seq] = t
            continue
        parts = [t[a:b] for a, b in merge_spans(idx, sp)]
        out[e.seq] = QUOTE_JOIN.join(parts)
    return out


def pick_cold_open(record: GameRecord, cast: tuple[CastMember, ...]) -> tuple[int, str] | None:
    """A Day-1 sentence by a seat that survives the whole game: nothing it says can spoil the film.

    Never a claim, never an outcome word, never a sentence the body also voices as its floor.
    """
    survivors = {c.seat for c in cast if c.fate is None}
    best: tuple[float, int, str] | None = None
    for e in record.events:
        if not (_is_discussion(e) and e.phase.startswith("DAY_1_") and e.actor in survivors):
            continue
        t = str(e.payload.get("text", ""))
        sp, floor = _floor_index(t)
        for i, (a, b) in enumerate(sp):
            s = t[a:b]
            if i == floor or not 8 <= words(s) <= 26 or SPOILER.search(s):
                continue
            score = (2.0 if "?" in s else 0.0) + min(2.0, heat(s) / 3) - abs(words(s) - 16) / 16
            if best is None or score > best[0] + 1e-9:
                best = (score, e.seq, s)
    return None if best is None else (best[1], best[2])


# ---------------------------------------------------------------------------
# Thoughts
# ---------------------------------------------------------------------------


def _thought_score(
    seat: str, phase: str, text: str, cast: dict[str, CastMember], dying: dict[str, str]
) -> float:
    c = cast.get(seat)
    if c is None:
        return -1.0
    score = 1.0 + 2.0 * len(SECRECY.findall(text)) + min(2.0, heat(text) / 4)
    score += 2.5 if c.faction == "MAFIA" else 0.0  # the viewer knows: lies and plans are the drama
    if "VOTE" in phase:
        score += 2.0  # why this ballot
    if phase.startswith("NIGHT") and c.role in ("DOCTOR", "DETECTIVE"):
        score += 1.5
    if dying.get(seat) and phase.startswith(dying[seat]):
        score += 2.0  # the eliminated seat's last reasoning
    return score


def select_thoughts(
    record: GameRecord, cast: tuple[CastMember, ...], cfg: PlanConfig
) -> list[tuple[str, str]]:
    """(seat, phase) of the diary notes, deterministic: scored, spread across days and nights."""
    by_seat = {c.seat: c for c in cast}
    dying = {
        c.seat: f"{'NIGHT' if c.fate.cause == 'night_kill' else 'DAY'}_{c.fate.day}"
        for c in cast
        if c.fate is not None
    }
    cands = []
    for t in record.thoughts:
        if _day_night(t.phase) is None or len(t.text.strip()) < 15:
            continue
        cands.append((-_thought_score(t.seat, t.phase, t.text, by_seat, dying), t.seat, t.phase))
    cands.sort()
    slot: dict[str, int] = {}
    seats: dict[str, int] = {}
    out: list[tuple[str, str]] = []
    for neg, seat, phase in cands:
        key = phase.split("_")[0] + phase.split("_")[1]
        if neg >= 0 or slot.get(key, 0) >= cfg.thoughts_per_slot or seats.get(seat, 0) >= 7:
            continue
        slot[key] = slot.get(key, 0) + 1
        seats[seat] = seats.get(seat, 0) + 1
        out.append((seat, phase))
        if len(out) >= cfg.max_thoughts:
            break
    return out


# ---------------------------------------------------------------------------
# Templated narration (the only words the narrator is allowed)
# ---------------------------------------------------------------------------


def _verdict_line(winner: str, reason: str) -> str:
    if reason == "ALL_MAFIA_ELIMINATED":
        return "The Town wins. Every Mafia member is out."
    if reason == "PARITY_REACHED":
        return "The Mafia wins. They now match the Town in number."
    return f"Game over: {winner.title()} wins."


def _rules_line(cast: tuple[CastMember, ...]) -> str:
    roles = {c.role for c in cast}
    bits = ["each night the Mafia pick a victim"]
    if "DOCTOR" in roles:
        bits.append("the Doctor shields one player")
    if "DETECTIVE" in roles:
        bits.append("the Detective investigates one")
    return f"The rules: {', '.join(bits)}; each day the Town votes someone out."


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------


def _anchors(record: GameRecord) -> dict[str, float]:
    """Event seq at which each skeleton beat happens (title and cast sit before everything)."""
    out: dict[str, float] = {"title": -2, "cast": -1, "outro": float("inf")}
    seen_chat: set[str] = set()
    for e in record.events:
        ck = chat_key(e.phase)
        if ck and e.type == "PrivateMessageSubmitted" and ck not in seen_chat:
            seen_chat.add(ck)
            out[f"mafia-{ck.lower()}"] = e.seq
        dn = _day_night(e.phase)
        key = f"{dn[0]}_{dn[1]}".lower() if dn else ""
        if e.type == "DayVoteResolved":
            out[f"vote-{key}"] = e.seq
        elif e.type == "NightResolved":
            out[f"night-{key}"] = e.seq
        elif e.type == "PlayerEliminated":
            out[f"reveal-{str(e.payload.get('public_player_id')).lower()}"] = e.seq
        elif e.type == "NominationResolved":
            out[f"nomination-{key}"] = e.seq
        elif e.type == "TrialResolved":
            out[f"trial-{key}"] = e.seq
        elif e.type == "GameTerminated":
            out["verdict"] = e.seq
    return out


def build_plan(
    record: GameRecord, cast: tuple[CastMember, ...], cfg: PlanConfig | None = None
) -> Script:
    cfg = cfg or PlanConfig()
    skeleton = build_skeleton(record, cast)
    anchors = _anchors(record)
    events = {e.seq: e for e in record.events}

    cold = pick_cold_open(record, cast) if cfg.cold_open else None
    exclude: dict[int, set[int]] = {}
    if cold is not None:
        t = str(events[cold[0]].payload.get("text", ""))
        sp = sentence_spans(t)
        exclude[cold[0]] = {i for i, (a, b) in enumerate(sp) if t[a:b] == cold[1]}
    public = select_public(record, cfg, exclude=exclude)

    items: list[tuple[float, int, Beat]] = []  # (anchor, order within anchor, beat)
    for b in skeleton:
        a = anchors.get(b.id, 1e9)
        items.append((a, 5, _with_narration(b, record, cast)))
    seat_msg_seq: dict[tuple[str, str], float] = {}
    for e in record.events:
        if _is_discussion(e) and e.actor and e.seq in public:
            seat_msg_seq[(e.actor, e.phase)] = e.seq
            items.append(
                (
                    float(e.seq),
                    5,
                    LineBeat(
                        id=f"line-{e.seq}",
                        seat=e.actor,
                        channel="defense" if "DEFENSE" in e.phase else "public",
                        text=public[e.seq],
                        phase=e.phase,
                        seq=e.seq,
                    ),
                )
            )
    night_anchor = {
        f"{dn[0]}_{dn[1]}": a
        for k, a in anchors.items()
        if k.startswith("night-") and (dn := _day_night(k[6:].upper()))
    }
    close_anchor = {  # engine beat that closes each day phase: its thoughts sit just before it
        (prefix, f"{dn[0]}_{dn[1]}"): a
        for k, a in anchors.items()
        for prefix in ("vote", "nomination", "trial")
        if k.startswith(prefix + "-") and (dn := _day_night(k[len(prefix) + 1 :].upper()))
    }
    text_of = {(t.seat, t.phase): t.text.strip() for t in record.thoughts}
    for seat, phase in select_thoughts(record, cast, cfg):
        dn = _day_night(phase)
        assert dn is not None
        key = f"{dn[0]}_{dn[1]}"
        if (seat, phase) in seat_msg_seq:
            a = seat_msg_seq[(seat, phase)] - 0.5  # the note, then what they said aloud
        elif dn[0] == "NIGHT":
            a = night_anchor.get(key, 1e9) - 0.5  # after the Mafia chat, before the marks
        else:
            a = _phase_first(record, phase)
            for marker, prefix in (
                ("TRIAL", "trial"),
                ("NOMINATION", "nomination"),
                ("VOTE", "vote"),
            ):
                if marker in phase:
                    a = close_anchor.get((prefix, key), 1e9) - 0.5
                    break
        items.append(
            (
                a,
                int(seat[1:]) if seat[1:].isdigit() else 9,
                LineBeat(
                    id=f"thought-{seat.lower()}-{phase.lower()}",
                    seat=seat,
                    channel="thought",
                    text=text_of[(seat, phase)],
                    phase=phase,
                ),
            )
        )
    items.sort(key=lambda x: (x[0], x[1]))
    beats: list[Beat] = [b for _, _, b in items]
    if cold is not None:
        ev = events[cold[0]]
        teaser = LineBeat(
            id=f"cold-{ev.seq}",
            seat=str(ev.actor),
            channel="public",
            text=cold[1],
            phase=ev.phase,
            seq=ev.seq,
        )
        beats.insert(0, teaser)
    return Script(
        game=record.meta,
        title="PADRINO",
        cast=cast,
        beats=tuple(_chunk_chats(_credits(beats, record, cast))),
    )


def _phase_first(record: GameRecord, phase: str) -> float:
    return next((e.seq for e in record.events if e.phase == phase), 0) - 0.5


def _chunk_chats(beats: list[Beat]) -> list[Beat]:
    out: list[Beat] = []
    for b in beats:
        if isinstance(b, MafiaChatBeat):
            msgs = tuple(
                ChatMessage(seat=m.seat, text=chunk, seq=m.seq)
                for m in b.messages
                for chunk in chunk_message(m.text, CHAT_CHUNK_WORDS)
            )
            b = b.model_copy(update={"messages": msgs})
        out.append(b)
    return out


def _with_narration(b: Beat, record: GameRecord, cast: tuple[CastMember, ...]) -> Beat:
    if isinstance(b, TitleBeat):
        mafia = sum(1 for c in cast if c.faction == "MAFIA")
        return b.model_copy(
            update={
                "narration": (
                    f"{len(cast)} AI models sit down to a game of Mafia. {mafia} of them are killers.",
                    "Everything they say next, they said.",
                )
            }
        )
    if isinstance(b, CastBeat):
        return b.model_copy(update={"narration": (_rules_line(cast),)})
    if isinstance(b, NightBeat) and b.split:
        return b.model_copy(
            update={"narration": ("The Mafia named two different targets. Nobody was chosen.",)}
        )
    if isinstance(b, VerdictBeat):
        return b.model_copy(update={"narration": (_verdict_line(b.winner, b.reason),)})
    return b


def _credits(beats: list[Beat], record: GameRecord, cast: tuple[CastMember, ...]) -> list[Beat]:
    out: list[Beat] = []
    for b in beats:
        if isinstance(b, OutroBeat):
            roles = {"MAFIA_GOON": "Mafia", "DETECTIVE": "Detective", "DOCTOR": "Doctor"}
            b = b.model_copy(
                update={
                    "credits": (
                        "THE CAST",
                        *(
                            f"{c.name or c.model_name} · {c.model_name} ({c.lab}) as the "
                            f"{roles.get(c.role, c.role.title())}"
                            for c in cast
                        ),
                        "",
                        "Game engine · Padrino",
                        f"Game {record.meta.seed} · ruleset {record.meta.ruleset_id}",
                        "Voices · Google Gemini text-to-speech",
                        "Score · Google Lyria RealTime",
                        "Provider logos · LobeHub Icons (MIT)",
                    )
                }
            )
        out.append(b)
    return out


def spoken_words(script: Script) -> dict[str, int]:
    """Spoken word counts by channel, for budgeting."""
    n: dict[str, int] = {"narration": 0, "public": 0, "mafia": 0, "thought": 0}
    for b in script.beats:
        n["narration"] += sum(words(s) for s in b.narration)
        if isinstance(b, LineBeat):
            n["public" if b.channel in ("public", "defense") else b.channel] += words(b.text)
        if isinstance(b, MafiaChatBeat):
            n["mafia"] += sum(words(m.text) for m in b.messages)
    return n


__all__: list[str] = [
    "PlanConfig",
    "build_plan",
    "pick_cold_open",
    "select_public",
    "select_thoughts",
    "spoken_words",
]
