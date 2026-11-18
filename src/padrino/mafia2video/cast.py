"""Resolve seats to on-screen cast members from ``models.yaml``."""

from __future__ import annotations

import re
from collections.abc import Mapping
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from padrino.mafia2video.schema import CastMember, Fate
from padrino.mafia2video.source import GameRecord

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


def pretty_name(slug: str, names: dict[str, str]) -> str:
    base = slug.rsplit("/", 1)[-1]
    if base in names:
        return names[base]
    # claude-sonnet-5-5 -> Claude Sonnet 5.5
    m = re.match(r"^(.*?)-(\d+)-(\d+)$", base)
    stem, ver = (m.group(1), f"{m.group(2)}.{m.group(3)}") if m else (base, "")
    words = " ".join(w.capitalize() if w.islower() else w for w in stem.split("-"))
    return f"{words} {ver}".strip()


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
    reporting_names: Mapping[str, str] | None = None,
) -> tuple[CastMember, ...]:
    """Seats -> cast. ``reporting_names`` maps a seat's model slug to its persistent reporting name.

    A model with no entry keeps ``name == ""`` and is shown by its model name. Raises ``CastError``
    for a model no registry row matches, an unknown lab, or when the spare voices run out, so a
    bad cast fails here and never after TTS has been paid for.
    """
    reg = registry or load_registry()
    labs: dict[str, dict[str, str]] = reg["labs"]
    rows: list[dict[str, str]] = reg["models"]
    spare = list(reg.get("spare_voices", []))
    names = reporting_names or {}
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
        cast.append(
            CastMember(
                seat=s.seat,
                seat_index=s.seat_index,
                model_slug=s.model_slug,
                model_name=pretty_name(s.model_slug, reg.get("names", {})),
                name=names.get(s.model_slug, ""),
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
