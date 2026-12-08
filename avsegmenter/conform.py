"""Rebuild a vision-mixed programme from the cameras' own recordings, for chosen windows.

A streamed concert is recorded twice: the vision mixer's programme (the stream, often 1080p) and
each camera's card (often 4K). The programme holds the director's cuts; the cards hold the picture.
``conform`` puts the two together for a set of windows, so that highlights can be cut in the
cards' resolution while keeping the director's choice of shot and the programme's sound.

For each window it

1. reads the programme and every camera as small grey frames at the programme's frame rate,
   each camera on the programme's clock from a coarse offset (seconds, from the sound);
2. refines each camera's offset to the frame, from the frames themselves;
3. labels every programme frame with the camera whose frame matches it best, and keeps the
   programme itself where no camera matches (a still, a title, a third source);
4. cuts the runs from the sources at full resolution and lays the programme's sound under them.

The result is one file holding the windows back to back, and a map from programme time to file
time (:func:`remap`), so ``highlights`` can be rendered from it with ``--video``.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

W, H = 96, 54           # matching resolution: enough for framing, cheap to read


def frames(path: Path, start: float, dur: float, fps: float, hwaccel: bool = True) -> np.ndarray:
    """Grey frames, ``W`` x ``H``, from ``start`` for ``dur`` seconds at ``fps``. A start before the
    file's beginning is padded with empty frames so that index 0 is always ``start``."""
    pad = 0
    if start < 0:
        pad, dur, start = int(round(-start * fps)), dur + start, 0.0
    cmd = ["ffmpeg", "-v", "error"] + (["-hwaccel", "cuda"] if hwaccel else []) + \
          ["-ss", f"{start:.3f}", "-t", f"{max(dur, 0):.3f}", "-i", str(path),
           "-vf", f"fps={fps},scale={W}:{H}:flags=area,format=gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout if dur > 0 else b""
    x = np.frombuffer(raw, np.uint8).reshape(-1, H, W).astype(np.float32)
    if pad:
        x = np.concatenate([np.full((pad, H, W), np.nan, np.float32), x])
    return x


def _z(x: np.ndarray) -> np.ndarray:
    x = x.reshape(len(x), -1)
    m = x.mean(1, keepdims=True); s = x.std(1, keepdims=True) + 1e-6
    return (x - m) / s


def match(prog: np.ndarray, cam: np.ndarray, shift: int) -> np.ndarray:
    """Correlation of each programme frame with the camera frame ``shift`` frames later."""
    n = len(prog)
    c = cam[max(shift, 0): max(shift, 0) + n]
    p = prog[max(-shift, 0):][: len(c)]
    r = np.full(n, np.nan, np.float32)
    ok = np.isfinite(c).all(axis=(1, 2)) if len(c) else np.zeros(0, bool)
    if ok.any():
        rr = (_z(p[ok]) * _z(c[ok])).mean(1)
        idx = np.flatnonzero(ok) + max(-shift, 0)
        r[idx] = rr
    return r


def label(prog_file: Path, cameras: dict, start: float, end: float, fps: float = 50.0,
          search_s: float = 0.6, min_r: float = 0.6, min_run_s: float = 0.3) -> dict:
    """Which source the programme shows, frame by frame, over ``[start, end)``.

    ``cameras``: ``{name: {"file": path, "offset": s}}``, where programme time t is at
    ``t + offset`` in the camera's file. Returns the refined offsets, the per-frame labels and the
    runs ``[(name or "programme", t0, t1), ...]`` in programme time.
    """
    pad = search_s + 0.1
    prog = frames(prog_file, start, end - start, fps)
    out, R = {"offsets": {}, "r": {}}, {}
    for name, c in cameras.items():
        cam = frames(Path(c["file"]), start + c["offset"] - pad, end - start + 2 * pad, fps)
        base = int(round(pad * fps))
        best = None
        for k in range(-int(search_s * fps), int(search_s * fps) + 1):
            r = match(prog, cam, base + k)
            q = np.nanpercentile(r, 90) if np.isfinite(r).any() else -1      # the frames it is live on
            if best is None or q > best[0]:
                best = (q, k, r)
        out["offsets"][name] = round(c["offset"] + best[1] / fps, 4)
        out["r"][name] = round(float(best[0]), 3)
        R[name] = best[2]
    names = list(cameras)
    M = np.stack([np.nan_to_num(R[n], nan=-1) for n in names])
    lab = np.where(M.max(0) >= min_r, M.argmax(0), -1)
    # runs, with runs shorter than min_run_s (a dissolve, a flash) absorbed by their neighbour
    runs, i = [], 0
    while i < len(lab):
        j = i
        while j < len(lab) and lab[j] == lab[i]:
            j += 1
        runs.append([int(lab[i]), i, j]); i = j
    k = int(min_run_s * fps)
    changed = True
    while changed and len(runs) > 1:
        changed = False
        for q, (l, a, b) in enumerate(runs):
            if b - a < k:
                nb = q - 1 if q > 0 else q + 1
                runs[nb][1], runs[nb][2] = min(runs[nb][1], a), max(runs[nb][2], b)
                runs.pop(q); changed = True
                break
        merged = []
        for r in runs:
            if merged and merged[-1][0] == r[0]:
                merged[-1][2] = r[2]
            else:
                merged.append(r)
        runs = merged
    out["runs"] = [(names[l] if l >= 0 else "programme", round(start + a / fps, 4), round(start + b / fps, 4))
                   for l, a, b in runs]
    out["share"] = {n: round(float(np.mean(lab == i)), 3) for i, n in enumerate(names)}
    out["share"]["programme"] = round(float(np.mean(lab < 0)), 3)
    return out


def build(prog_file: Path, cameras: dict, windows: list, out: Path, fps: float = 50.0,
          height: int = 2160, cq: int = 19, log=print) -> dict:
    """Conform every window and join them into ``out``; write ``out``.json with the map."""
    parts, info, t_file = [], [], 0.0
    tmpdir = out.parent / (out.stem + "-parts"); tmpdir.mkdir(exist_ok=True)
    w = int(round(height * 16 / 9 / 2) * 2)
    for n, (a, b) in enumerate(windows):
        lab = label(prog_file, cameras, a, b, fps)
        cmd, fc = ["ffmpeg", "-v", "error", "-y"], []
        for i, (src, t0, t1) in enumerate(lab["runs"]):
            f, off = (prog_file, 0.0) if src == "programme" else (Path(cameras[src]["file"]), lab["offsets"][src])
            cmd += ["-ss", f"{t0 + off:.4f}", "-t", f"{t1 - t0:.4f}", "-i", str(f)]
            fc.append(f"[{i}:v]scale={w}:{height}:flags=lanczos,fps={fps},format=yuv420p,setpts=PTS-STARTPTS[v{i}]")
        k = len(lab["runs"])
        cmd += ["-ss", f"{a:.4f}", "-t", f"{b - a:.4f}", "-i", str(prog_file)]
        fc.append("".join(f"[v{i}]" for i in range(k)) + f"concat=n={k}:v=1:a=0[v]")
        part = tmpdir / f"{n:02d}.mp4"
        cmd += ["-filter_complex", ";".join(fc), "-map", "[v]", "-map", f"{k}:a",
                "-c:v", "hevc_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", str(cq), "-b:v", "0",
                "-c:a", "pcm_s24le", "-t", f"{b - a:.4f}", str(part.with_suffix(".mov"))]
        subprocess.run(cmd, check=True)
        parts.append(part.with_suffix(".mov"))
        info.append({"window": [a, b], "file_start": round(t_file, 4), **lab})
        log(f"  window {n + 1}/{len(windows)} {a:.1f}-{b:.1f}: " +
            ", ".join(f"{s} {v:.0%}" for s, v in lab["share"].items()) + f"; r {lab['r']}")
        t_file += b - a
    lst = tmpdir / "list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy",
                    str(out)], check=True)
    m = {"programme": str(prog_file), "cameras": cameras, "windows": info}
    out.with_suffix(".json").write_text(json.dumps(m, indent=1, ensure_ascii=False))
    return m


def remap(t: float, m: dict) -> float:
    """Programme time to time in the conformed file."""
    for w in m["windows"]:
        a, b = w["window"]
        if a - 1e-6 <= t <= b + 1e-6:
            return w["file_start"] + (t - a)
    raise ValueError(f"{t} s is in no conformed window")
