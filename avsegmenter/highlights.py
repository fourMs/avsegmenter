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


CLOSE_AREA = 0.18   #: a person box over this share of the frame is a close shot


def close_runs(analysis: Path, start: float, end: float, min_s: float) -> list[tuple[float, float]]:
    """Unbroken close shots inside [start, end): runs of seconds in which the largest person box
    covers more than CLOSE_AREA of the frame (persons.json, 1 frame a second). At a concert the
    director cuts to a close shot of a soloist while the solo is played, so these are where the
    soloist is in the picture and playing; a run ends at a cut back to the wide shot."""
    f = analysis / "persons.json"
    if not f.exists():
        return []
    frames = json.loads(f.read_text()).get("frames", [])
    runs, cur = [], None
    for fr in frames:
        t = float(fr["t"])
        if not start <= t < end:
            continue
        big = max([(b[2] - b[0]) * (b[3] - b[1]) for b in fr.get("boxes", [])] or [0.0])
        if big > CLOSE_AREA:
            cur = [t, t] if cur is None else [cur[0], t]
        elif cur is not None:
            runs.append(tuple(cur)); cur = None
    if cur is not None:
        runs.append(tuple(cur))
    return [(a, b + 1.0) for a, b in runs if b + 1.0 - a >= min_s]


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
        # The first close shot long enough: the soloist's entry, which is where the theme is stated.
        runs = close_runs(analysis, pc["start"], pc["end"], solo_s + 3.0)
        if runs:
            a = runs[0][0] + 2.0
            spans.append(Span(pc["index"], pc["title"], a, a + solo_s, "named performers: the first unbroken close shot, from 2 s in", None, _caption(pc)))
            continue
        r = best(pc, solo_s, use_level=False)
        if r:
            spans.append(Span(pc["index"], pc["title"], r[0], r[0] + solo_s, "named performers, no close shot found; scored on build and change", r[1], _caption(pc)))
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


def check(video: Path, spans: list[dict], out_dir: Path, black_s: float = 0.2, pix_th: float = 0.10,
          every_s: float = 2.0) -> list[dict]:
    """Look for black picture in every span and draw its contact sheet, before rendering.

    Black: ffmpeg ``blackdetect`` (``black_s`` seconds or more below ``pix_th``). The sheets are
    one frame every ``every_s`` seconds on a mid-grey ground, since on a black ground a black frame
    from the stream itself does not show. Returns one entry per span with the black stretches in
    recording time and the sheet's path."""
    import re
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    res = []
    for i, s in enumerate(spans, 1):
        a, d = float(s["start"]), float(s["end"]) - float(s["start"])
        err = subprocess.run(["ffmpeg", "-v", "info", "-hide_banner", "-ss", f"{a}", "-t", f"{d}", "-i", str(video),
                              "-vf", f"blackdetect=d={black_s}:pix_th={pix_th}", "-an", "-f", "null", "-"],
                             capture_output=True, text=True).stderr
        black = [(round(a + float(x), 2), round(a + float(y), 2))
                 for x, y in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)]
        n = int(d // every_s) + 1
        sheet = out_dir / f"sheet-{i:02d}.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{a}", "-t", f"{d}", "-i", str(video), "-vf",
                        f"fps={1 / every_s},scale=384:-2,pad=iw+8:ih+8:4:4:color=0x808080,"
                        f"tile={min(n, 5)}x{(n + 4) // 5}:color=0x808080", "-frames:v", "1", str(sheet)], check=True)
        res.append({"span": i, "title": s.get("title", ""), "start": a, "end": a + d, "black": black, "sheet": str(sheet)})
    return res


FONTS = ("/usr/share/fonts/truetype/ebgaramond/EBGaramond12-Italic.ttf",      # a book face suits a concert
         "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/Library/Fonts/Georgia Italic.ttf", "C:/Windows/Fonts/georgiai.ttf", "C:/Windows/Fonts/arial.ttf")


def _font(font: str | None = None) -> str | None:
    for f in ((font,) if font else ()) + FONTS:
        if Path(f).exists():
            return f
    return None


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\u2019").replace("%", "\\%")


