"""Load one recorded game into a self-contained ``GameRecord`` (``game.json``).

Everything downstream reads the record, never the database, so a film can be
re-rendered on any machine from its work directory alone.
"""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from padrino.db.base import create_engine, create_session_factory
from padrino.db.models import AgentBuild, Game, GameEvent, GameSeat, LlmCall
from padrino.mafia2video.schema import GameMeta


class SeatRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    seat: str
    seat_index: int
    model_slug: str
    role: str
    faction: str


class EventRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    seq: int
    type: str
    phase: str
    visibility: str
    actor: str | None
    payload: dict[str, Any]


class Thought(BaseModel):
    """A seat's own ``rationale_summary`` for one phase (last successful call)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seat: str
    phase: str
    text: str


class GameRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    meta: GameMeta
    seats: tuple[SeatRecord, ...]
    events: tuple[EventRecord, ...]
    thoughts: tuple[Thought, ...] = ()

    def text_of(self, seq: int) -> str | None:
        for e in self.events:
            if e.seq == seq and e.type in ("PublicMessageSubmitted", "PrivateMessageSubmitted"):
                text = e.payload.get("text")
                return text if isinstance(text, str) else None
        return None

    def thought(self, seat: str, phase: str) -> str | None:
        return next((t.text for t in self.thoughts if t.seat == seat and t.phase == phase), None)


class SourceError(Exception):
    pass


async def load_game(db_url: str, game: str, *, source_label: str = "") -> GameRecord:
    """``game`` is a game UUID or a ``game_seed``; the game must be COMPLETED."""
    engine = create_engine(db_url)
    try:
        async with create_session_factory(engine)() as session:
            try:
                where = Game.id == uuid.UUID(game)
            except ValueError:
                where = Game.game_seed == game
            row = (await session.execute(select(Game).where(where))).scalars().first()
            if row is None:
                raise SourceError(f"game {game!r} not found")
            if row.status != "COMPLETED":
                raise SourceError(f"game {game!r} is {row.status}, not COMPLETED")

            seats = (
                await session.execute(
                    select(GameSeat, AgentBuild.display_name)
                    .join(AgentBuild, AgentBuild.id == GameSeat.agent_build_id, isouter=True)
                    .where(GameSeat.game_id == row.id)
                    .order_by(GameSeat.seat_index)
                )
            ).all()
            events = (
                await session.execute(
                    select(GameEvent)
                    .where(GameEvent.game_id == row.id)
                    .order_by(GameEvent.sequence)
                )
            ).scalars()
            calls = (
                await session.execute(
                    select(LlmCall.public_player_id, LlmCall.phase, LlmCall.parsed_response)
                    .where(LlmCall.game_id == row.id, LlmCall.status == "ok")
                    .order_by(LlmCall.created_at)
                )
            ).all()
    finally:
        await engine.dispose()

    thoughts: dict[tuple[str, str], str] = {}
    for seat_id, phase, parsed in calls:
        text = parsed.get("rationale_summary") if isinstance(parsed, dict) else None
        if isinstance(text, str) and text.strip():
            thoughts[(seat_id, phase)] = text.strip()  # later calls win (re-asks)

    event_records = tuple(
        EventRecord(
            seq=e.sequence,
            type=e.event_type,
            phase=e.phase,
            visibility=e.visibility,
            actor=e.actor_player_id,
            payload=dict(e.payload or {}),
        )
        for e in events
    )
    days = max(
        (int(e.payload.get("day", 0)) for e in event_records if e.type == "PhaseStarted"),
        default=0,
    )
    result = row.terminal_result or {}
    return GameRecord(
        meta=GameMeta(
            game_id=str(row.id),
            seed=row.game_seed,
            ruleset_id=row.ruleset_id,
            winner=result.get("winner"),
            reason=result.get("reason"),
            days=days,
            source=source_label,
        ),
        seats=tuple(
            SeatRecord(
                seat=s.public_player_id,
                seat_index=s.seat_index,
                model_slug=name or "unknown",
                role=s.role,
                faction=s.faction,
            )
            for s, name in seats
        ),
        events=event_records,
        thoughts=tuple(Thought(seat=s, phase=p, text=t) for (s, p), t in thoughts.items()),
    )
