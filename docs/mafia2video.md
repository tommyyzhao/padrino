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
| skeleton | `skeleton.py` | phase cards, votes, nights, reveals, verdict, built **only** from engine events | always (cheap) |
| director | `director.py` | `script.json` + `director/transcript-*.json` | `script.json` missing |
| voices | `tts.py` | `clips/*.wav`, `clips/tts-report.json` | per clip, cached by content hash |
| timeline | `timeline.py` | `timeline.json`: every beat, clip and sub-event on one clock | always (pure) |
| score + mix | `score.py`, `sfx.py`, `mix.py` | `audio.wav` (−14 LUFS, −1 dBTP) | always |
| stage | `stage/` + `render.py` | `video.mp4`: Chromium frames, a pure function of time | always |
| mux | `pipeline.py` | `<seed>.mp4` + `manifest.json` (hashes, timings, git head) | always |

`--stop-after script|timeline|audio` ends early. Edit `script.json` by hand and rerun to
re-cut a film without calling the director again.

## Honesty rules

- **Mechanics come from the engine.** The skeleton beats are derived from `game_events`, and the
  director can only place and narrate them, not change them.
- **Player lines are verbatim.** Every on-screen line is one or more exact substrings of a logged
  message (`director.locate` tolerates only typographic quote and dash differences). An invented
  quote fails validation and goes back to the director with the error.
- **Placement is checked.** After the title, a line must sit between the skeleton beats that
  bracket its event sequence. Before the title is a cold open, where any line may be teased.
- **Narration is fact-checked.** A second model (`--checker`, default `cx/gpt-6-luna`) reviews
  every narrator sentence against the full log. Its objections go back to the director
  (up to two repair rounds).
- **Inner notes are labelled.** "Thought" lines quote the model's own `rationale_summary`
  for that phase and are shown as its notes, not as a transcript of its reasoning.
- **Roles.** Hidden roles are never revealed to the players in `mini7_v1`. The film shows them
  to the audience only, marked "case file · not shown to the table".

## Adding a model

Add a row to `src/padrino/mafia2video/models.yaml`. The first row whose `match` regex hits the
gateway slug wins. Each row gives a `lab` (logo + brand colour), a Gemini prebuilt `voice` and a
one-line delivery `style`. When the same model plays two seats, the second seat gets a voice
from `spare_voices`. Logos are lobehub icons (MIT) under `assets/logos/`.

## Voices, score and sound

- **Voices.** Gemini TTS, one model per film. Always pass `--tts-model` (the final film used
  `gemini-3.8-flash-tts`). Without it, clips fall back across three models when a model's daily
  quota runs out, which mixes timbres. The same prebuilt voice has a different timbre on another
  TTS model. The prompt is
  structured (audio profile, director's notes, transcript); 3.8 reads a bracketed style
  prefix aloud, and even the structured profile leaks into roughly 1 in 20 takes. Every take
  is length-checked and transcribed back; a leaked take is never kept (re-rolled up to 5
  times, else the clip is left missing). Keys rotate on rate limits; free tier is 10 TTS
  requests per model per key per day, so a film needs several keys or one day's budget.
- **Score.** Lyria RealTime cues, one per mood (`overture`, `lineup`, `day`, `backroom`,
  `night`, `tension`, `sting`, `triumph`, `doom`, `outro`). Each cue is generated once into a
  shared library (`~/.cache/padrino/mafia2video/music`) and reused by every film.
- **Mix.** Speech ducks the music. Procedural SFX are keyed to timeline marks (ballots,
  gunshots, stamps, the gavel), with rain and room-tone beds.

## Rendering

`stage/index.html` exposes `window.renderAt(t)`. Every pixel is a pure function of the
timeline and `t`: seeded grain, no wall clock, no CSS animation. Several Chromium pages render
contiguous ranges in parallel, and the output is byte-identical whatever the order. That gives
about 30 fps at 1080p with 6 workers on an Apple-silicon laptop, so an 8-minute film takes about
8 minutes. `--preview` renders at half resolution.

## Costs

The director costs two to six calls to a frontier model. Voices, music and listening QA run on
the Gemini API free tier, at about 80 TTS requests per film. The free tier allows 3 TTS requests
per minute per key, so several keys make voice generation much faster. Nothing is billed when
every cache is warm.
