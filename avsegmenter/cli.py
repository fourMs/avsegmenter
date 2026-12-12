from __future__ import annotations
import argparse, os
from pathlib import Path
from .config import Config
from .pipeline import run


def _subcommand(argv) -> int | None:
    """``avsegmenter add-tier|add-track|refresh|cut OUT ...``: work on an analysis folder without
    re-running it."""
    import json, sys
    from pathlib import Path
    from . import research, export
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in ("add-tier", "add-track", "refresh", "cut", "captions", "highlights"):
        return None
    if args[0] == "cut":
        return _cut(args[1:])
    if args[0] == "captions":
        return _captions(args[1:])
    if args[0] == "highlights":
        return _highlights(args[1:])
    sp = argparse.ArgumentParser(prog=f"avsegmenter {args[0]}")
    sp.add_argument("out", help="the analysis folder")
    if args[0] in ("add-tier", "add-track"):
        sp.add_argument("file", help="ELAN .eaf / ELAN tab export / CSV (add-tier) or CSV time,value (add-track)")
        sp.add_argument("--id", default=None); sp.add_argument("--label", default=None); sp.add_argument("--author", default=None)
    if args[0] == "add-track":
        sp.add_argument("--unit", default=None); sp.add_argument("--hop", type=float, default=1.0)
    sp.add_argument("--metadata", default=None, help="the curated overlay, where it does not sit in the analysis folder")
    a = sp.parse_args(args[1:])
    out = Path(a.out)
    if args[0] == "add-tier":
        ids = research.add_tier(out, Path(a.file), a.id, a.label, a.author); print("added tiers:", ", ".join(ids))
    elif args[0] == "add-track":
        if not a.id:
            sp.error("--id is required for add-track")
        print("added track:", research.add_track(out, Path(a.file), a.id, a.label, a.unit, a.hop, a.author))
    data = json.loads((out / "segments.json").read_text())
    data["research"] = research.research_block(data, out)
    export.write_json(data, out / "segments.json")
    export.write_player(data, out / "player.html", data["video"].get("url") or data["video"]["file"])
    from .exports import write_all
    write_all(out, None, base_url=data.get("base_url"), with_checksum=False, curated_path=a.metadata, log=lambda *x: None)
    print(f"refreshed {out}/segments.json, player.html and export/")
    return 0


