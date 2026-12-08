"""A short highlights video from an analysed concert: one excerpt from each of the chosen pieces.

The choice is a judgement, so it is written down before anything is cut. ``choose`` scores every
window of a piece on measured features and writes the chosen spans to ``highlights.json``, where a
person can move, drop or add one; ``render`` cuts whatever that file says. Rerunning ``choose``
never overwrites a file that has been edited (``"edited": true``).

What a window is scored on, all from the analysis folder:

- loudness relative to its own piece (ambiscape's 8 Hz level track): the full band, not the quiet
  page turn;
- build: the level at the end of the window against its start, so an excerpt tends to arrive
  somewhere rather than fade;
- change: the novelty peaks ambiscape found inside the piece (``sub_boundaries``), since an
  entry, a key change or a solo starting is where a listener notices something new.

The scores are heuristics and say so in the file. A piece with named performers in the running
order (a soloist, a singing ensemble) is always included; its window is scored without the
loudness term, because a solo usually sits over a softer band. The last piece closes the video
with its final bars and the first seconds of applause.
"""
from __future__ import annotations
import json
import subprocess
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np

from . import mastering


@dataclass
class Span:
    piece: int
    title: str
    start: float
    end: float
    reason: str
    score: float | None = None
    caption: str = ""


def _level(analysis: Path) -> tuple[np.ndarray, np.ndarray]:
    """ambiscape's fast level track (dBFS, 8 Hz) on the recording's clock."""
    from .level import ambiscape_features
    F = ambiscape_features(analysis / "audio.wav", analysis, log=lambda *a: None)
    return np.asarray(F["t_fast"], float), np.asarray(F["fast_db"], float)


def _caption(pc: dict) -> str:
    plan = pc.get("plan") or {}
    title = plan.get("act") or pc.get("title") or ""
    who = plan.get("performers") or ""
    return f"{title} – {who}" if who else title


