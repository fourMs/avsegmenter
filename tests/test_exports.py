"""Standard exports from a small synthetic analysis folder: record, EBUCore, IIIF, schema.org, PREMIS, bag."""
import json
from pathlib import Path

import pytest
from lxml import etree

from avsegmenter import export
from avsegmenter.exports import build_record, write_all
from avsegmenter.exports.validate import validate_all, validate_bag, XSD_DIRS


@pytest.fixture
def analysis(tmp_path):
    a = tmp_path / "analysis"; a.mkdir(); (a / "thumbs").mkdir()
    video = tmp_path / "concert.mp4"; video.write_bytes(b"\x00" * 1024)
    segs = {
        "title": "Test concert", "profile": "concert", "generated": "2026-09-12T20:00:00",
        "video": {"file": "concert.mp4", "duration": 300.0, "tech": {"file": "concert.mp4", "container": "QuickTime / MOV", "size_bytes": 1024,
                  "duration_s": 300.0, "width": 1280, "height": 720, "fps": 30.0, "pix_fmt": "yuv420p", "bit_depth": 8, "video_codec": "H.264",
                  "audio_codec": "AAC", "sample_rate_hz": 44100, "channels": 2, "created": "2026-08-24T10:00:00Z"}},
        "tools": {"musicalgestures": "1.32.0", "ambiscape": "0.50.0", "musiscape": "0.11.0"}, "config": {"win_s": 4},
        "segments": [{"id": "seg-000", "kind": "speech", "start": 0.0, "end": 60.0, "duration": 60.0, "confidence": 0.9, "title": "Talk", "transcript": "Welcome"},
                     {"id": "seg-001", "kind": "music", "start": 60.0, "end": 280.0, "duration": 220.0, "confidence": 0.8, "title": "3. Menuett – A. B.", "piece_index": 1},
                     {"id": "seg-002", "kind": "applause", "start": 280.0, "end": 300.0, "duration": 20.0, "confidence": 0.5, "title": "Applause"}],
        "pieces": [{"id": "seg-001", "index": 1, "start": 60.0, "end": 280.0, "duration": 220.0, "title": "3. Menuett – A. B.",
                    "plan": {"nr": "3", "act": "Piano", "work": "Menuett", "composer": "Agathe Backer Grøndahl", "performers": "A. B."},
                    "performers": {"estimate": 1}, "ensemble": "solo piano", "instruments": [{"label": "Piano", "p": 0.7}], "genres": [{"label": "Classical music", "p": 0.1}],
                    "music": {"tempo_bpm": 120.0}, "camera": {"shots": 1}, "rights": {"acoustid_match": []}}],
        "camera": {"cuts": [150.0], "summary": {"still": 0.9, "moving": 0.1, "cut": 0.0}, "n_shots": 2},
        "metadata": {"license": "CC BY 4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/", "rights_holder": "IMV",
                     "privacy": {"level": "yellow", "reasons": ["audience visible"]}, "copyrights": [{"nr": "3", "work": "Menuett", "composer": "Agathe Backer Grøndahl", "status": "public domain"}]},
        "tracks": {"level_db": [-30.0] * 300}, "videogram": None, "summary": {"music": 220, "speech": 60, "applause": 20, "silence": 0, "other": 0},
    }
    (a / "segments.json").write_text(json.dumps(segs))
    (a / "chapters.vtt").write_text("WEBVTT\n"); (a / "player.html").write_text("<p>player</p>")
    (a / "curated.json").write_text(json.dumps({"title": "Semesterstartkonsert H26", "venue": "Salen", "date": "2026-08-24", "language": "no",
                                                 "people": [{"name": "A. B.", "role": "performer"}], "access": "open"}))
    return a


def test_record_merges_curated_over_automatic(analysis):
    rec = build_record(analysis, base_url="https://dam.example/imv/1")
    assert rec["descriptive"]["title"] == "Semesterstartkonsert H26" and rec["descriptive"]["venue"] == "Salen"
    assert rec["rights"]["access"] == "open" and rec["rights"]["license"] == "CC BY 4.0"
    assert rec["structural"]["items"][0]["instruments"][0]["id"] in (None, "/m/05r5c")
    assert "title" in rec["provenance"]["curated_fields"]
    assert rec["technical"]["sha256"] and len(rec["technical"]["sha256"]) == 64


