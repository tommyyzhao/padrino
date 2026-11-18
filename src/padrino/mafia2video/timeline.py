"""Lay a Script out in time once clip durations are known.

``plan_clips`` lists every utterance to synthesize; ``layout`` places beats,
clips and marks on one clock. Pure: durations and envelopes come in as data.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from padrino.mafia2video.rules import reveals_roles
from padrino.mafia2video.schema import (
    NARRATOR,
    Beat,
    BoardState,
    CastBeat,
    CastMember,
    Clip,
    ClipSpec,
    DeadSeat,
    LineBeat,
    MafiaChatBeat,
    Mark,
    Mood,
    NarrationBeat,
    NightBeat,
    NominationBeat,
    OutroBeat,
    PhaseBeat,
    RevealBeat,
    Script,
    TimedBeat,
    Timeline,
    TitleBeat,
    TrialBeat,
    VerdictBeat,
    VoteBeat,
)

FPS = 30
WIDTH, HEIGHT = 1920, 1080
GAP = 0.35  # between consecutive clips
LEAD_GAP = 0.55  # narration lead-in -> player quote
TAIL = 0.7  # hold after the last clip of a beat
LINE_TAIL = 0.45  # hold after a debate line: the debate is the film, keep it moving

CHANNEL_STYLE = {
    "public": "",
    "mafia": "hushed, conspiratorial, low voice in a back room",
    "thought": "quiet inner monologue, close and private",
    "defense": "tense, on the spot, defending themselves before the table",
}
_NUM = ("ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN")
_PHASE_RE = re.compile(r"^(DAY|NIGHT)_(\d+)_?(.*)$")
_SHORTHAND = (  # game-log shorthand -> how a person would say it (screen text stays verbatim)
    (re.compile(r"\bR(\d)\b"), r"round \1"),
    (re.compile(r"\bN(\d)\b"), r"night \1"),
    (re.compile(r"\bD(\d)\b"), r"day \1"),
)


_SEAT = re.compile(r"\bP0?(\d)\b|\bP(\d{2})\b")
_SEAT_WORD = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


def spoken_names(cast: Sequence[CastMember]) -> dict[str, str]:
    """seat -> how the voices say it: the reporting name, else the model name, else "player N"."""
    base = {c.seat: (c.name or c.model_name) for c in cast}
    counts: dict[str, int] = {}
    for n in base.values():
        counts[n] = counts.get(n, 0) + 1
    return {
        c.seat: base[c.seat] if counts[base[c.seat]] == 1 else f"player {c.seat_index + 1}"
        for c in cast
    }


def speakable(text: str, names: Mapping[str, str] | None = None) -> str:
    """Spoken form of log text. On-screen text stays verbatim; only the voice changes.

    Log shorthand (``R3``, ``N2``, ``D1``) is expanded. When ``names`` is given, seat ids
    (``P04``) become the seat's reporting name so the audience hears the name on the card.
    """
    for pattern, spoken in _SHORTHAND:
        text = pattern.sub(spoken, text)
    if names:

        def seat(m: re.Match[str]) -> str:
            sid = f"P{int(m.group(1) or m.group(2)):02d}"
            return names.get(sid, m.group(0))

        text = _SEAT.sub(seat, text)
    return text


WPS = {"narration": 1.85, "public": 2.42, "mafia": 1.69, "thought": 2.13}  # measured on r4 clips


def estimate_durations(specs: Sequence[ClipSpec]) -> dict[str, float]:
    """Seconds per clip from word counts, for planning a film before any voice is paid for."""
    return {
        s.id: round(max(1.0, len(speakable(s.text).split()) / WPS[s.channel] + 0.35), 3)
        for s in specs
    }


def plan_clips(script: Script, *, narrator_voice: str, narrator_style: str) -> list[ClipSpec]:
    cast = {c.seat: c for c in script.cast}
    names = spoken_names(script.cast)
    specs: list[ClipSpec] = []

    def narr(beat_id: str, i: int, text: str) -> ClipSpec:
        return ClipSpec(
            id=f"{beat_id}.n{i}",
            beat_id=beat_id,
            speaker=NARRATOR,
            channel="narration",
            text=text,
            voice=narrator_voice,
            style=narrator_style,
        )

    for b in script.beats:
        specs += [narr(b.id, i, t) for i, t in enumerate(b.narration)]
        if isinstance(b, CastBeat):
            specs += [
                narr(b.id, 100 + i, t).model_copy(update={"id": f"{b.id}.i{i}"})
                for i, t in enumerate(b.intros)
                if t.strip()
            ]
        if isinstance(b, LineBeat):
            c = cast[b.seat]
            style = ", ".join(x for x in (c.voice_style, CHANNEL_STYLE[b.channel], b.emotion) if x)
            specs.append(
                ClipSpec(
                    id=f"{b.id}.q",
                    beat_id=b.id,
                    speaker=b.seat,
                    channel="public" if b.channel == "defense" else b.channel,
                    text=speakable(b.text, names),
                    voice=c.voice,
                    style=style,
                )
            )
        if isinstance(b, MafiaChatBeat):
            for i, m in enumerate(b.messages):
                c = cast[m.seat]
                style = ", ".join(x for x in (c.voice_style, CHANNEL_STYLE["mafia"]) if x)
                specs.append(
                    ClipSpec(
                        id=f"{b.id}.q{i}",
                        beat_id=b.id,
                        speaker=m.seat,
                        channel="mafia",
                        text=speakable(m.text, names),
                        voice=c.voice,
                        style=style,
                    )
                )
    return specs


# ---------------------------------------------------------------------------
# Board state + mood
# ---------------------------------------------------------------------------


def _rank(phase: str) -> int:
    m = _PHASE_RE.match(phase)
    if m is None:
        return 0
    day, rest = int(m.group(2)), m.group(3)
    if m.group(1) == "DAY":
        for prefix, rank in (("VOTE", 2), ("NOMINATION", 2), ("DEFENSE", 3), ("TRIAL", 4)):
            if rest.startswith(prefix):
                return day * 10 + rank
        return day * 10 + 1
    return day * 10 + (6 if rest.startswith("ACTIONS") else 5)


def _label(phase: str) -> tuple[str, int, bool]:
    m = _PHASE_RE.match(phase)
    if m is None:
        return "", 0, False
    day = int(m.group(2))
    word = _NUM[day] if day < len(_NUM) else str(day)
    return f"{m.group(1)} {word}", day, m.group(1) == "NIGHT"


def _state_at(cast: Sequence[CastMember], phase: str, reveals: bool = False) -> BoardState:
    label, day, night = _label(phase)
    dead = {
        c.seat: DeadSeat(role=c.role, faction=c.faction, cause=c.fate.cause)
        for c in cast
        if c.fate is not None and _rank(c.fate.phase) < _rank(phase)
    }
    return BoardState(
        alive=tuple(c.seat for c in cast if c.seat not in dead),
        dead=dead,
        day=day,
        is_night=night,
        phase_label=label,
        revealed=tuple(c.seat for c in cast if c.seat in dead) if reveals else (),
    )


def _move(state: BoardState, phase: str) -> BoardState:
    """Same people, new clock: day, night flag and label follow the beat's phase."""
    label, day, night = _label(phase)
    if not label:
        return state
    return state.model_copy(update={"day": day, "is_night": night, "phase_label": label})


