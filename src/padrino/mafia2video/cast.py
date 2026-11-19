"""Resolve seats to on-screen cast members from ``models.yaml``."""

from __future__ import annotations

import re
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from padrino.mafia2video.schema import CastMember, Fate
from padrino.mafia2video.source import GameRecord
from padrino.model_names import pretty_model_name

_DAY_RE = re.compile(r"_(\d+)_")


class CastError(ValueError):
    """The game cannot be cast; raised before any paid step."""


def load_registry(path: Path | None = None) -> dict[str, Any]:
    raw = (
        path.read_text(encoding="utf-8")
        if path
        else resources.files("padrino.mafia2video").joinpath("models.yaml").read_text("utf-8")
    )
    data: dict[str, Any] = yaml.safe_load(raw)
    return data


def _seat_names(record: GameRecord) -> dict[str, str]:
    """The in-game names the game itself recorded in ``RolesAssigned`` (empty when unnamed)."""
    for e in record.events:
        if e.type == "RolesAssigned":
            names = e.payload.get("seat_names")
            return {str(k): str(v) for k, v in names.items()} if isinstance(names, dict) else {}
    return {}


def _fates(record: GameRecord) -> dict[str, Fate]:
    out: dict[str, Fate] = {}
    for e in record.events:
        if e.type == "PlayerEliminated":
            seat = str(e.payload.get("public_player_id"))
            m = _DAY_RE.search(e.phase)
            out[seat] = Fate(
                cause="night_kill" if e.payload.get("cause") == "night_kill" else "day_vote",
                phase=e.phase,
                day=int(m.group(1)) if m else 0,
            )
    return out


def build_cast(
    record: GameRecord,
    registry: dict[str, Any] | None = None,
) -> tuple[CastMember, ...]:
    """Seats -> cast. ``name`` is the seat's recorded in-game name (``RolesAssigned.seat_names``).

    An unnamed game, or a name equal to the model's display name, keeps ``name == ""`` and the
    seat is shown by its model name. Raises ``CastError``
    for a model no registry row matches, an unknown lab, or when the spare voices run out, so a
    bad cast fails here and never after TTS has been paid for.
    """
    reg = registry or load_registry()
    labs: dict[str, dict[str, str]] = reg["labs"]
    rows: list[dict[str, str]] = reg["models"]
    spare = list(reg.get("spare_voices", []))
    names = _seat_names(record)
    fates = _fates(record)
    used: set[str] = set()
    cast: list[CastMember] = []
    for s in record.seats:
        row = next((r for r in rows if re.search(r["match"], s.model_slug)), None)
        if row is None:
            raise CastError(f"{s.seat}: no models.yaml row matches {s.model_slug!r}; add one")
        if row["lab"] not in labs:
            raise CastError(f"{s.seat}: models.yaml lab {row['lab']!r} is not defined")
        lab = labs[row["lab"]]
        if not (
            resources.files("padrino.mafia2video") / "assets" / "logos" / lab["logo"]
        ).is_file():
            raise CastError(f"{s.seat}: logo {lab['logo']!r} is missing from assets/logos")
        voice = row["voice"]
        if voice in used:  # same model in two seats: give the second a spare voice
            voice = next((v for v in spare if v not in used), "")
            if not voice:
                raise CastError(f"{s.seat}: no spare voice left; two seats would share a timbre")
        used.add(voice)
        model_name = pretty_model_name(s.model_slug)
        name = names.get(s.seat, "")
        cast.append(
            CastMember(
                seat=s.seat,
                seat_index=s.seat_index,
                model_slug=s.model_slug,
                model_name=model_name,
                name="" if name == model_name else name,
                lab=lab["name"],
                logo=lab["logo"],
                color=lab["color"],
                voice=voice,
                voice_style=row["style"],
                role=s.role,
                faction=s.faction,
                fate=fates.get(s.seat),
            )
        )
    return tuple(cast)