def render_command(video: Path, spans: list[dict], out: Path, fade: float = 0.5, captions: bool = True,
                   height: int = 1080, hwaccel: bool = True, cq: int = 20, audio_filter: str = "",
                   intro: dict | None = None, font: str | None = None, fade_out: float = 1.0) -> list[str]:
    """One ffmpeg call: each span as its own input, crossfaded into the next (picture and sound),
    with the caption in the lower left while the excerpt plays. ``intro`` puts a card first:
    ``{"image": path, "lines": [...], "seconds": 6}``, the image (a poster) on the left and the lines
    beside it, over the sound of the first excerpt's opening."""
    cmd = ["ffmpeg", "-hide_banner", "-v", "error", "-y"]
    for s in spans:
        cmd += (["-hwaccel", "cuda"] if hwaccel else []) + ["-ss", f"{s['start']:.2f}", "-to", f"{s['end']:.2f}", "-i", str(video)]
    font = _font(font) if (captions or intro) else None
    w = int(round(height * 16 / 9 / 2) * 2)
    fc, v_prev, a_prev, off = [], None, None, 0.0
    if intro:
        n = len(spans); secs = float(intro.get("seconds", 6.0))
        cmd += ["-loop", "1", "-t", f"{secs:.2f}", "-i", str(intro["image"])]
        if intro.get("sound_from") is not None:     # the hall before the music, faded in under the card
            cmd += ["-ss", f"{float(intro['sound_from']):.2f}", "-t", f"{secs:.2f}", "-i", str(video)]
        else:
            cmd += ["-f", "lavfi", "-t", f"{secs:.2f}", "-i", "anullsrc=r=48000:cl=stereo"]
        v = (f"color=c=0x101418:s={w}x{height}:d={secs:.2f}:r=50[bg{n}];[{n}:v]scale=-2:{int(height * 0.86)},setsar=1[im{n}];"
             f"[bg{n}][im{n}]overlay=x=h*0.07:y=(H-h)/2:shortest=1")
        for k, line in enumerate(intro.get("lines", [])):
            size = 0.11 if k == 0 else 0.055
            y = 0.28 + (0 if k == 0 else 0.10 + 0.08 * k)
            v += (f",drawtext=fontfile={font}:text='{_esc(line)}':x=w*0.47:y=h*{y:.3f}:fontsize=h*{size}"
                  f":fontcolor=0xf3ead8")
        fc.append(v + f",format=yuv420p,fps=50,setpts=PTS-STARTPTS[v{n}]")
        fc.append(f"[{n + 1}:a]aresample=48000,asetpts=PTS-STARTPTS,afade=t=in:d={min(2.5, secs / 2):.2f}[a{n}]")
        v_prev, a_prev, off = f"v{n}", f"a{n}", secs
    for i, s in enumerate(spans):
        dur = s["end"] - s["start"]
        v = f"[{i}:v]scale=-2:{height},fps=50,format=yuv420p,setpts=PTS-STARTPTS"
        if captions and font and s.get("caption"):
            v += (f",drawtext=fontfile={font}:text='{_esc(s['caption'])}':x=h*0.05:y=h*0.87:fontsize=h*0.048"
                  f":fontcolor=0xf3ead8:box=1:boxcolor=black@0.35:boxborderw=14:shadowcolor=black@0.8:shadowx=2:shadowy=2"
                  f":alpha='if(lt(t,0.8),0,if(lt(t,1.6),t-0.8,if(gt(t,{dur - 1.4:.2f}),max(0,({dur - 0.6:.2f}-t)/0.8),1)))'")
        fc.append(v + f"[v{i}]")
        fc.append(f"[{i}:a]aresample=48000,asetpts=PTS-STARTPTS[a{i}]")
        if v_prev is None:
            v_prev, a_prev, off = f"v{i}", f"a{i}", dur
            continue
        off -= fade
        fc.append(f"[{v_prev}][v{i}]xfade=transition=fade:duration={fade}:offset={off:.2f}[vx{i}]")
        fc.append(f"[{a_prev}][a{i}]acrossfade=d={fade}[ax{i}]")
        v_prev, a_prev, off = f"vx{i}", f"ax{i}", off + dur
    fc.append(f"[{v_prev}]fade=t=in:d=0.4,fade=t=out:st={off - fade_out:.2f}:d={fade_out:.2f}[vout]")
    fc.append(f"[{a_prev}]afade=t=in:d=0.3,afade=t=out:st={off - fade_out:.2f}:d={fade_out:.2f}{',' + audio_filter if audio_filter else ''}[aout]")
    enc = (["-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", str(cq), "-b:v", "0"] if hwaccel
           else ["-c:v", "libx264", "-crf", str(cq - 2), "-preset", "slow"])
    return cmd + ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]"] + enc + \
        ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]