def _mood(b: Beat, context: Mood, winner: str | None) -> Mood:
    if b.mood is not None:
        return b.mood
    if isinstance(b, TitleBeat):
        return "overture"
    if isinstance(b, CastBeat):
        return "lineup"
    if isinstance(b, PhaseBeat):
        return "night" if b.is_night else "day"
    if isinstance(b, LineBeat):
        return "backroom" if b.channel == "mafia" else context
    if isinstance(b, MafiaChatBeat):
        return "backroom"
    if isinstance(b, VoteBeat | NominationBeat | TrialBeat):
        return "tension"
    if isinstance(b, NightBeat):
        return "night"
    if isinstance(b, RevealBeat):
        return "sting" if b.faction == "MAFIA" else "doom"
    if isinstance(b, NarrationBeat):
        scene_mood: dict[str, Mood] = {"city": "night", "night": "night", "board": "tension"}
        return scene_mood.get(b.scene, "day")
    if isinstance(b, VerdictBeat):
        return "triumph" if winner == "TOWN" else "doom"
    return "outro"


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------


def layout(
    script: Script,
    specs: Sequence[ClipSpec],
    durations: Mapping[str, float],
    envelopes: Mapping[str, tuple[float, ...]] | None = None,
    *,
    fps: int = FPS,
    width: int = WIDTH,
    height: int = HEIGHT,
    audio_dir: str = "clips",
) -> Timeline:
    envelopes = envelopes or {}
    by_beat: dict[str, list[ClipSpec]] = {}
    for s in specs:
        by_beat.setdefault(s.beat_id, []).append(s)
    cast = script.cast
    reveals = reveals_roles(script.game.ruleset_id)
    initial = _state_at(cast, "SETUP", reveals)

    clips: list[Clip] = []
    timed: list[TimedBeat] = []
    t = 0.0
    state = initial
    context: Mood = "tension"
    seen_title = False

    def place(spec: ClipSpec, at: float) -> float:
        d = durations[spec.id]
        clips.append(
            Clip(
                id=spec.id,
                beat_id=spec.beat_id,
                speaker=spec.speaker,
                channel=spec.channel,
                text=spec.text,
                t0=round(at, 3),
                t1=round(at + d, 3),
                audio=f"{audio_dir}/{spec.id}.wav",
                envelope=envelopes.get(spec.id, ()),
            )
        )
        return at + d

    def run(seq: Sequence[ClipSpec], at: float, gap: float = GAP) -> float:
        end = at
        for i, s in enumerate(seq):
            end = place(s, at if i == 0 else end + gap)
        return end

    for b in script.beats:
        own = by_beat.get(b.id, [])
        narration = [s for s in own if s.channel == "narration" and ".n" in s.id]
        marks: list[Mark] = []
        t0 = t

        if isinstance(b, TitleBeat):
            seen_title = True
            state = initial
            marks.append(Mark(t=t0 + 0.6, kind="title"))
            end = run(narration, t0 + 4.0) if narration else t0
            t1 = max(t0 + 7.5, end + 1.2)
        elif isinstance(b, CastBeat):
            end = run(narration, t0 + 1.0)
            intros = [s for s in own if ".i" in s.id]
            k = end + 1.0
            for i, c in enumerate(cast):
                spec = next((s for s in intros if s.id == f"{b.id}.i{i}"), None)
                marks.append(Mark(t=k, kind="cast_in", seat=c.seat))
                k = (place(spec, k + 0.45) + 0.55) if spec else k + 1.3
            t1 = k + 1.5
        elif isinstance(b, PhaseBeat):
            state = BoardState(
                alive=state.alive,
                dead=state.dead,
                day=b.day,
                is_night=b.is_night,
                phase_label=b.label,
            )
            end = run(narration, t0 + 1.6)
            t1 = max(t0 + 3.4, end + TAIL)
        elif isinstance(b, LineBeat):
            beat_state = _move(state, b.phase) if seen_title else _state_at(cast, b.phase, reveals)
            end = run(narration, t0 + 0.4)
            quote = [s for s in own if s.id.endswith(".q")]
            start = (end + LEAD_GAP) if narration else t0 + 0.4
            end = run(quote, start)
            t1 = end + LINE_TAIL
            timed.append(
                TimedBeat(
                    beat=b,
                    t0=round(t0, 3),
                    t1=round(t1, 3),
                    mood=_mood(b, context if seen_title else "tension", script.game.winner),
                    state=beat_state,
                )
            )
            t = t1
            continue
        elif isinstance(b, MafiaChatBeat):
            state = _move(state, b.phase)
            end = run(own, t0 + 1.0, gap=0.7)
            t1 = end + TAIL + 0.6
        elif isinstance(b, NominationBeat):
            state = _move(state, b.phase)
            k = t0 + 0.7
            for nv in b.nominations:
                if nv.target is not None:
                    marks.append(Mark(t=k, kind="nominate", seat=nv.voter, target=nv.target))
                    k += 0.5
            t1 = max(t0 + 3.2, k + 1.6)
        elif isinstance(b, TrialBeat):
            state = _move(state, b.phase)
            k = t0 + 1.2
            for tv in b.votes:
                marks.append(Mark(t=k, kind="trial_vote", seat=tv.voter, value=tv.verdict))
                k += 0.8
            marks.append(Mark(t=k + 0.4, kind="tally", target=b.eliminated, value=b.outcome))
            end = run(narration, k + 0.6)
            t1 = max(k + 2.4, end + TAIL)
        elif isinstance(b, VoteBeat):
            state = _move(state, b.phase)
            k = t0 + 0.7
            for v in b.votes:
                if v.target is None:
                    marks.append(Mark(t=k, kind="abstain", seat=v.voter))
                else:
                    marks.append(Mark(t=k, kind="vote", seat=v.voter, target=v.target))
                k += 0.45
            marks.append(Mark(t=k + 0.3, kind="tally", target=b.eliminated, value=b.reason))
            end = run(narration, k + 0.5)
            t1 = max(k + 1.9, end + TAIL)
        elif isinstance(b, NightBeat):
            state = _move(state, b.phase)
            k = t0 + 1.2
            order = {"protect": 0, "investigate": 1, "kill": 2}
            for a in sorted(b.actions, key=lambda a: order[a.action]):
                marks.append(Mark(t=k, kind=a.action, seat=a.actor, target=a.target))
                k += 1.3
            if b.saved:
                marks.append(Mark(t=k + 0.3, kind="save", target=b.saved))
                k += 1.6
            elif b.killed:
                marks.append(Mark(t=k + 0.3, kind="death", target=b.killed))
                k += 1.4
            for f in b.findings:
                marks.append(
                    Mark(t=k + 0.4, kind="finding", seat=f.actor, target=f.target, value=f.finding)
                )
                k += 1.8
            end = run(narration, t0 + 1.0)
            t1 = max(k + 1.6, end + TAIL)
        elif isinstance(b, RevealBeat):
            marks += [
                Mark(t=t0 + 0.4, kind="death", target=b.seat, value=b.cause),
                Mark(t=t0 + 1.4, kind="flip", target=b.seat, value=b.role),
                Mark(t=t0 + 2.3, kind="stamp", target=b.seat, value=b.faction),
            ]
            end = run(narration, t0 + 2.4)
            t1 = max(t0 + 4.2, end + TAIL)
        elif isinstance(b, NarrationBeat):
            end = run(narration, t0 + 0.8)
            t1 = end + 1.0
        elif isinstance(b, VerdictBeat):
            marks.append(Mark(t=t0 + 0.8, kind="verdict", value=b.winner))
            marks += [
                Mark(t=t0 + 1.8 + 0.3 * i, kind="flip", target=c.seat, value=c.role)
                for i, c in enumerate(cast)
            ]
            end = run(narration, t0 + 4.2)
            t1 = max(t0 + 7.0, end + 1.5)
        else:
            assert isinstance(b, OutroBeat)
            end = run(narration, t0 + 1.2)  # credits only: stats belong in the blog post
            credits_start = max(end + 0.6, t0 + 1.2)
            marks.append(Mark(t=credits_start, kind="title", value="credits"))
            t1 = credits_start + 3.0 + 0.55 * len(b.credits)

        mood = _mood(b, context, script.game.winner)
        if seen_title and not isinstance(b, RevealBeat):
            context = mood if mood not in ("sting", "doom", "tension") else context
        timed.append(
            TimedBeat(
                beat=b,
                t0=round(t0, 3),
                t1=round(t1, 3),
                mood=mood,
                state=state,
                marks=tuple(Mark(**(m.model_dump() | {"t": round(m.t, 3)})) for m in marks),
            )
        )
        if isinstance(b, RevealBeat):
            dead = dict(state.dead)
            dead[b.seat] = DeadSeat(role=b.role, faction=b.faction, cause=b.cause)
            state = state.model_copy(
                update={
                    "alive": tuple(s for s in state.alive if s != b.seat),
                    "dead": dead,
                    "revealed": tuple(dead) if reveals else (),
                }
            )
        t = t1

    return Timeline(
        fps=fps,
        width=width,
        height=height,
        duration=round(t, 3),
        title=script.title,
        game=script.game,
        cast=cast,
        beats=tuple(timed),
        clips=tuple(clips),
    )
