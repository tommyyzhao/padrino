"""Director v2: the engine plans the film, a model only polishes the narrator's few lines.

``plan.build_plan`` places every public message, Mafia whisper and inner note verbatim and
deterministically. The director may re-word the (at most eight) narration lines and name the
film; ``validate.validate_script`` is the gate, and a fact-check that is missing or malformed
counts as a failure, never a pass.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from padrino.core.agents.contract import extract_json_object
from padrino.mafia2video.plan import PlanConfig, build_plan
from padrino.mafia2video.schema import CastBeat, CastMember, LineBeat, Script, TitleBeat
from padrino.mafia2video.skeleton import describe
from padrino.mafia2video.source import GameRecord
from padrino.mafia2video.validate import validate_script

Complete = Callable[[str, str], Awaitable[str]]  # (system, user) -> reply text

DEFAULT_DIRECTOR_MODEL = "cc/claude-opus-5-5"
MAX_REPAIRS = 2
ROLE_NAMES = {
    "MAFIA_GOON": "Mafia",
    "DETECTIVE": "Detective",
    "DOCTOR": "Doctor",
    "VILLAGER": "Villager",
}

SYSTEM = """\
You are the writer of a 1940s film-noir documentary about one game of Mafia played by seven AI \
language models. The players speak for themselves: every public line, every Mafia whisper and \
every inner note is already placed, verbatim, by the engine. You do NOT choose or change them.

You may only polish the narrator's few lines and name the film. Policy, enforced by code:
- Narration is at most {max_clips} short lines (about 60 seconds in all), on these beats only: \
"title", "cast" (the rules in one line), a "night-*" beat where the Mafia split their vote or \
the Doctor saved someone, a "vote-*" beat that ended in a tie, and "verdict".
- Never introduce a day or night, a vote, a death or a role. Never name a role next to a player.
- Never invent facts. Say only what the log shows. Wry, concrete, max 20 words a line.
"""

FORMAT = """\
Return ONLY a JSON object:
{
  "title": "episode title, noir, max 5 words",
  "subtitle": "one-line tagline",
  "narration": {"<beat id>": ["line", ...]}
}
Use only beat ids that already carry narration in the plan below. Keep each beat's line count.
"""


class DirectorError(Exception):
    pass


class FactCheckError(DirectorError):
    """The fact-check reply was missing or malformed: the script is unverified, so rejected."""


def build_prompt(record: GameRecord, cast: Sequence[CastMember], script: Script) -> str:
    lines = ["## Cast (hidden roles shown to you, not to the players)"]
    for c in cast:
        fate = "survived" if c.fate is None else f"{c.fate.cause} on {c.fate.phase}"
        lines.append(
            f"- {c.seat}: {c.name or c.model_name} ({c.model_name}, {c.lab}) | "
            f"role {_role(c.role)} ({c.faction}) | {fate}"
        )
    lines += [
        "",
        "## Engine beats",
        *(
            f"- {b.id}: {describe(b, tuple(cast))}"
            for b in script.beats
            if b.kind in ("night", "vote", "verdict", "mafia_chat")
        ),
    ]
    lines += ["", "## Current narration (beat id: lines)"]
    lines += [f"- {b.id}: {json.dumps(list(b.narration))}" for b in script.beats if b.narration]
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
    return "\n".join(lines)


def _role(role: str) -> str:
    return ROLE_NAMES.get(role, role.title())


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


# ---------------------------------------------------------------------------
# Fact check (a second pass, ideally by a different model). Fails closed.
# ---------------------------------------------------------------------------

FACTCHECK_SYSTEM = """\
You are a meticulous fact-checker for a documentary about one game of Mafia played by AI \
models. You get the full game log and the narrator's script. Flag every narrator sentence \
that is false, unsupported by the log, or misleading (wrong seat, wrong model, wrong vote, \
wrong night, claims about motives not stated in the log). Style and opinion are fine; only \
check facts. Return ONLY JSON: \
{"problems": [{"beat": "<beat id>", "sentence": "...", "why": "...", "fix": "..."}]} \
with an empty list when everything checks out."""


def narration_for_review(script: Script) -> str:
    lines: list[str] = []
    for b in script.beats:
        if isinstance(b, LineBeat):
            lines.append(f"[{b.id}] (on screen, {b.seat} {b.channel}: {b.text})")
        lines += [f"[{b.id}] NARRATOR: {n}" for n in b.narration]
    return "\n".join(lines)