def render(video: Path, highlights: Path, out: Path, target: mastering.Target = mastering.Target(),
           captions: bool = True, hwaccel: bool = True, log=print, intro: dict | None = None,
           font: str | None = None, fade_out: float = 1.0, height: int = 1080) -> dict:
    """Cut the spans in highlights.json, then bring the result to the loudness target in a second
    pass on the sound only (the picture is copied). Music: a gain and a limiter that should not
    engage, as ``avsegmenter cut`` treats music."""
    h = json.loads(highlights.read_text())
    spans = h["spans"]
    tmp = out.with_suffix(".tmp.mp4")
    intro = intro or h.get("intro")
    subprocess.run(render_command(video, spans, tmp, captions=captions, hwaccel=hwaccel, intro=intro, font=font, fade_out=fade_out, height=height), check=True)
    pre = mastering.prefilter("music", target)
    r = subprocess.run(mastering.measure_command(tmp, 0, 1e9, pre, target), capture_output=True, text=True, check=True)
    m = mastering.parse_measurement(r.stderr)
    subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-i", str(tmp), "-c:v", "copy",
                    "-af", f"{pre},{mastering._loudnorm(target, m)}", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", str(out)], check=True)
    tmp.unlink()
    log(f"  {out.name}: {len(spans)} excerpts, {h['total_s']} s before crossfades, measured {m['input_i']} LUFS")
    return {"file": out.name, "measured_lufs": float(m["input_i"]), "spans": len(spans)}


def _clip_chains(video: Path, s: dict | None, intro: dict | None, height: int, font: str | None,
                 captions: bool, hwaccel: bool, base: int) -> tuple[list[str], str, str, float]:
    """Inputs and filter chains for one clip, an excerpt ``s`` or the opening card ``intro``, on
    the clip's own clock from 0. Returns (input args, video chain, audio chain, duration); the
    chains start at input ``base`` and carry no output label."""
    w = int(round(height * 16 / 9 / 2) * 2)
    if intro is not None:
        secs = float(intro.get("seconds", 6.0))
        args = ["-loop", "1", "-t", f"{secs:.2f}", "-i", str(intro["image"])]
        if intro.get("sound_from") is not None:
            args += ["-ss", f"{float(intro['sound_from']):.2f}", "-t", f"{secs:.2f}", "-i", str(video)]
        else:
            args += ["-f", "lavfi", "-t", f"{secs:.2f}", "-i", "anullsrc=r=48000:cl=stereo"]
        v = (f"color=c=0x101418:s={w}x{height}:d={secs:.2f}:r=50[bg{base}];[{base}:v]scale=-2:{int(height * 0.86)},"
             f"setsar=1[im{base}];[bg{base}][im{base}]overlay=x=h*0.07:y=(H-h)/2:shortest=1")
        for k, line in enumerate(intro.get("lines", [])):
            size = 0.11 if k == 0 else 0.055
            y = 0.28 + (0 if k == 0 else 0.10 + 0.08 * k)
            v += f",drawtext=fontfile={font}:text='{_esc(line)}':x=w*0.47:y=h*{y:.3f}:fontsize=h*{size}:fontcolor=0xf3ead8"
        v += ",format=yuv420p,fps=50,setpts=PTS-STARTPTS"
        a = f"[{base + 1}:a]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS,afade=t=in:d={min(2.5, secs / 2):.2f}"
        return args, v, a, secs
    dur = s["end"] - s["start"]
    args = (["-hwaccel", "cuda"] if hwaccel else []) + ["-ss", f"{s['start']:.2f}", "-to", f"{s['end']:.2f}", "-i", str(video)]
    v = f"[{base}:v]scale=-2:{height},fps=50,format=yuv420p,setpts=PTS-STARTPTS"
    if captions and font and s.get("caption"):
        v += (f",drawtext=fontfile={font}:text='{_esc(s['caption'])}':x=h*0.05:y=h*0.87:fontsize=h*0.048"
              f":fontcolor=0xf3ead8:box=1:boxcolor=black@0.35:boxborderw=14:shadowcolor=black@0.8:shadowx=2:shadowy=2"
              f":alpha='if(lt(t,0.8),0,if(lt(t,1.6),t-0.8,if(gt(t,{dur - 1.4:.2f}),max(0,({dur - 0.6:.2f}-t)/0.8),1)))'")
    a = f"[{base}:a]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS"
    return args, v, a, dur