def _highlights(args) -> int:
    """``avsegmenter highlights OUT``: choose excerpts into highlights.json, then cut them as one video.

    The choice is written first and can be edited; an edited file (``"edited": true``) is never
    overwritten, and ``--render-only`` cuts it as it stands."""
    import json
    from . import highlights as hl, mastering
    sp = argparse.ArgumentParser(prog="avsegmenter highlights")
    sp.add_argument("out", help="the analysis folder")
    sp.add_argument("--video", default=None, help="the recording to cut from (default: the one the analysis names)")
    sp.add_argument("--file", default=None, help="the spans (default: <out>/highlights.json)")
    sp.add_argument("--output", default=None, help="the video (default: <out>/../highlights.mp4)")
    sp.add_argument("--total", type=float, default=90.0, help="target length in seconds, before crossfades")
    sp.add_argument("--excerpt", type=float, default=9.0, help="seconds per piece")
    sp.add_argument("--solo", type=float, default=14.0, help="seconds for a piece with named performers")
    sp.add_argument("--finale", type=float, default=16.0, help="seconds of the last piece's ending")
    sp.add_argument("--pieces", default=None, help='JSON {"pieces": {"<index>": "<act>"}} naming the pieces by hand; pieces not listed are left out')
    sp.add_argument("--programme", default=None, help="running order (.json or .docx), for the performers of each act named in --pieces")
    sp.add_argument("--clips", default=None, help="a folder of files cut from the recording and named by title; names the pieces from them (writes <out>/pieces-from-clips.json) unless --pieces is given")
    sp.add_argument("--check", action="store_true", help="check the spans of highlights.json as they stand (no new choice): black picture and contact sheets in <out>/check; exit 1 if any span has black")
    sp.add_argument("--choose-only", action="store_true", help="write highlights.json and stop")
    sp.add_argument("--render-only", action="store_true", help="cut highlights.json as it stands")
    sp.add_argument("--segmented", action="store_true", help="render excerpt by excerpt with flat memory (automatic above 1080p or 10 excerpts)")
    sp.add_argument("--height", type=int, default=1080, help="picture height of the result (2160 for 4K from a conformed source)")
    sp.add_argument("--no-captions", action="store_true", help="no titles on the picture")
    sp.add_argument("--intro-image", default=None, help="a poster or title image for an opening card")
    sp.add_argument("--intro-line", action="append", default=[], help="a line of text on the opening card, repeatable; the first is the title")
    sp.add_argument("--intro-seconds", type=float, default=5.0)
    sp.add_argument("--fade-out", type=float, default=1.0, help="seconds of fade at the end (picture and sound), over the applause")
    sp.add_argument("--intro-sound-from", type=float, default=None, help="seconds into the recording where the opening card's sound starts (the hall before the music); silence if not given")
    sp.add_argument("--font", default=None, help="a .ttf or .otf for the titles (default: EB Garamond Italic where installed)")
    sp.add_argument("--target", type=float, default=-16.0, help="integrated loudness in LUFS")
    sp.add_argument("--no-hwaccel", action="store_true", help="decode and encode on the CPU")
    a = sp.parse_args(args)
    out = Path(a.out)
    data = json.loads((out / "segments.json").read_text())
    hfile = Path(a.file) if a.file else out / "highlights.json"
    if not (a.render_only or a.check):          # --check looks at the spans as they stand
        from . import programme as prog
        mapping = json.loads(Path(a.pieces).read_text()) if a.pieces else None
        if mapping is None and a.clips:
            from . import clips
            mapping = clips.name_from_folder(out, Path(a.clips))
            (out / "pieces-from-clips.json").write_text(json.dumps(mapping, indent=1, ensure_ascii=False))
            print(f"{len(mapping['pieces'])} pieces named from {a.clips}; rejected: {mapping['rejected'] or 'none'}")
        acts = prog.load_programme(Path(a.programme)) if a.programme else []
        h = hl.write(out, hfile, total_s=a.total, excerpt_s=a.excerpt, solo_s=a.solo, finale_s=a.finale,
                     mapping=mapping, acts=acts)
        for s in h["spans"]:
            print(f"  {s['start']:8.1f}-{s['end']:8.1f}  {s['title'][:50]:50s} {s['reason']}")
        print(f"{len(h['spans'])} spans, {h['total_s']} s, in {hfile}")
    video = Path(a.video) if a.video else Path(data["video"].get("url") or out.parent / data["video"]["file"])
    if a.check:
        if not video.exists():
            sp.error(f"cannot find the recording at {video}; pass --video")
        res = hl.check(video, json.loads(hfile.read_text())["spans"], out / "check")
        for r in res:
            print(f"  {r['span']:2d} {r['start']:8.1f}-{r['end']:8.1f}  {r['title'][:40]:40s} black: {r['black'] or 'none'}")
        print(f"contact sheets in {out / 'check'}")
        if any(r["black"] for r in res):
            return 1
    if a.choose_only or (a.check and not a.render_only):
        return 0
    if not video.exists():
        sp.error(f"cannot find the recording at {video}; pass --video")
    dest = Path(a.output) if a.output else out.parent / "highlights.mp4"
    intro = ({"image": a.intro_image, "lines": a.intro_line, "seconds": a.intro_seconds,
              "sound_from": a.intro_sound_from} if a.intro_image else None)
    # the one-graph render holds every excerpt's frames at once: above 1080p, or with more than
    # 10 excerpts (15 at 1080p passed 8 GB), render in pieces
    n_spans = len(json.loads(hfile.read_text())["spans"])
    fn = hl.render_segmented if (a.segmented or a.height > 1080 or n_spans > 10) else hl.render
    fn(video, hfile, dest, target=mastering.Target(i=a.target), captions=not a.no_captions,
       hwaccel=not a.no_hwaccel, intro=intro, font=a.font, fade_out=a.fade_out, height=a.height)
    return 0


