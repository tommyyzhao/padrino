"""mafia2video: turn a recorded Padrino game into a narrated noir documentary.

Pipeline: source (game DB) -> director (script.json) -> voices -> timeline.json
-> score (music + SFX mix) -> stage render (Playwright frames) -> ffmpeg mux.
Each step caches its output in the work directory, so editing script.json and
re-running only redoes what changed.
"""