def render_segmented(video: Path, highlights: Path, out: Path, target: mastering.Target = mastering.Target(),
                     captions: bool = True, hwaccel: bool = True, log=print, intro: dict | None = None,
                     font: str | None = None, fade_out: float = 1.0, height: int = 2160, fade: float = 0.5,
                     cq: int = 20) -> dict:
    """The same video as :func:`render`, made in pieces so that memory stays flat at any size.

    :func:`render` decodes every excerpt at once in one filter graph, which at 2160p holds more
    than 14 GB of frames. Here each excerpt's middle and each crossfade (the last ``fade`` seconds
    of one excerpt over the first of the next) is its own short encode, with at most two inputs,
    and the pieces are joined without re-encoding. Captions, fades and the opening card are the
    same as in :func:`render`; the result differs only by the encoder's own frame decisions.
    """
    h = json.loads(highlights.read_text())
    intro = intro or h.get("intro")
    font = _font(font) if (captions or intro) else None
    clips = ([("intro", None)] if intro else []) + [("span", s) for s in h["spans"]]
    tmpdir = out.with_suffix(".parts"); tmpdir.mkdir(exist_ok=True)
    enc = (["-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", str(cq), "-b:v", "0", "-g", "50", "-bf", "0"]
           if hwaccel else ["-c:v", "libx264", "-crf", str(cq - 2), "-preset", "slow", "-g", "50", "-bf", "0"])
    durs = [_clip_chains(video, s, intro if k == "intro" else None, height, font, captions, hwaccel, 0)[3] for k, s in clips]
    total = sum(durs) - fade * (len(clips) - 1)
    pieces, t_out = [], 0.0

    def seg(parts: list[tuple[int, float, float]], name: str, t_at: float):
        """Encode clip ``i`` from ``a`` to ``b`` (one part) or a crossfade of two parts."""
        args, fc = [], []
        for j, (i, a, b) in enumerate(parts):
            k, s = clips[i]
            ia, v, au, _ = _clip_chains(video, s, intro if k == "intro" else None, height, font, captions, hwaccel, len(args_inputs(args)))
            args += ia
            fc.append(f"{v},trim=start={a:.4f}:end={b:.4f},setpts=PTS-STARTPTS[v{j}]")
            fc.append(f"{au},atrim=start={a:.4f}:end={b:.4f},asetpts=PTS-STARTPTS[a{j}]")
        if len(parts) == 2:
            fc.append(f"[v0][v1]xfade=transition=fade:duration={fade}:offset=0[vv]")
            fc.append(f"[a0][a1]acrossfade=d={fade}[aa]")
        else:
            fc.append("[v0]null[vv]"); fc.append("[a0]anull[aa]")
        d = min(b - a for _, a, b in parts)
        vf, af = [], []
        if t_at < 0.4:
            vf.append("fade=t=in:d=0.4"); af.append("afade=t=in:d=0.3")
        if t_at + d > total - fade_out:
            st = max(0.0, total - fade_out - t_at)
            vf.append(f"fade=t=out:st={st:.3f}:d={fade_out:.2f}"); af.append(f"afade=t=out:st={st:.3f}:d={fade_out:.2f}")
        fc.append(f"[vv]{','.join(vf) or 'null'}[vout]"); fc.append(f"[aa]{','.join(af) or 'anull'}[aout]")
        p = tmpdir / f"{name}.mkv"
        subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y"] + args +
                       ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]"] + enc +
                       ["-c:a", "pcm_s16le", "-t", f"{d:.4f}", str(p)], check=True)
        pieces.append(p)
        return d

    for i, d in enumerate(durs):
        a = fade if i > 0 else 0.0
        b = d - fade if i < len(durs) - 1 else d
        t_out += seg([(i, a, b)], f"{i:02d}-body", t_out)
        if i < len(durs) - 1:
            t_out += seg([(i, d - fade, d), (i + 1, 0.0, fade)], f"{i:02d}-xfade", t_out)
        log(f"  piece {i + 1}/{len(durs)} done")
    lst = tmpdir / "list.txt"
    # absolute: ffmpeg's concat reads a relative entry against the list's folder, not the working directory
    lst.write_text("".join("file '" + str(Path(p).resolve()).replace("'", "'\\''") + "'\n" for p in pieces))
    joined = tmpdir / "joined.mkv"
    subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-c", "copy", str(joined)], check=True)
    pre = mastering.prefilter("music", target)
    r = subprocess.run(mastering.measure_command(joined, 0, 1e9, pre, target), capture_output=True, text=True, check=True)
    m = mastering.parse_measurement(r.stderr)
    subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", "-i", str(joined), "-c:v", "copy",
                    "-af", f"{pre},{mastering._loudnorm(target, m)}", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", str(out)], check=True)
    for p in pieces + [joined, lst]:
        p.unlink()
    tmpdir.rmdir()
    log(f"  {out.name}: {len(h['spans'])} excerpts, {round(total, 2)} s, measured {m['input_i']} LUFS (segmented)")
    return {"file": out.name, "measured_lufs": float(m["input_i"]), "spans": len(h["spans"]), "seconds": round(total, 2)}


def args_inputs(args: list[str]) -> list[str]:
    """The ``-i`` values in an ffmpeg argument list, to number the next input."""
    return [args[i + 1] for i, x in enumerate(args) if x == "-i"]