def _captions(args) -> int:
    """``avsegmenter captions OUT ...``: a .vtt for each file cut out of the recording.

    The transcript is timed against the whole recording, so a part needs its cues shifted."""
    import json
    from . import captions as cap
    sp = argparse.ArgumentParser(prog="avsegmenter captions")
    sp.add_argument("out", help="the analysis folder")
    sp.add_argument("--index", default=None, help="JSON mapping each file to its start_s and end_s, or to spans [[start, end], ...] for a file joined from several, such as trim/parts.json")
    sp.add_argument("--span", action="append", default=[], metavar="NAME=START:END",
                    help="one span in seconds, repeatable, for files cut outside avsegmenter; START:END+START:END for a file joined from several spans")
    sp.add_argument("--part", action="append", type=int, default=[], help="a detected part, by index")
    sp.add_argument("--dir", default=None, help="where the .vtt files go (default: beside the index, else <out>/../trim)")
    sp.add_argument("--speakers", default="change", choices=["change", "always", "never"],
                    help="name a voice where it takes over (default), on every cue, or not at all")
    a = sp.parse_args(args)
    out = Path(a.out)
    spans, dest = {}, Path(a.dir) if a.dir else None
    if a.index:
        idx = json.loads(Path(a.index).read_text())
        for name, v in idx.items():
            if isinstance(v, dict) and ("start_s" in v or "spans" in v):
                spans[name] = v
            elif isinstance(v, dict) and "offset_s" in v:      # a trims_alignment.json
                spans[name] = {"start_s": v["offset_s"], "end_s": v["offset_s"] + v["duration_s"]}
        dest = dest or Path(a.index).parent
    for spec in a.span:                                     # NAME=START:END, or START:END+START:END joined
        name, _, times = spec.partition("=")
        spans[name] = {"spans": [[float(t.partition(":")[0]), float(t.partition(":")[2])] for t in times.split("+")]}
    if a.part:
        data = json.loads((out / "segments.json").read_text())
        for p in (data.get("parts") or []):
            if p.get("kind") == "part" and p.get("index") in a.part:
                spans[f"part-{p['index']}"] = {"start_s": p["start"], "end_s": p["end"]}
    if not spans:
        sp.error("nothing to do: give --index, --span or --part")
    n = cap.for_spans(out, spans, dest or out.parent / "trim", speakers=a.speakers)
    print(f"{len(n)} caption file(s), {sum(n.values())} cues")
    return 0


def _cut(args) -> int:
    """``avsegmenter cut OUT --video V``: one file per part, each levelled and brought to a target.

    Speech and music are treated differently, since a leveller that helps a panel ruins a crescendo;
    see ``avsegmenter.mastering``."""
    import json
    from . import mastering
    sp = argparse.ArgumentParser(prog="avsegmenter cut")
    sp.add_argument("out", help="the analysis folder")
    sp.add_argument("--video", default=None, help="the recording (default: the one the analysis names)")
    sp.add_argument("--dir", default=None, help="where the files go (default: <out>/../trim)")
    sp.add_argument("--target", type=float, default=-16.0, help="integrated loudness in LUFS (broadcast delivery: -23)")
    sp.add_argument("--true-peak", type=float, default=-1.5, help="ceiling in dBTP")
    sp.add_argument("--pad", type=float, default=0.0, help="seconds of air at each end of a part")
    sp.add_argument("--stem", default="", help="name to put in every filename, such as a surname")
    sp.add_argument("--no-hwaccel", action="store_true", help="decode on the CPU")
    sp.add_argument("--plain", action="store_true", help="no levelling anywhere, only the loudness gain")
    sp.add_argument("--no-captions", action="store_true", help="do not write a .vtt beside each file")
    a = sp.parse_args(args)
    out = Path(a.out)
    data = json.loads((out / "segments.json").read_text())
    video = Path(a.video) if a.video else (out.parent / data["video"]["file"])
    if not video.exists():
        sp.error(f"cannot find the recording at {video}; pass --video")
    if a.plain:
        mastering.LEVELLER = ""
    target = mastering.Target(i=a.target, tp=a.true_peak)
    dest = Path(a.dir) if a.dir else out.parent / "trim"
    idx = mastering.cut_parts(out, video, dest, target=target, pad_s=a.pad, stem=a.stem,
                              hwaccel=not a.no_hwaccel)
    if not a.no_captions:
        from . import captions as cap
        cap.for_spans(out, idx, dest)
    print(f"{len(idx)} part(s) in {dest}")
    return 0


