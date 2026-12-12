"""Name the pieces of a recording from named clips that were cut out of it.

A band often keeps one file per song, cut by hand from the concert recording and named by title.
Those files say exactly which piece is which, better than a programme that changed on the night.
``place`` finds where a clip sits in the recording by cross-correlating onset-strength envelopes;
``name_pieces`` gives each detected piece the title of the clip that covers most of it.

The placement carries its own check. ``second_ratio`` is the best peak of the correlation over the
best peak more than ``away_s`` seconds from it: a clip cut from this recording stands far above
every other position (5.7 to 14.5 on two concerts of 2025), while a take of the same song from
another concert does not (1.0 to 1.6). A clip below ``min_ratio`` is reported and left unnamed.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict

import numpy as np
from scipy.signal import fftconvolve

SR, HOP = 22050, 220                     # about 100 envelope frames a second


def envelope(y: np.ndarray, sr: int = SR, hop: int = HOP, block_s: float = 300.0) -> np.ndarray:
    """Standardised onset-strength envelope, computed in blocks so that a concert of two hours
    needs a few hundred MB rather than the 5 GB of one STFT over the whole file."""
    import librosa
    block = int(block_s * sr) // hop * hop
    e = np.concatenate([librosa.onset.onset_strength(y=y[i:i + block], sr=sr, hop_length=hop)[:block // hop]
                        for i in range(0, len(y), block)])
    return (e - e.mean()) / (e.std() + 1e-9)


@dataclass
class Placement:
    title: str
    start: float
    end: float
    peak_ratio: float      # best peak over the median absolute correlation
    second_ratio: float    # best peak over the best peak more than away_s from it


def place(recording: np.ndarray, clip: np.ndarray, title: str, clip_seconds: float,
          fps: float = SR / HOP, away_s: float = 10.0) -> Placement:
    """Where ``clip`` (an envelope) sits in ``recording`` (an envelope at the same rate)."""
    if len(clip) > len(recording):
        raise ValueError(f"the clip {title!r} is longer than the recording")
    xc = fftconvolve(recording, clip[::-1], mode="valid")
    k = int(np.argmax(xc))
    away = np.abs(np.arange(len(xc)) - k) > away_s * fps
    second = float(xc[k] / (xc[away].max() + 1e-9)) if away.any() else float("inf")
    ratio = float(xc[k] / (np.median(np.abs(xc)) + 1e-9))
    s = k / fps
    return Placement(title, round(s, 2), round(s + clip_seconds, 2), round(ratio, 1), round(second, 2))


def name_pieces(pieces: list[dict], placed: list[Placement], min_share: float = 0.8,
                min_ratio: float = 3.0) -> dict:
    """A ``--pieces`` mapping: each piece takes the title of the clip covering at least
    ``min_share`` of it, among clips whose ``second_ratio`` is at least ``min_ratio``.
    Pieces no clip covers are left out, as ``apply_mapping`` expects."""
    good = [p for p in placed if p.second_ratio >= min_ratio]
    out = {}
    for pc in pieces:
        dur = pc["end"] - pc["start"]
        if dur <= 0 or not good:
            continue
        best = max(good, key=lambda c: min(pc["end"], c.end) - max(pc["start"], c.start))
        if (min(pc["end"], best.end) - max(pc["start"], best.start)) / dur >= min_share:
            out[str(pc["index"])] = best.title
    return {"pieces": out, "placements": [asdict(p) for p in placed],
            "rejected": [p.title for p in placed if p.second_ratio < min_ratio]}


MEDIA = (".mp4", ".mov", ".mkv", ".m4a", ".wav", ".flac", ".mp3")


def _decode(path, sr: int = SR) -> np.ndarray:
    import subprocess
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def name_from_folder(analysis, folder, min_share: float = 0.8, min_ratio: float = 3.0, log=print) -> dict:
    """Place every audio or video file in ``folder`` in the analysed recording (its cached
    ``audio.22050.npy``) and name the pieces of ``segments.json`` from them. The title is the
    file name without its extension; files with the same placement are reported as duplicates."""
    import json
    from pathlib import Path
    analysis, folder = Path(analysis), Path(folder)
    rec = envelope(np.load(analysis / "audio.22050.npy", mmap_mode="r"))
    placed = []
    for f in sorted(p for p in folder.iterdir() if p.suffix.lower() in MEDIA):
        y = _decode(f)
        p = place(rec, envelope(y), f.stem, len(y) / SR)
        log(f"  {p.start:8.1f}-{p.end:8.1f}  second peak x{p.second_ratio:<6}  {p.title}")
        placed.append(p)
    pieces = json.loads((analysis / "segments.json").read_text()).get("pieces", [])
    m = name_pieces(pieces, placed, min_share, min_ratio)
    seen = {}
    for p in placed:
        seen.setdefault((p.start, p.end), []).append(p.title)
    m["duplicates"] = [v for v in seen.values() if len(v) > 1]
    m["note"] = (f"Pieces named from the clips in {folder}: each clip placed by onset-envelope "
                 f"cross-correlation (avsegmenter.clips), a piece named after the clip covering at least "
                 f"{min_share:.0%} of it, clips with a second-peak ratio under {min_ratio} rejected.")
    return m
