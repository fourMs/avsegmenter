"""Draw the README header illustration, docs/img/avsegmenter_readme.png.

Run from the repository root with the project's environment, as a memory-capped user service since
the analysis takes about five minutes:

    systemd-run --user --unit=avsegmenter-readme -p MemoryHigh=8G -p MemoryMax=10G \\
        -p WorkingDirectory=$PWD .venv/bin/python scripts/generate_readme_illustration.py [--work DIR]

A 1920 x 1080 collage of axis-free panels, every one taken from avsegmenter's own run on public
material: MGT-python's example videos ``pianist.avi`` and ``dancer.avi``, joined with ffmpeg into one
recording with 14 s of black and silence between them, so that the segmentation finds two pieces.
The run skips the speech, speakers, fingerprint and export stages, which need models or keys that
the example does not call for.

- ``player.html``, rendered headless by Firefox in its dark mode: the video, and the timeline with
  camera-cut marks, the videogram and the waveform coloured by segment with the pieces numbered;
- ``motiongram.png`` of the whole recording;
- ``thumbs/``: the keyframe of the second piece, the dancer (the player shows the first);
- ``videogram_x.png``, MGT's videogram across the width, time running downwards;
- ``segments.json``: the parts, pieces and segments as bands in the player's colours, with the
  camera cuts;
- ``research.tracks`` from ``segments.json``: the curves of the advanced view, one lane each.

The work folder (the joined video, the analysis folder and the screenshot) is made under the home
folder, since Firefox is a snap and cannot read /tmp, and is deleted at the end unless ``--work``
names one. A kept work folder is reused: the analysis is not run again when its segments.json is
there.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "img" / "avsegmenter_readme.png"
EXAMPLES = pathlib.Path.home() / "github/MGT-python/musicalgestures/examples"
PROFILE = pathlib.Path.home() / "snap/firefox/common/avsegmenter-readme-profile"
GAP_S = 14  # longer than the concert profile's 10 s minimum silence, so the two pieces stay apart

W, H, MARGIN, GUT = 1920, 1080, 24, 14
BG, PANEL, INK, MUT = "#0b0f1a", "#111726", "#d7dbe6", "#8a93a8"
MONO = "DejaVu Sans Mono"
# the player's own colours (web/segments-player.js)
COLORS = {"music": "#3b82f6", "speech": "#f59e0b", "applause": "#10b981", "silence": "#64748b",
          "other": "#a855f7"}
TIER_COLORS = ["#e11d48", "#0ea5e9", "#84cc16", "#f97316", "#8b5cf6", "#14b8a6", "#eab308", "#ec4899"]
# the player's layout at a 1920 x 1080 window: the video box and the timeline stack
VIDEO_BOX = (410, 67, 1510, 697)
TIMELINE_BOX = (410, 805, 1510, 935)
CURVES = ["level_db", "loudness_m", "centroid_hz", "onset_rate", "qom", "mv_qom", "brightness",
          "saturation"]


def join_examples(pianist, dancer, dst):
    """pianist, GAP_S of black and silence, dancer: one 640 x 480, 30 fps recording."""
    fc = ("[0:v]scale=640:480,fps=30,setsar=1,format=yuv420p[v0];"
          "[1:v]scale=-2:480,pad=640:480:(ow-iw)/2:0,fps=30,setsar=1,format=yuv420p[v1];"
          "[2:v]format=yuv420p,setsar=1[vg];[0:a]aresample=44100[a0];[1:a]aresample=44100[a1];"
          "[v0][a0][vg][3:a][v1][a1]concat=n=3:v=1:a=1[v][a]")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(pianist), "-i", str(dancer),
                    "-f", "lavfi", "-t", str(GAP_S), "-i", "color=c=black:s=640x480:r=30",
                    "-f", "lavfi", "-t", str(GAP_S), "-i", "anullsrc=r=44100:cl=stereo",
                    "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
                    "-crf", "20", "-c:a", "aac", "-b:a", "192k", str(dst)], check=True)


def run_avsegmenter(video, analysis):
    subprocess.run([sys.executable, "-m", "avsegmenter", str(video), "-o", str(analysis),
                    "--profile", "concert", "--title", "MGT examples", "--video-url", f"../{video.name}",
                    "--skip", "speech,speakers,fingerprint,export", "--motion-tracks"], check=True)


def screenshot_player(analysis, png):
    """The player in its dark mode, through a copy of player.html that starts dark. The headless
    screenshot does not wait for a seek, so the video shows its opening frame."""
    page = analysis / "player_dark.html"
    html = (analysis / "player.html").read_text()
    assert "saved || 'light'" in html, "the player's theme switch has changed"
    page.write_text(html.replace("saved || 'light'", "saved || 'dark'"))
    PROFILE.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(["firefox", "--headless", "--no-remote", "--profile", str(PROFILE),
                        "--window-size=1920,1080", "--screenshot", str(png), page.as_uri()],
                       check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        shutil.rmtree(PROFILE, ignore_errors=True)
        page.unlink(missing_ok=True)


class Canvas:
    """A 1920 x 1080 figure with pixel-placed, axis-free panels."""

    def __init__(self):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.rcParams["font.family"] = MONO
        self.plt = plt
        self.fig = plt.figure(figsize=(W / 100, H / 100), dpi=100, facecolor=BG)

    def panel(self, x, y, w, h, label):
        ax = self.fig.add_axes([x / W, 1 - (y + h) / H, w / W, h / H], facecolor=PANEL)
        ax.set_axis_off()
        self.fig.text((x + 10) / W, 1 - (y + 8) / H, label, color="#c9cfdd", fontsize=10,
                      va="top", ha="left", zorder=10,
                      bbox=dict(fc=BG, ec="none", pad=2.0, alpha=0.6))
        return ax

    def image(self, x, y, w, h, label, img):
        ax = self.panel(x, y, w, h, label)
        ax.imshow(img, aspect="auto", interpolation="antialiased")
        return ax


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--work", help="keep the work files in this folder")
    ap.add_argument("--examples", default=str(EXAMPLES), help="folder with pianist.avi and dancer.avi")
    args = ap.parse_args(argv)

    from matplotlib.patches import FancyBboxPatch
    from PIL import Image

    home = pathlib.Path.home()
    work = pathlib.Path(args.work).resolve() if args.work else \
        pathlib.Path(tempfile.mkdtemp(prefix="avsegmenter-readme-", dir=home))
    work.mkdir(parents=True, exist_ok=True)
    try:
        # ---- data: avsegmenter's own run
        video = work / "examples.mp4"
        if not video.exists():
            ex = pathlib.Path(args.examples)
            join_examples(ex / "pianist.avi", ex / "dancer.avi", video)
        analysis = work / "analysis"
        if not (analysis / "segments.json").exists():
            run_avsegmenter(video, analysis)
        data = json.loads((analysis / "segments.json").read_text())
        shot = work / "player.png"
        if not shot.exists():
            screenshot_player(analysis, shot)
        dur = float(data["video"]["duration"])
        page = Image.open(shot).convert("RGB")
        assert page.size == (1920, 1080), page.size

        # ---- layout: the player on the left over the motiongram, the record on the right
        c = Canvas()
        plt = c.plt
        inner_h = H - 2 * MARGIN
        wl = VIDEO_BOX[2] - VIDEO_BOX[0]                    # the player's own width, 1:1
        xr = MARGIN + wl + GUT
        wr = W - MARGIN - xr
        hv = VIDEO_BOX[3] - VIDEO_BOX[1]
        ht = TIMELINE_BOX[3] - TIMELINE_BOX[1]
        hm = inner_h - hv - ht - 2 * GUT
        y_t = MARGIN + hv + GUT
        y_m = y_t + ht + GUT

        c.image(MARGIN, MARGIN, wl, hv, "player.html", np.asarray(page.crop(VIDEO_BOX)))
        c.image(MARGIN, y_t, wl, ht, "player.html timeline", np.asarray(page.crop(TIMELINE_BOX)))
        mg = np.asarray(Image.open(analysis / "motiongram.png").convert("L"))
        ax = c.panel(MARGIN, y_m, wl, hm, "motiongram.png")
        ax.imshow(mg, aspect="auto", cmap="magma", vmin=0, vmax=255)

        # right column: keyframe and videogram, bands, curves, run line
        wh = (wr - GUT) // 2
        hk = round(wh * 3 / 4)
        hb, box_h = 120, 44
        hr = inner_h - hk - hb - box_h - 3 * GUT
        y_b = MARGIN + hk + GUT
        y_r = y_b + hb + GUT
        y_x = y_r + hr + GUT

        thumb = data["pieces"][-1]["thumbnail"]
        for i, name in enumerate((thumb, "videogram_x.png")):
            img = np.asarray(Image.open(analysis / name).convert("RGB"))
            c.image(xr + i * (wh + GUT), MARGIN, wh, hk, name, img)

        ax = c.panel(xr, y_b, wr, hb, "segments.json")
        ax.set_xlim(0, dur)
        ax.set_ylim(0, 3.4)
        lanes = [(data["parts"], 2.3, lambda p: "#8fae76"),       # the player's dark accent
                 (data["pieces"], 1.3, lambda p: "#4cc9f0"),
                 (data["segments"], 0.3, lambda s: COLORS.get(s["kind"], "#888888"))]
        for items, y0, col in lanes:
            for s in items:
                ax.add_patch(plt.Rectangle((s["start"], y0), s["end"] - s["start"], 0.8,
                                           fc=col(s), ec=PANEL, lw=1.5, alpha=0.9))
        for t in (data.get("camera") or {}).get("cuts", []):
            ax.axvline(t, color="#ef4444", lw=1.5, ymin=0.05, ymax=0.95)
        ax.set_ylim(0, 3.7)

        ax = c.panel(xr, y_r, wr, hr, "research.tracks")
        tracks = {t["id"]: t for t in data["research"]["tracks"]}
        ids = [k for k in CURVES if k in tracks]
        ax.set_xlim(0, dur)
        ax.set_ylim(-0.3, len(ids) + 0.4)
        for i, k in enumerate(ids):
            t = tracks[k]
            v = np.array([np.nan if x is None else x for x in t["values"]], float)
            lo, hi = t.get("range") or (np.nanmin(v), np.nanmax(v))
            v = np.clip((v - lo) / ((hi - lo) or 1.0), 0, 1)
            x = np.arange(len(v)) * float(t.get("hop_s", 1.0))
            base = len(ids) - 1 - i
            col = TIER_COLORS[i % len(TIER_COLORS)]
            ax.fill_between(x, base, base + 0.85 * v, color=col, alpha=0.35, lw=0)
            ax.plot(x, base + 0.85 * v, color=col, lw=1.4)

        bx = c.fig.add_axes([xr / W, 1 - (y_x + box_h) / H, wr / W, box_h / H])
        bx.set_axis_off()
        bx.set_xlim(0, wr)
        bx.set_ylim(0, box_h)
        bx.add_patch(FancyBboxPatch((1, 1), wr - 2, box_h - 2,
                                    boxstyle="round,pad=0,rounding_size=8",
                                    fc="#1a2238", ec="#34406a", lw=1))
        bx.text(20, box_h / 2, "$", color=MUT, fontsize=16, va="center", ha="left")
        bx.text(44, box_h / 2, "avsegmenter concert.mp4 -o analysis", color=INK, fontsize=16,
                va="center", ha="left", fontweight="bold")

        OUT.parent.mkdir(parents=True, exist_ok=True)
        c.fig.savefig(OUT, dpi=100, facecolor=BG)
        plt.close(c.fig)
    finally:
        if not args.work:
            shutil.rmtree(work, ignore_errors=True)

    im = Image.open(OUT).convert("RGB")
    assert im.size == (W, H), im.size
    # 256 colours keep the file near 1 MB; the photographs dither well enough at this size
    im.quantize(256, dither=Image.FLOYDSTEINBERG).save(OUT, optimize=True)
    print(OUT, im.size, f"{OUT.stat().st_size / 1000:.0f} kB")


if __name__ == "__main__":
    main()
