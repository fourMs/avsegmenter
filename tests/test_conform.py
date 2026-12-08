import numpy as np
import pytest

from avsegmenter import conform


def test_remap_moves_programme_time_into_the_joined_file():
    m = {"windows": [{"window": [100.0, 110.0], "file_start": 0.0},
                     {"window": [500.0, 512.0], "file_start": 10.0}]}
    assert conform.remap(105.0, m) == 5.0
    assert conform.remap(500.0, m) == 10.0
    assert conform.remap(512.0, m) == 22.0
    with pytest.raises(ValueError):
        conform.remap(300.0, m)


def test_match_finds_the_shift_and_refuses_the_wrong_one():
    rng = np.random.default_rng(0)
    cam = rng.normal(size=(60, conform.H, conform.W)).astype(np.float32)
    prog = cam[7:37]                                   # programme frame i is camera frame i + 7
    good = np.nanmean(conform.match(prog, cam, 7))
    bad = np.nanmean(conform.match(prog, cam, 9))
    assert good > 0.99 and bad < 0.1


def test_match_leaves_padding_unmatched():
    cam = np.full((20, conform.H, conform.W), np.nan, np.float32)
    cam[10:] = np.random.default_rng(1).normal(size=(10, conform.H, conform.W))
    r = conform.match(cam[10:20], cam, 0)
    assert np.isnan(r[:10]).all()


def test_args_inputs_numbers_the_inputs():
    from avsegmenter.highlights import args_inputs
    assert args_inputs(["-loop", "1", "-i", "a.jpg", "-ss", "3", "-i", "b.mp4"]) == ["a.jpg", "b.mp4"]
