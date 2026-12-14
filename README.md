# avsegmenter

![A collage of avsegmenter outputs for two example recordings, a pianist and a dancer: the web player in dark mode with its timeline of camera cuts, videogram and waveform coloured by segment, a motiongram, the keyframe of the second piece, a videogram across the width, the parts, pieces and segments as bands with the camera cuts, and the research tracks of level, loudness, spectral centroid, onset rate, quantity of motion, motion vectors, brightness and saturation](docs/img/avsegmenter_readme.png)

Segment audio–video recordings of events (concerts, lectures, PhD defences, panels) into parts,
pieces, speaker turns and segments, describe each, and export a web player and standard archival
metadata. It runs locally, and nothing leaves the machine unless asked to.

Built on three toolboxes from the fourMs lab at the University of Oslo:
[musicalgestures (MGT)](https://github.com/fourMs/MGT-python),
[ambiscape](https://github.com/fourMs/ambiscape) and
[musiscape](https://github.com/fourMs/musiscape).

## Install

```bash
pip install -e .                       # plus the three toolboxes and their [ml] extras
pip install ultralytics speechbrain av # people detection, speaker turns, codec motion vectors
```

ffmpeg with Chromaprint must be on the path. Transcripts need an interpreter with faster-whisper,
passed with `--whisper-python`. A GPU makes the model stages fast; a CPU works, slower.

## Run

```bash
avsegmenter concert.mp4 -o analysis --programme kjoreplan.docx --metadata curated.json
avsegmenter cut analysis                  # one levelled file per part, with its own captions
avsegmenter highlights analysis --pieces pieces.json --programme acts.json
```

The analysis folder holds `segments.json` (everything found), `player.html` (a self-contained
player with the timeline), chapters and thumbnails, and `export/` with EBUCore, IIIF, schema.org,
PREMIS, JAMS and METS.

## Documentation

The [wiki](https://github.com/fourMs/avsegmenter/wiki) explains the options, the outputs, how parts
and pieces are found, cutting and captions, highlights, and what the analysis can and cannot tell.
Reference documents are in `docs/`, worked examples in `examples/`, and changes in `CHANGELOG.md`.

## Licence

MIT. Developed for the Department of Musicology, University of Oslo.