def _windows(t, db, start, end, length, step=1.0, margin=3.0):
    """Candidate windows inside [start + margin, end - margin], with level, build and mean level."""
    out = []
    a = start + margin
    while a + length <= end - margin:
        sel = (t >= a) & (t < a + length)
        v = db[sel]
        v = v[np.isfinite(v)]
        if v.size >= 8:
            third = max(1, v.size // 3)
            out.append((a, float(np.mean(v)), float(np.mean(v[-third:]) - np.mean(v[:third]))))
        a += step
    return out


def apply_mapping(pieces: list[dict], mapping: dict, acts: list[dict]) -> list[dict]:
    """Name the pieces by hand where the automatic match to the running order failed.

    ``mapping`` is ``{"pieces": {"<piece index>": "<act title>"}}``; a piece left out of it is
    dropped, since a person who has gone through the pieces has said which ones belong to the
    concert. The act's performers come from the running order."""
    by = {a.get("act"): a for a in acts}
    out = []
    for pc in pieces:
        name = mapping.get("pieces", {}).get(str(pc["index"]))
        if name is None:
            continue
        a = by.get(name, {})
        out.append(pc | {"title": name, "plan": {"act": name, "performers": a.get("performers", ""), "match": "by hand"}})
    return out


def choose(analysis: Path, total_s: float = 90.0, excerpt_s: float = 9.0, solo_s: float = 14.0,
           finale_s: float = 16.0, applause_s: float = 3.0, min_piece_s: float = 60.0,
           mapping: dict | None = None, acts: list[dict] | None = None) -> dict:
    """Score the pieces' windows and pick the spans. Returns the content of highlights.json."""
    data = json.loads((analysis / "segments.json").read_text())
    pieces = data.get("pieces", [])
    if mapping:
        pieces = apply_mapping(pieces, mapping, acts or [])
    pieces = [p for p in pieces if p["duration"] >= min_piece_s]
    if not pieces:
        raise ValueError("the analysis has no pieces long enough to take an excerpt from")
    t, db = _level(analysis)
    last = max(pieces, key=lambda p: p["start"])
    spans: list[Span] = []

    def best(pc, length, use_level=True):
        w = _windows(t, db, pc["start"], pc["end"], length)
        if not w:
            return None
        piece_med = float(np.nanmedian(db[(t >= pc["start"]) & (t < pc["end"])]))
        nov = [b for b in (pc.get("sub_boundaries") or [])]
        scored = []
        for a, lev, build in w:
            s = (lev - piece_med) / 6.0 if use_level else 0.0
            s += max(-1.0, min(1.0, build / 6.0))
            if any(a <= b <= a + length * 0.5 for b in nov):
                s += 0.5
            scored.append((s, a))
        s, a = max(scored)
        return a, round(s, 2)

    featured = [p for p in pieces if (p.get("plan") or {}).get("performers") and p is not last]
    others = [p for p in pieces if p not in featured and p is not last]
    for pc in featured:
        r = best(pc, solo_s, use_level=False)
        if r:
            spans.append(Span(pc["index"], pc["title"], r[0], r[0] + solo_s, "named performers in the running order; scored on build and change", r[1], _caption(pc)))
    # the finale: its last bars and the start of the applause
    end = float(last["end"])
    spans.append(Span(last["index"], last["title"], max(last["start"], end - finale_s), end + applause_s, "last piece: final bars and applause", None, _caption(last)))
    budget = total_s - sum(s.end - s.start for s in spans)
    cand = []
    for pc in others:
        r = best(pc, excerpt_s)
        if r:
            cand.append((r[1], pc, r[0]))
    for sc, pc, a in sorted(cand, key=lambda c: -c[0]):
        if budget < excerpt_s:
            break
        spans.append(Span(pc["index"], pc["title"], a, a + excerpt_s, "loudness, build and change within the piece", sc, _caption(pc)))
        budget -= excerpt_s
    spans.sort(key=lambda s: s.start)
    return {"source": data["video"].get("file"), "edited": False,
            "how": "Windows scored by avsegmenter.highlights (heuristic: level against the piece, build, novelty). Edit the spans and set edited to true; render cuts what is here.",
            "total_s": round(sum(s.end - s.start for s in spans), 1),
            "spans": [asdict(s) | {"start": round(s.start, 2), "end": round(s.end, 2)} for s in spans]}


def write(analysis: Path, out: Path, **kw) -> dict:
    """Write highlights.json unless an edited one is already there."""
    if out.exists() and json.loads(out.read_text()).get("edited"):
        return json.loads(out.read_text())
    h = choose(analysis, **kw)
    out.write_text(json.dumps(h, indent=1, ensure_ascii=False))
    return h


def _font() -> str | None:
    for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/Library/Fonts/Arial.ttf", "C:/Windows/Fonts/arial.ttf"):
        if Path(f).exists():
            return f
    return None


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\u2019").replace("%", "\\%")


def render_command(video: Path, spans: list[dict], out: Path, fade: float = 0.5, captions: bool = True,
                   height: int = 1080, hwaccel: bool = True, cq: int = 20, audio_filter: str = "") -> list[str]:
    """One ffmpeg call: each span as its own input, crossfaded into the next (picture and sound),
    with the piece's title in the lower left for its first seconds."""
    cmd = ["ffmpeg", "-hide_banner", "-v", "error", "-y"]
    for s in spans:
        cmd += (["-hwaccel", "cuda"] if hwaccel else []) + ["-ss", f"{s['start']:.2f}", "-to", f"{s['end']:.2f}", "-i", str(video)]
    font = _font() if captions else None
    fc, v_prev, a_prev, off = [], None, None, 0.0
    for i, s in enumerate(spans):
        v = f"[{i}:v]scale=-2:{height},fps=50,format=yuv420p,setpts=PTS-STARTPTS"
        if font and s.get("caption"):
            v += (f",drawtext=fontfile={font}:text='{_esc(s['caption'])}':x=h*0.05:y=h*0.88:fontsize=h*0.035"
                  f":fontcolor=white:box=1:boxcolor=black@0.45:boxborderw=12:enable='between(t,0.6,4.5)'")
        fc.append(v + f"[v{i}]")
        fc.append(f"[{i}:a]aresample=48000,asetpts=PTS-STARTPTS[a{i}]")
        dur = s["end"] - s["start"]
        if v_prev is None:
            v_prev, a_prev, off = f"v{i}", f"a{i}", dur
            continue
        off -= fade
        fc.append(f"[{v_prev}][v{i}]xfade=transition=fade:duration={fade}:offset={off:.2f}[vx{i}]")
        fc.append(f"[{a_prev}][a{i}]acrossfade=d={fade}[ax{i}]")
        v_prev, a_prev, off = f"vx{i}", f"ax{i}", off + dur
    fc.append(f"[{v_prev}]fade=t=in:d=0.4,fade=t=out:st={off - 0.8:.2f}:d=0.8[vout]")
    fc.append(f"[{a_prev}]afade=t=in:d=0.3,afade=t=out:st={off - 1.0:.2f}:d=1.0{',' + audio_filter if audio_filter else ''}[aout]")
    enc = (["-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", str(cq), "-b:v", "0"] if hwaccel
           else ["-c:v", "libx264", "-crf", str(cq - 2), "-preset", "slow"])
    return cmd + ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]"] + enc + \
        ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]


def render(video: Path, highlights: Path, out: Path, target: mastering.Target = mastering.Target(),
           captions: bool = True, hwaccel: bool = True, log=print) -> dict:
    """Cut the spans in highlights.json, then bring the result to the loudness target in a second
    pass on the sound only (the picture is copied). Music: a gain and a limiter that should not
    engage, as ``avsegmenter cut`` treats music."""
    h = json.loads(highlights.read_text())
    spans = h["spans"]
    tmp = out.with_suffix(".tmp.mp4")
    subprocess.run(render_command(video, spans, tmp, captions=captions, hwaccel=hwaccel), check=True)
    pre = mastering.prefilter("music", target)
    r = subprocess.run(mastering.measure_command(tmp, 0, 1e9, pre, target), capture_output=True, text=True, check=True)
    m = mastering.parse_measurement(r.stderr)
    subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-i", str(tmp), "-c:v", "copy",
                    "-af", f"{pre},{mastering._loudnorm(target, m)}", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", str(out)], check=True)
    tmp.unlink()
    log(f"  {out.name}: {len(spans)} excerpts, {h['total_s']} s before crossfades, measured {m['input_i']} LUFS")
    return {"file": out.name, "measured_lufs": float(m["input_i"]), "spans": len(spans)}
