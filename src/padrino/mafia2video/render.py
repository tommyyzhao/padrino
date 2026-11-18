"""Frame capture + encode driver for the noir stage (``stage/index.html``).

The stage exposes ``window.renderAt(t)``, a pure function of ``t`` and the timeline, so frame
ranges render in parallel Chromium pages and any frame can be re-rendered byte-identically.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

STAGE_DIR = Path(__file__).parent / "stage"
LOGO_DIR = Path(__file__).parent / "assets" / "logos"
_CHROMIUM_ARGS = [
    "--allow-file-access-from-files",
    "--hide-scrollbars",
    "--force-color-profile=srgb",
]


def _monogram(label: str) -> str:
    """Stand-in logo for a cast member whose logo file is missing: a letter in a ring."""
    ch = (label.strip()[:1] or "?").upper()
    ch = ch if ch.isalnum() else "?"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="1em" height="1em">'
        '<circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" stroke-width="1.6"/>'
        '<text x="12" y="16.5" text-anchor="middle" font-family="Arial, sans-serif" '
        f'font-size="12" font-weight="700" fill="currentColor">{ch}</text></svg>'
    )


def _read_logo(name: str, fallback_label: str) -> str:
    """Logo SVG text, or a monogram when the name is empty, escapes LOGO_DIR, or is missing."""
    path = (LOGO_DIR / name) if name else None
    if path is not None and path.parent == LOGO_DIR and path.is_file():
        return path.read_text(encoding="utf-8")
    print(f"warning: logo {name!r} not found in {LOGO_DIR}; using a monogram", file=sys.stderr)
    return _monogram(fallback_label)


def _init_script(tl: dict[str, Any]) -> str:
    logos = {
        c["logo"]: _read_logo(c["logo"], c.get("lab") or c.get("model_name") or c["seat"])
        for c in tl["cast"]
    }
    return f"window.__STAGE_DATA__ = {json.dumps({'timeline': tl, 'logos': logos})};"


def _load(path: Path) -> dict[str, Any]:
    """Raw timeline JSON. The stage only needs the document as written (the pipeline validated it
    against ``schema.Timeline`` when it wrote it), so a newer or older schema never blocks a render."""
    tl = json.loads(path.read_text(encoding="utf-8"))
    for key in ("fps", "width", "height", "duration", "cast", "beats", "clips"):
        if key not in tl:
            raise ValueError(f"timeline {path} has no {key!r}")
    return dict(tl)


def _open_page(pw: object, tl: dict[str, Any], scale: float) -> tuple[object, object]:
    """Launch a browser and a page with the stage loaded and ready."""
    browser = pw.chromium.launch(args=_CHROMIUM_ARGS)  # type: ignore[attr-defined]
    ctx = browser.new_context(
        viewport={"width": tl["width"], "height": tl["height"]}, device_scale_factor=scale
    )
    page = ctx.new_page()
    page.add_init_script(_init_script(tl))
    page.goto((STAGE_DIR / "index.html").as_uri())
    page.evaluate("window.stageReady")
    return browser, page


def render_stills(
    timeline_path: Path, times: Sequence[float], out_dir: Path, *, scale: float = 1.0
) -> list[Path]:
    """Render PNG stills at the given times (seconds). Returns the written paths."""
    from playwright.sync_api import sync_playwright

    tl = _load(timeline_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    with sync_playwright() as pw:
        browser, page = _open_page(pw, tl, scale)
        try:
            for t in times:
                page.evaluate("t => window.renderAt(t)", float(t))  # type: ignore[attr-defined]
                p = out_dir / f"t{t:08.3f}.png"
                page.screenshot(path=str(p), type="png")  # type: ignore[attr-defined]
                paths.append(p)
        finally:
            browser.close()  # type: ignore[attr-defined]
    return paths


def audit_frames(timeline_path: Path, times: Sequence[float]) -> list[dict[str, Any]]:
    """Per-frame text audit from the stage: tag/card text size and contrast, stamp and legend boxes,
    and whether a transition is making the frame unreadable. Used by tests and design reviews."""
    from playwright.sync_api import sync_playwright

    tl = _load(timeline_path)
    out: list[dict[str, Any]] = []
    with sync_playwright() as pw:
        browser, page = _open_page(pw, tl, 1.0)
        try:
            for t in times:
                a = page.evaluate("t => window.auditAt(t)", float(t))  # type: ignore[attr-defined]
                out.append({"t": float(t), **a})
        finally:
            browser.close()  # type: ignore[attr-defined]
    return out


class _Progress:
    def __init__(self, total: int) -> None:
        self.total, self.done, self.t0 = total, 0, time.monotonic()

    def tick(self, n: int = 1) -> None:
        self.done += n
        if self.done % 30 and self.done != self.total:
            return
        el = time.monotonic() - self.t0
        fps = self.done / el if el else 0.0
        eta = (self.total - self.done) / fps if fps else 0.0
        print(
            f"\rframes {self.done}/{self.total}  {fps:5.1f} fps  eta {eta:5.0f}s",
            end="",
            file=sys.stderr,
            flush=True,
        )


def _render_range(
    tl: dict[str, Any],
    scale: float,
    f0: int,
    f1: int,
    seg: Path,
    crf: int,
    progress: _Progress,
) -> None:
    from playwright.sync_api import sync_playwright

    w, h = round(tl["width"] * scale), round(tl["height"] * scale)
    w, h = w - w % 2, h - h % 2
    ff = subprocess.Popen(
        [
            "ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(tl["fps"]),
            "-c:v", "mjpeg", "-i", "-", "-vf", f"scale={w}:{h}", "-c:v", "libx264", "-preset",
            "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-r", str(tl["fps"]), str(seg),
        ],
        stdin=subprocess.PIPE,
    )  # fmt: skip
    assert ff.stdin is not None
    try:
        with sync_playwright() as pw:
            browser, page = _open_page(pw, tl, scale)
            try:
                for f in range(f0, f1):
                    page.evaluate("t => window.renderAt(t)", f / tl["fps"])  # type: ignore[attr-defined]
                    ff.stdin.write(page.screenshot(type="jpeg", quality=92))  # type: ignore[attr-defined]
                    progress.tick()
            finally:
                browser.close()  # type: ignore[attr-defined]
    finally:
        ff.stdin.close()
        if ff.wait() != 0:
            raise RuntimeError(f"ffmpeg failed for frames {f0}..{f1}")


def render_video(
    timeline_path: Path,
    out_mp4: Path,
    *,
    workers: int = 4,
    scale: float = 1.0,
    t_start: float = 0.0,
    t_end: float | None = None,
    crf: int = 18,
) -> Path:
    """Render ``[t_start, t_end)`` to a video-only H.264 mp4 using parallel Chromium pages."""
    tl = _load(timeline_path)
    fa = round(t_start * tl["fps"])
    fb = round((tl["duration"] if t_end is None else t_end) * tl["fps"])
    if fb <= fa:
        raise ValueError("empty frame range")
    workers = max(1, min(workers, fb - fa))
    step = -(-(fb - fa) // workers)
    ranges = [(s, min(s + step, fb)) for s in range(fa, fb, step)]
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    progress = _Progress(fb - fa)
    with tempfile.TemporaryDirectory(prefix="m2v-render-") as td:
        segs = [Path(td) / f"seg{i:02d}.mp4" for i in range(len(ranges))]
        with ThreadPoolExecutor(max_workers=len(ranges)) as ex:
            futs = [
                ex.submit(_render_range, tl, scale, a, b, s, crf, progress)
                for (a, b), s in zip(ranges, segs, strict=True)
            ]
            for fut in futs:
                fut.result()
        lst = Path(td) / "list.txt"
        lst.write_text("".join(f"file '{s}'\n" for s in segs))
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
             "-c", "copy", "-movflags", "+faststart", str(out_mp4)],
            check=True,
        )  # fmt: skip
    print(file=sys.stderr)
    return out_mp4


def have_chromium() -> bool:
    """True when Playwright and its Chromium are installed (tests skip otherwise)."""
    if shutil.which("ffmpeg") is None:
        return False
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            pw.chromium.launch().close()
        return True
    except Exception:
        return False


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Render a mafia2video timeline")
    ap.add_argument("timeline", type=Path)
    ap.add_argument("out", type=Path, help="mp4 path, or a directory with --stills")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--t-start", type=float, default=0.0)
    ap.add_argument("--t-end", type=float, default=None)
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--stills", type=float, nargs="+", help="render PNG stills at these times")
    a = ap.parse_args()
    if a.stills:
        for p in render_stills(a.timeline, a.stills, a.out, scale=a.scale):
            print(p)
    else:
        render_video(
            a.timeline, a.out, workers=a.workers, scale=a.scale, t_start=a.t_start,
            t_end=a.t_end, crf=a.crf,
        )  # fmt: skip