def test_all_exports_are_written_and_well_formed(analysis):
    write_all(analysis, base_url="https://dam.example/imv/1", bag=True, log=lambda *a: None)
    out = analysis / "export"
    for name in ("record.json", "ebucore.xml", "manifest.json", "annotations.json", "schemaorg.json", "premis.xml", "validation.json"):
        assert (out / name).exists(), name
    eb = etree.parse(str(out / "ebucore.xml")); ns = {"e": "urn:ebu:metadata-schema:ebucore", "dc": "http://purl.org/dc/elements/1.1/"}
    assert eb.xpath("string(//e:title/dc:title)", namespaces=ns) == "Semesterstartkonsert H26"
    parts = eb.xpath("//e:part", namespaces=ns)
    assert any(p.get("typeLabel") == "piece" for p in parts) and any(p.get("typeLabel") == "segment:applause" for p in parts)
    assert eb.xpath("string(//e:part[@typeLabel='piece']/e:partStartTime/e:normalPlayTime)", namespaces=ns) == "00:01:00.000"
    m = json.loads((out / "manifest.json").read_text())
    assert m["type"] == "Manifest" and m["items"][0]["duration"] == 300.0 and len(m["structures"]) == 1
    assert m["structures"][0]["items"][0]["id"].endswith("#t=60.0,280.0")
    so = json.loads((out / "schemaorg.json").read_text())
    assert so["@type"] == "VideoObject" and so["hasPart"][0]["startOffset"] == 60.0
    pr = etree.parse(str(out / "premis.xml"))
    assert len(pr.xpath("//p:event", namespaces={"p": "http://www.loc.gov/premis/v3"})) == 3
    findings = validate_all(out)
    assert all(not [f for f in v if "not well-formed" in f or "missing" in f] for v in findings.values()), findings
    if any((d / "ebucore.xsd").exists() for d in XSD_DIRS):      # the venue goes into location/name, an element-only type
        assert findings["ebucore.xml"] == [], findings["ebucore.xml"]
    assert validate_bag(analysis / "bag") == []
    assert (analysis / "bag" / "data" / "concert.mp4").exists()


def _player_data(**over):
    d = {"title": "Public defence: a thesis", "video": {"file": "d.mp4", "duration": 60.0, "url": "../video/d.mp4"},
         "segments": [{"id": "seg-0", "start": 0, "end": 60.0, "kind": "speech"}], "pieces": [], "parts": [],
         "speakers": {}, "summary": {"speech": 60.0}, "captions": "captions.vtt"}
    d.update(over)
    return d


def test_player_does_not_ask_for_cors_on_a_relative_video(tmp_path):
    """crossorigin on a file:// page makes Firefox refuse the media; nothing in the player reads video pixels."""
    html = export.write_player(_player_data(), tmp_path / "p.html", "../video/d.mp4").read_text()
    assert "crossorigin" not in html


def test_player_asks_for_cors_on_a_remote_video(tmp_path):
    """A video served from another origin still needs the attribute for the text tracks."""
    html = export.write_player(_player_data(), tmp_path / "p.html", "https://example.org/d.mp4").read_text()
    assert 'crossorigin="anonymous"' in html


def test_caption_language_follows_the_transcript(tmp_path):
    """The caption track must not claim a language the transcript does not have."""
    html = export.write_player(_player_data(language="en"), tmp_path / "p.html", "d.mp4").read_text()
    assert 'kind="captions"' in html and 'srclang="en"' in html
    html = export.write_player(_player_data(), tmp_path / "p.html", "d.mp4").read_text()
    assert 'kind="captions"' in html and "srclang" not in html.split('kind="chapters"')[0]


def test_player_page_title_is_the_recording(tmp_path):
    """The browser tab names the recording, not the template it came from."""
    html = export.write_player(_player_data(), tmp_path / "p.html", "d.mp4").read_text()
    assert "<title>Public defence: a thesis</title>" in html
    assert "Concert segments" not in html


def test_curated_overlay_outside_the_analysis_folder(analysis, tmp_path):
    """The overlay may live beside the recording rather than in the analysis folder: an explicit path
    wins, the path the run recorded in segments.json is the fallback, and a missing explicit path
    is an error rather than an empty overlay."""
    (analysis / "curated.json").unlink()
    outside = tmp_path / "curated.json"
    outside.write_text(json.dumps({"title": "From outside", "venue": "Betong"}))
    assert build_record(analysis)["descriptive"]["venue"] is None
    rec = build_record(analysis, curated_path=outside)
    assert rec["descriptive"]["title"] == "From outside" and rec["descriptive"]["venue"] == "Betong"
    segs = json.loads((analysis / "segments.json").read_text()); segs["curated_source"] = str(outside)
    (analysis / "segments.json").write_text(json.dumps(segs))
    assert build_record(analysis)["descriptive"]["venue"] == "Betong"
    write_all(analysis, curated_path=outside, log=lambda *a: None)
    assert json.loads((analysis / "export" / "record.json").read_text())["descriptive"]["venue"] == "Betong"
    with pytest.raises(FileNotFoundError):
        build_record(analysis, curated_path=tmp_path / "missing.json")
