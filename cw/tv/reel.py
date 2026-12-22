"""Reel recorder: turns one fight into a vertical video (default 1080x1920) plus a caption file.

It does not screen-record. It plays the recorded episode through the same web page frame by frame
(advancing the page's clock by exactly 1/fps each time), takes a screenshot, and pipes the frames to
ffmpeg. That makes the video smooth and repeatable even on a slow machine; it just takes a few minutes.

Needs: ffmpeg on PATH, and `pip install playwright` + `playwright install chromium`.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Dict, Optional

from . import story
from .director import record_episode

WEB_INDEX = Path(__file__).resolve().parent / "web" / "index.html"


def _need(tool: str) -> str:
    p = shutil.which(tool)
    if not p:
        raise SystemExit(f"'{tool}' was not found. Install it first (Ubuntu: sudo apt install {tool}).")
    return p


def render_reel(red: str, blue: str, seed, out_dir: str = "reels", data_dir: str = "data", watch: str = "",
                target: float = 34.0, intro: float = 3.0, outro: float = 6.0, width: int = 1080,
                height: int = 1920, fps: int = 30, number: int = 1, quiet: bool = False,
                view: str = "story") -> Dict:
    ffmpeg = _need("ffmpeg")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("Playwright is missing. Run:  pip install playwright  &&  playwright install chromium")

    os.makedirs(out_dir, exist_ok=True)
    ep_dir = os.path.join(data_dir, "episodes")
    os.makedirs(ep_dir, exist_ok=True)
    name = f"{red}_vs_{blue}_{seed}"
    mp4, cap_path, ep_path = (os.path.join(out_dir, name + ".mp4"), os.path.join(out_dir, name + ".txt"),
                              os.path.join(ep_dir, name + ".json"))

    ep = record_episode(red, blue, seed, number, "reel", fit_seconds=target)
    with open(ep_path, "w", encoding="utf-8") as f:
        json.dump(ep, f, separators=(",", ":"))
    total = intro + ep["duration"] + outro
    n_frames = int(math.ceil(total * fps))
    if not quiet:
        print(f"episode: {ep['end']['head']} ({ep['duration']:.0f}s of action). rendering {n_frames} frames "
              f"at {width}x{height}...", flush=True)

    q = urllib.parse.urlencode({"mode": "reel", "render": "1", "watch": watch,
                                "view": "flat" if view in ("data", "flat") else "iso"})
    url = WEB_INDEX.as_uri() + "?" + q
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg", "-i", "-",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(fps),
           "-movflags", "+faststart", mp4]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    t0 = time.time()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.evaluate("([e, o]) => window.__cw.load(e, o)",
                          [ep, {"intro": intro, "hook": story.hook(red, blue), "watch": watch}])
            dt = 1.0 / fps
            for i in range(n_frames):
                page.evaluate("dt => window.__cw.advance(dt)", dt)
                proc.stdin.write(page.screenshot(type="jpeg", quality=92))
                if not quiet and i and i % (fps * 5) == 0:
                    done = i / n_frames
                    eta = (time.time() - t0) / done * (1 - done)
                    print(f"  {100 * done:3.0f}%  (about {eta:.0f}s left)", flush=True)
            browser.close()
            if errors:
                print("page errors:", errors[:3], file=sys.stderr)
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        proc.wait()
    if proc.returncode != 0:
        raise SystemExit("ffmpeg failed to write the video.")

    with open(cap_path, "w", encoding="utf-8") as f:
        f.write(story.caption(ep["result"], watch))
    if not quiet:
        print(f"done in {time.time() - t0:.0f}s: {mp4}\ncaption: {cap_path}", flush=True)
    return {"video": mp4, "caption": cap_path, "episode": ep_path, "seconds": total, "result": ep["result"],
            "head": ep["end"]["head"]}