def main(argv=None) -> int:
    rc = _subcommand(argv)
    if rc is not None:
        return rc
    ap = argparse.ArgumentParser(prog="avsegmenter", description="Segment a concert video into pieces / applause / talk.")
    ap.add_argument("video")
    ap.add_argument("-o", "--out", default=None, help="output directory (default: <video dir>/analysis)")
    ap.add_argument("--video-url", default=None, help="URL the web player should load the video from")
    ap.add_argument("--title", default=None)
    ap.add_argument("--profile", default="concert", choices=["concert", "talk"], help="concert: pieces; talk: speaker turns and parts (defence, seminar, panel)")
    ap.add_argument("--speakers", type=int, default=None, help="fix the number of speakers (default: clustering decides)")
    ap.add_argument("--diarize", default="auto", choices=["auto", "always", "never"], help="speaker turns: auto = when there is 5+ min of talk")
    ap.add_argument("--motion-tracks", action="store_true", help="force MGT motion tracks even for long high-resolution files")
    ap.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"])
    ap.add_argument("--whisper-python", default=None, help="interpreter that has faster-whisper installed")
    ap.add_argument("--whisper-model", default="large-v3")
    ap.add_argument("--language", default="no", help="spoken language code, or 'auto'")
    ap.add_argument("--acoustid-key", default=os.environ.get("ACOUSTID_API_KEY"))
    ap.add_argument("--programme", default=None, help="running order (.docx kjøreplan table or .json) to align pieces to")
    ap.add_argument("--metadata", default=None, help="JSON with license, privacy level (green|yellow|red) and known copyrights")
    ap.add_argument("--base-url", default=None, help="public URL of the folder the DAM serves the recording and exports from (IIIF ids)")
    ap.add_argument("--identifier", default=None, help="persistent identifier of the recording (URN/DOI/handle)")
    ap.add_argument("--bag", action="store_true", help="also write a BagIt bag for deposit")
    ap.add_argument("--no-checksum", action="store_true", help="skip SHA-256 of the video (slow on very large files)")
    ap.add_argument("--slides", action="store_true",
                    help="read the projected slides first (needs easyocr) and use the title cards as part boundaries and act names")
    ap.add_argument("--slide-crop", default=None, help="ffmpeg crop for the projection area (default: the middle of the upper half)")
    ap.add_argument("--skip", default="", help="comma list of stages to skip: video,speech,fingerprint,speakers,quality,features,export")
    a = ap.parse_args(argv)
    cfg = Config(profile=a.profile, n_speakers=a.speakers, diarize=a.diarize, device=a.device, whisper_model=a.whisper_model,
                 motion_budget=float("inf") if a.motion_tracks else 3e11,
                 whisper_language=None if a.language == "auto" else a.language, acoustid_key=a.acoustid_key)
    video = Path(a.video)
    out = Path(a.out) if a.out else video.parent / "analysis"
    if a.slides:
        from . import slides as slidesmod
        out.mkdir(parents=True, exist_ok=True)
        try:
            slidesmod.detect_slides(video, out, crop=a.slide_crop or slidesmod.CROP)
        except ImportError as exc:
            print(f"slides: {exc}")
    data = run(video, out, cfg, video_url=a.video_url, title=a.title, whisper_python=a.whisper_python,
               skip=set(filter(None, a.skip.split(","))), programme_path=a.programme, metadata_path=a.metadata)
    print(f"\n{len(data['pieces'])} pieces, {len(data['segments'])} segments -> {out}/player.html")
    if "export" not in set(filter(None, a.skip.split(","))):
        from .exports import write_all
        print("exports:")
        write_all(out, video, base_url=a.video_url.rsplit("/", 1)[0] if (a.video_url and not a.base_url) else a.base_url,
                  identifier=a.identifier, bag=a.bag, with_checksum=not a.no_checksum, curated_path=a.metadata)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
