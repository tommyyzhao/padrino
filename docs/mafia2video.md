# mafia2video: a recorded game as a noir documentary

`padrino mafia2video` turns one COMPLETED game into a narrated, 1940s film-noir style
documentary (1080p30 H.264 + AAC). A new game on the same ruleset, or a new model, needs data
only. The role labels in `director.py` are mini7_v1-specific, so a new ruleset is untested.

```bash
uv sync --extra video
uv run playwright install chromium --only-shell

export PADRINO_GATEWAY_API_KEY=...          # director + fact-checker (OpenAI-compatible gateway)
export PADRINO_TTS_GEMINI_API_KEYS=k1,k2    # Gemini API keys: voices, music, listening QA

uv run padrino mafia2video b004-g01-a1 \
  --db-url sqlite+aiosqlite:///./padrino-showcase.db \
  --base-url http://127.0.0.1:4000/v1 \
  --work-dir ./films/b004-g01-a1
```

## Pipeline

| step | module | output (in `--work-dir`) | reruns when |
|---|---|---|---|
| source | `source.py` | `game.json`: seats, events, each seat's own `rationale_summary` per phase | file missing |
| cast | `cast.py` + `models.yaml` | display name, lab, logo, brand colour, voice, delivery style per seat | always (cheap) |
| skeleton | `skeleton.py` | Mafia chats (Night 0 included), votes or nominations and trials, nights, reveals, verdict, built **only** from engine events | always (cheap) |
| plan | `plan.py`, `textutil.py` | the deterministic script: every public message, every Mafia message, about 24 diary notes, templated narration. No LLM | always (cheap) |
| director | `director.py` | optional: polishes the ~5 narration lines only; `script.json` + `director/transcript-*.json` | `script.json` missing |
| preflight | `validate.py`, `preflight.py` | free checks before any paid step: narration policy, verbatim floor, logos, voices | always |
| voices | `tts.py` | `clips/*.wav`, `clips/tts-report.json` | per clip, cached by content hash |
| timeline | `timeline.py` | `timeline.json`: every beat, clip and sub-event on one clock | always (pure) |
| score + mix | `score.py`, `sfx.py`, `mix.py` | `audio.wav` (−14 LUFS, −1 dBTP) | always |
| stage | `stage/` + `render.py` | `video.mp4`: Chromium frames, a pure function of time | always |
| mux | `pipeline.py` | `<seed>.mp4` + `manifest.json` (hashes, timings, git head) | always |

`--stop-after script|timeline|audio` ends early. Edit `script.json` by hand and rerun to
re-cut a film without calling the director again.

## Film policy (enforced in `validate.py`, not in a prompt)

- **The models speak for themselves.** The narrator gets at most 8 lines and about 60 s: the
  title and cold open, the rules in one line, a night where the Mafia split or the Doctor saved,
  a tied vote, and the verdict. No phase, vote, night or reveal prefaces, no cast intros, no
  role-leaking lines, no tableaux. Phase cards do not exist; the board carries the label.
- **Verbatim floor.** Every public message is voiced: its first substantive sentence, plus the
  heat-ranked sentences (claims, named seats, tallies, questions) that fit a word budget per day.
  Excerpts are exact slices that start and end on sentence boundaries and are never a
  subject-less fragment (`textutil.check_excerpt`). Lines stay in log order.
- **Eavesdrop.** All Mafia messages are voiced whole, Night 0 included, as one `mafia_chat` beat
  before that night's action marks.
- **Diary.** About 24 of the models' own `rationale_summary` notes, scored (Mafia secrecy, vote
  reasons, Doctor and Detective nights, last thoughts of the eliminated) and spread over every
  day and night. Each is a verbatim slice of the note, shown as the model's own notes.
- **Outro.** Credits only. Counts and stats belong in the blog post.
- **Mechanics come from the engine.** Skeleton beats are derived from `game_events`.
- **Roles.** The viewer sees every role and faction from the cold open. `BoardState.revealed`
  is what the *table* knows: empty under `mini7_v1`, growing on each death under `mini7_v2`
  (`rules.reveals_roles`). v2 days are nomination, defence (`channel: "defense"`) and trial beats.
- **Names.** A seat's name is the in-game name the game recorded (`RolesAssigned.seat_names`:
  a seeded first name in benchmark games, the model name in casual ones); an unnamed game shows
  the pretty model name (`padrino.model_names`). Voices say the name, never `P04`; on-screen
  text stays verbatim.
- **Narration is fact-checked, and the check fails closed.** A missing or malformed checker reply
  raises `FactCheckError` (two tries), and the check runs on every attempt, the last included.
  With no checker the pipeline logs a warning.

## Adding a model

Add a row to `src/padrino/mafia2video/models.yaml`. The first row whose `match` regex hits the
gateway slug wins. Each row gives a `lab` (logo + brand colour), a Gemini prebuilt `voice` and a
one-line delivery `style`. When the same model plays two seats, the second seat gets a voice
from `spare_voices`. Logos are lobehub icons (MIT) under `assets/logos/`.

## Voices, score and sound

- **Voices.** Gemini TTS, **exactly one model per film** (`--tts-model`, default
  `gemini-3.8-flash-tts`). No fallback chain and no cross-model cache hit; a clips directory is
  pinned to its model in `clips/tts-model.json`. When the model's quota is spent the run stops
  with `QuotaExhausted`; finished clips are cached, so rerunning later with the same model
  resumes. The prompt is structured (audio profile, director's notes, transcript). Every take is
  length-checked and transcribed back; a flagged or leaked take is never kept (re-rolled, else
  the clip stays missing), and `tts.assert_shippable` blocks the film on any missing, flagged or
  unverified clip. Free tier is 10 TTS requests per model per key per day.
- **Score.** Lyria RealTime cues, one per mood (`overture`, `lineup`, `day`, `backroom`,
  `night`, `tension`, `sting`, `triumph`, `doom`, `outro`). Each cue is generated once into a
  shared library (`~/.cache/padrino/mafia2video/music`) and reused by every film.
- **Mix.** Speech ducks the music. Procedural SFX are keyed to timeline marks (ballots,
  gunshots, stamps, the gavel), with rain and room-tone beds.

## Rendering

`stage/index.html` exposes `window.renderAt(t)`. Every pixel is a pure function of the
timeline and `t`: seeded grain, no wall clock, no CSS animation. Several Chromium pages render
contiguous ranges in parallel, and the output is byte-identical whatever the order. That gives
about 30 fps at 1080p with 6 workers on an Apple-silicon laptop, so a 30-minute film takes about
30 minutes. `--preview` renders at half resolution.

## Costs

The director costs at most three short calls (none with `polish=False`). Voices, music and
listening QA run on the Gemini API free tier, at about 135 TTS requests for a full-debate film. The free tier allows 3 TTS requests
per minute per key, so several keys make voice generation much faster. Nothing is billed when
every cache is warm.
