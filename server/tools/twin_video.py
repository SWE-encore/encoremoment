#!/usr/bin/env python3
"""Record the twin viewer (docs/twin/index.html) as an MP4 for slides.

    python3 server/tools/twin_video.py [--page docs/twin/index.html] [--out docs/twin/encore-twin.mp4]

Needs Playwright with a Chromium or Chrome browser and ffmpeg. Each frame is drawn at an exact simulated time
(window.twin.set), so the video does not depend on how fast this computer is.
"""

from __future__ import annotations

import argparse
import asyncio
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FPS = 30
# (scene, preset index, start s, end s, speed)  -- preset order is twin/system.py PRESETS
PLAN = [
    ("title", 0, 0, 0, 4.0),
    ("sim", 0, 0, 180, 6),     # V1 · home Wi-Fi
    ("sim", 2, 0, 180, 6),     # V2 · laptop
    ("sim", 1, 0, 180, 8),     # V1 · weak uplink
    ("sim", 4, 0, 180, 8),     # V1's models on a TV CPU
    ("sim", 3, 0, 180, 12),    # V2 · TV-class CPU
    ("summary", 0, 0, 0, 9.0),
]


async def record(page_path: Path, out: Path, browser_path: str | None) -> None:
    from playwright.async_api import async_playwright

    ffmpeg = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
         str(out)], stdin=subprocess.PIPE)
    async with async_playwright() as p:
        launch = {"args": ["--no-sandbox"]}
        if browser_path:
            launch["executable_path"] = browser_path
        browser = await p.chromium.launch(**launch)
        page = await browser.new_page(viewport={"width": 1920, "height": 1080})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(page_path.resolve().as_uri() + "?render=1", wait_until="load")
        await page.evaluate("document.fonts ? document.fonts.ready : null")
        canvas = page.locator("canvas")
        for scene, preset, start, end, speed in PLAN:
            if scene != "sim":
                await page.evaluate(f"window.twin.set({preset}, 0, '{scene}')")
                frame = await canvas.screenshot(type="jpeg", quality=92)
                for _ in range(int(speed * FPS)):
                    ffmpeg.stdin.write(frame)
                continue
            frames = int((end - start) / speed * FPS)
            for n in range(frames + 1):
                t = (start + n * speed / FPS) * 1000
                await page.evaluate(f"window.twin.set({preset}, {t}, 'sim', '×{speed:g}')")
                ffmpeg.stdin.write(await canvas.screenshot(type="jpeg", quality=92))
            # hold the last frame a moment so the outcome can be read
            last = await canvas.screenshot(type="jpeg", quality=92)
            for _ in range(int(1.5 * FPS)):
                ffmpeg.stdin.write(last)
            print(f"recorded preset {preset} at {speed}x", flush=True)
        await browser.close()
        if errors:
            print("page errors:", errors[:3])
    ffmpeg.stdin.close()
    ffmpeg.wait()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--page", type=Path, default=ROOT / "docs/twin/index.html")
    ap.add_argument("--out", type=Path, default=ROOT / "docs/twin/encore-twin.mp4")
    ap.add_argument("--browser", default=shutil.which("google-chrome") or shutil.which("chromium"))
    args = ap.parse_args()
    asyncio.run(record(args.page, args.out, args.browser))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