def parse_factcheck(reply: str) -> list[str]:
    """Reply -> problems. Raises ``FactCheckError`` unless the reply is JSON with a problems list."""
    raw = extract_json_object(reply or "")
    try:
        data = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        data = None
    problems = data.get("problems") if isinstance(data, dict) else None
    if not isinstance(problems, list):
        raise FactCheckError("fact-check reply is not JSON with a 'problems' list; unverified")
    # A dropped item would read as a clean pass, so any unusable item makes the reply unverified.
    if not all(isinstance(p, dict) and p.get("sentence") and p.get("why") for p in problems):
        raise FactCheckError("fact-check problem item lacks sentence/why; unverified")
    return [
        f"fact-check [{p.get('beat')}]: {p.get('sentence')!r} -- {p.get('why')} Fix: {p.get('fix')}"
        for p in problems
    ]


async def factcheck(
    record: GameRecord, script: Script, complete: Complete, *, max_attempts: int = 2
) -> list[str]:
    """Problems found; raises ``FactCheckError`` when no usable reply arrives (never a pass)."""
    user = (
        build_prompt(record, script.cast, script)
        + "\n\n## Script to check\n"
        + narration_for_review(script)
    )
    last: FactCheckError | None = None
    for _ in range(max_attempts):
        try:
            return parse_factcheck(await complete(FACTCHECK_SYSTEM, user))
        except FactCheckError as e:
            last = e
    raise last or FactCheckError("fact-check produced no reply; unverified")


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


def apply_polish(script: Script, reply: dict[str, Any]) -> tuple[Script, list[str]]:
    """Put the director's narration into the plan. Only beats that already speak, same line count."""
    errors: list[str] = []
    new = reply.get("narration")
    if not isinstance(new, dict):
        errors.append("'narration' must be an object of beat id -> list of lines")
        new = {}
    beats = []
    for b in script.beats:
        upd: dict[str, Any] = {}
        if b.narration:
            lines = new.get(b.id)
            if isinstance(lines, list) and len(lines) == len(b.narration):
                upd["narration"] = tuple(str(x).strip() for x in lines)
            elif lines is not None:
                errors.append(f"{b.id}: keep exactly {len(b.narration)} narration lines")
        if isinstance(b, TitleBeat):
            upd["title"] = str(reply.get("title") or b.title)
            upd["subtitle"] = str(reply.get("subtitle") or b.subtitle)
        if isinstance(b, CastBeat):
            upd["intros"] = ()
        beats.append(b.model_copy(update=upd) if upd else b)
    for bid in new:
        if bid not in {b.id for b in script.beats if b.narration}:
            errors.append(f"{bid}: that beat may not carry narration")
    title = next((b.title for b in beats if isinstance(b, TitleBeat)), script.title)
    return script.model_copy(update={"beats": tuple(beats), "title": title}), errors


async def direct(
    record: GameRecord,
    cast: tuple[CastMember, ...],
    complete: Complete | None,
    *,
    checker: Complete | None = None,
    notes: str = "",
    cfg: PlanConfig | None = None,
    log: Callable[[str], None] = lambda _: None,
) -> tuple[Script, list[dict[str, Any]]]:
    """Plan deterministically, optionally let ``complete`` polish narration, validate, fact-check.

    With ``complete=None`` the templated plan is returned as is (no LLM). The fact-check runs on
    every attempt, the last included, and an unusable reply rejects the script.
    Returns the script and the transcript of every exchange (for the archive).
    """
    plan = build_plan(record, cast, cfg)
    transcript: list[dict[str, Any]] = []
    errors = validate_script(plan, record, min_thoughts=(cfg or PlanConfig()).min_thoughts)
    if errors:
        raise DirectorError("deterministic plan is invalid: " + "; ".join(errors[:5]))
    if complete is None:
        return plan, transcript
    user = build_prompt(record, cast, plan) + "\n\n" + FORMAT
    if notes:
        user += "\n\n## Editor's notes\n" + notes
    system = SYSTEM.replace("{max_clips}", "8")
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
            script, errors = apply_polish(plan, reply)
            errors += validate_script(
                script, record, min_thoughts=(cfg or PlanConfig()).min_thoughts
            )
            if not errors and checker is not None:
                try:
                    errors = await factcheck(record, script, checker)
                except FactCheckError as e:
                    errors = [str(e)]
                transcript.append({"attempt": attempt, "factcheck": errors})
            if not errors:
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
