import subprocess
import numpy as np
import pytest
from avsegmenter import clips, highlights as hl


def test_place_finds_the_clip_and_rejects_a_foreign_one():
    rng = np.random.default_rng(0)
    rec = rng.standard_normal(60_000)                  # 10 min of envelope at 100 frames a second
    own = clips.place(rec, rec[20_000:23_000].copy(), "own", 30.0, fps=100)
    assert abs(own.start - 200.0) < 0.02 and own.second_ratio > 3
    foreign = clips.place(rec, rng.standard_normal(3_000), "foreign", 30.0, fps=100)
    assert foreign.second_ratio < 1.5                  # the control: a clip not cut from this recording


def test_name_pieces_by_cover_and_drops_weak_placements():
    pieces = [{"index": 1, "start": 0, "end": 40}, {"index": 2, "start": 100, "end": 300},
              {"index": 3, "start": 400, "end": 600}]
    placed = [clips.Placement("A", 98, 305, 100.0, 8.0), clips.Placement("B", 400, 600, 20.0, 1.1)]
    m = clips.name_pieces(pieces, placed)
    assert m["pieces"] == {"2": "A"} and m["rejected"] == ["B"]


@pytest.mark.skipif(subprocess.run(["which", "ffmpeg"], capture_output=True).returncode, reason="needs ffmpeg")
def test_check_finds_black_and_draws_a_sheet(tmp_path):
    v = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=6", "-f", "lavfi",
                    "-i", "color=black:s=320x180:d=2", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=4",
                    "-filter_complex", "[0][1][2]concat=n=3:v=1", str(v)], check=True)
    res = hl.check(v, [{"start": 1, "end": 5, "title": "lit"}, {"start": 5, "end": 10, "title": "dark"}], tmp_path / "c")
    assert res[0]["black"] == []
    (a, b), = res[1]["black"]
    assert abs(a - 6) < 0.2 and abs(b - 8) < 0.2
    assert (tmp_path / "c" / "sheet-02.jpg").exists()


@pytest.mark.skipif(subprocess.run(["which", "ffmpeg"], capture_output=True).returncode, reason="needs ffmpeg")
def test_cli_check_leaves_the_spans_alone(tmp_path):
    import json
    from avsegmenter import cli
    v = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=6", str(v)], check=True)
    (tmp_path / "segments.json").write_text(json.dumps({"video": {"file": "v.mp4"}, "pieces": []}))
    spans = {"edited": False, "spans": [{"start": 1, "end": 3, "title": "A"}]}
    (tmp_path / "highlights.json").write_text(json.dumps(spans))
    assert cli._highlights([str(tmp_path), "--check", "--video", str(v)]) == 0
    assert json.loads((tmp_path / "highlights.json").read_text()) == spans
