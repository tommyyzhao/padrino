"""Data contract for mafia2video.

Two documents flow through the pipeline:

* ``Script`` (``script.json``): what the film says. Written by a director
  (LLM or template), editable by hand, never contains timings.
* ``Timeline`` (``timeline.json``): the script laid out in seconds after the
  voices are synthesized. The stage renderer and the score both read it and
  nothing else, so a new game only ever needs a new timeline.

Seat ids are public player ids (``P01``..). Dialogue ``text`` on a
``LineBeat`` is verbatim game text: one or more exact substrings of the
source message joined by ``QUOTE_JOIN``.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

QUOTE_JOIN = " … "
NARRATOR = "narrator"

Channel = Literal["public", "mafia", "thought", "defense"]  # defense = a nominee speaking (v2)
ClipChannel = Literal["narration", "public", "mafia", "thought"]
Mood = Literal[
    "overture", "lineup", "day", "backroom", "night", "tension", "sting", "triumph", "doom", "outro"
]
Scene = Literal["city", "table", "night", "board", "newspaper"]


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Fate(_M):
    cause: Literal["day_vote", "night_kill"]
    phase: str
    day: int


class CastMember(_M):
    seat: str
    seat_index: int
    model_slug: str
    model_name: str
    name: str = ""  # persistent reporting name; "" = none assigned, show model_name alone
    lab: str
    logo: str  # file name under mafia2video/assets/logos/
    color: str  # brand hex, e.g. "#D97757"
    voice: str  # TTS voice name, e.g. "Algenib"
    voice_style: str  # delivery direction, e.g. "gravelly, sardonic"
    role: str
    faction: str
    fate: Fate | None = None  # None = survived


class GameMeta(_M):
    game_id: str
    seed: str
    ruleset_id: str
    winner: str | None
    reason: str | None
    days: int
    source: str = ""  # provenance label, e.g. "batch-004.db"


# ---------------------------------------------------------------------------
# Beats. Every beat may carry narrator lines spoken over its visual.
# ---------------------------------------------------------------------------


class _Beat(_M):
    id: str
    narration: tuple[str, ...] = ()
    mood: Mood | None = None  # score override; None = derived from the beat kind


class TitleBeat(_Beat):
    kind: Literal["title"] = "title"
    title: str
    subtitle: str = ""
    kicker: str = ""  # small caps line above the title


class CastBeat(_Beat):
    kind: Literal["cast"] = "cast"
    intros: tuple[str, ...] = ()  # deprecated: policy forces () (intros leak roles, cost time)


class PhaseBeat(_Beat):
    kind: Literal["phase"] = "phase"
    phase: str  # engine phase prefix, e.g. "DAY_2" / "NIGHT_1"
    label: str  # on-screen, e.g. "DAY TWO"
    day: int
    is_night: bool


class ChatMessage(_M):
    seat: str
    text: str  # verbatim, whole message
    seq: int | None = None


class MafiaChatBeat(_Beat):
    """The Mafia's private chat for one night, eavesdropped whole before that night's marks.

    One clip per message, ids ``{beat.id}.q{i}``, in ``messages`` order. Night 0 included.
    """

    kind: Literal["mafia_chat"] = "mafia_chat"
    phase: str  # "NIGHT_0_MAFIA_INTRO", "NIGHT_1_MAFIA_DISCUSSION", ...
    day: int
    messages: tuple[ChatMessage, ...]


class LineBeat(_Beat):
    kind: Literal["line"] = "line"
    seat: str
    channel: Channel
    text: str
    phase: str
    seq: int | None = None  # source event sequence; None for "thought" lines
    emotion: str = ""  # optional delivery hint, e.g. "urgent"


class Vote(_M):
    voter: str
    target: str | None  # None = abstain


class VoteBeat(_Beat):
    kind: Literal["vote"] = "vote"
    phase: str
    day: int
    votes: tuple[Vote, ...]
    tally: dict[str, int]
    eliminated: str | None
    reason: str  # engine reason, e.g. "unique_plurality" / "tie"


class NominationBeat(_Beat):  # v2: the day's nominations; the leader goes on trial
    kind: Literal["nomination"] = "nomination"
    phase: str
    day: int
    nominator: str | None  # first seat that nominated the accused; None = nobody reached the bar
    nominee: str | None  # the accused; None = no trial today
    nominations: tuple[Vote, ...] = ()  # every nomination in log order (voter -> target)
    tally: dict[str, int] = {}
    reason: str = ""


class TrialVote(_M):
    voter: str
    verdict: Literal["guilty", "innocent"] | None  # None = abstain / did not vote


class TrialBeat(_Beat):  # v2: the verdict ballot on a nominee
    kind: Literal["trial"] = "trial"
    phase: str
    day: int
    nominee: str
    outcome: Literal["eliminated", "acquitted"]
    eliminated: str | None
    votes: tuple[TrialVote, ...]
    tally: dict[str, int] = {}  # {"guilty": n, "innocent": m}


class NightAction(_M):
    actor: str
    action: Literal["protect", "investigate", "kill"]
    target: str | None


class Finding(_M):
    actor: str
    target: str
    finding: str  # "MAFIA" / "TOWN"


class NightBeat(_Beat):
    kind: Literal["night"] = "night"
    phase: str
    day: int
    actions: tuple[NightAction, ...]
    killed: str | None
    saved: str | None  # seat that was targeted and protected
    findings: tuple[Finding, ...] = ()
    split: bool = False  # the Mafia named different targets, so nobody was chosen


class RevealBeat(_Beat):
    kind: Literal["reveal"] = "reveal"
    seat: str
    cause: Literal["day_vote", "night_kill"]
    role: str
    faction: str
    # True when the TABLE learns this role now (mini7_v2 flip on death), from
    # PlayerEliminated.payload.role_revealed. False on mini7_v1: only the viewer knows it.
    role_revealed: bool = False


class NarrationBeat(_Beat):
    kind: Literal["narration"] = "narration"
    scene: Scene
    caption: str = ""  # on-screen text; the headline when scene == "newspaper"


class VerdictBeat(_Beat):
    kind: Literal["verdict"] = "verdict"
    winner: str
    reason: str
    caption: str = ""


class OutroBeat(_Beat):
    kind: Literal["outro"] = "outro"
    facts: tuple[str, ...] = ()  # deprecated: policy forces () (stats belong in the blog post)
    credits: tuple[str, ...] = ()


Beat = Annotated[
    TitleBeat
    | CastBeat
    | PhaseBeat
    | MafiaChatBeat
    | NominationBeat
    | TrialBeat
    | LineBeat
    | VoteBeat
    | NightBeat
    | RevealBeat
    | NarrationBeat
    | VerdictBeat
    | OutroBeat,
    Field(discriminator="kind"),
]


class Script(_M):
    schema_version: Literal["padrino.mafia2video.script.v1"] = "padrino.mafia2video.script.v1"
    game: GameMeta
    title: str
    cast: tuple[CastMember, ...]
    beats: tuple[Beat, ...]


# ---------------------------------------------------------------------------
# Timeline (seconds from film start)
# ---------------------------------------------------------------------------


class ClipSpec(_M):
    """One utterance to synthesize; produced by timeline.plan_clips."""

    id: str  # stable: f"{beat_id}.n{i}" for narration, f"{beat_id}.q" for the quote
    beat_id: str
    speaker: str  # NARRATOR or a seat id
    channel: ClipChannel
    text: str
    voice: str
    style: str  # delivery direction prefixed to the TTS prompt


class Clip(_M):
    id: str
    beat_id: str
    speaker: str  # NARRATOR or a seat id
    channel: ClipChannel
    text: str
    t0: float
    t1: float
    audio: str  # path relative to the timeline file
    envelope: tuple[float, ...] = ()  # speech loudness 0..1, one value per frame


class Mark(_M):
    """A timed sub-event inside a beat, shared by the stage and the score."""

    t: float
    kind: Literal[
        "title", "cast_in", "vote", "abstain", "nominate", "trial_vote", "tally", "protect", "investigate", "kill", "save", "death",
        "finding", "stamp", "flip", "verdict",
    ]  # fmt: skip
    # seat = the actor (voter, nominator, abstainer); target = who it is aimed at; value = extra
    # ("tally": reason; "trial_vote": "guilty"/"innocent"; "finding": "MAFIA"/"TOWN").
    seat: str | None = None
    target: str | None = None
    value: str | None = None


class DeadSeat(_M):
    role: str
    faction: str
    cause: Literal["day_vote", "night_kill"]


class BoardState(_M):
    """Who is alive when the beat starts; the stage draws the table from this."""

    alive: tuple[str, ...]
    dead: dict[str, DeadSeat]
    day: int
    is_night: bool
    phase_label: str
    # Seats whose role the TABLE has learned (v2: flip on death). Always empty under rules where
    # roles stay hidden (mini7_v1). The viewer knows every role from the start via
    # CastMember.role/faction, so "revealed" is what the table knows, never what the viewer knows.
    revealed: tuple[str, ...] = ()


class TimedBeat(_M):
    beat: Beat
    t0: float
    t1: float
    mood: Mood
    state: BoardState
    marks: tuple[Mark, ...] = ()


class Timeline(_M):
    schema_version: Literal["padrino.mafia2video.timeline.v1"] = "padrino.mafia2video.timeline.v1"
    fps: int
    width: int
    height: int
    duration: float
    title: str
    game: GameMeta
    cast: tuple[CastMember, ...]
    beats: tuple[TimedBeat, ...]
    clips: tuple[Clip, ...]
