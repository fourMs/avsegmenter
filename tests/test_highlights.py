from avsegmenter import highlights as hl


def test_mapping_names_pieces_and_drops_the_rest():
    pieces = [{"index": 1, "start": 0, "end": 49, "duration": 49}, {"index": 2, "start": 60, "end": 200, "duration": 140}]
    acts = [{"act": "Vidda", "performers": "Ludvig, trompet"}]
    out = hl.apply_mapping(pieces, {"pieces": {"2": "Vidda"}}, acts)
    assert [p["index"] for p in out] == [2]
    assert out[0]["plan"]["performers"] == "Ludvig, trompet"
    assert hl._caption(out[0]) == "Vidda – Ludvig, trompet"


def test_render_command_crossfades_every_join():
    spans = [{"start": 10, "end": 20, "caption": "A: b"}, {"start": 40, "end": 50, "caption": ""},
             {"start": 70, "end": 80, "caption": "C"}]
    cmd = hl.render_command("in.mp4", spans, "out.mp4", hwaccel=False)
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert fc.count("xfade=") == 2 and fc.count("acrossfade=") == 2
    assert cmd.count("-i") == 3
    assert "A\\: b" in fc                     # a colon in a title is escaped for drawtext
    assert "offset=9.50" in fc and "offset=19.00" in fc
