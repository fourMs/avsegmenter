# Highlights of a concert

How a highlights video of one to two minutes is made from an analysed concert recording, as worked
out on the Christmas concert of three school bands in Uranienborg church on 8 December 2026
(`Aktiv/2026-12-08-Marching-band-stream/`, six versions before the one published). The steps are
general; the numbers in brackets are what that concert used.

## 1. What goes in

- The analysis folder of `avsegmenter` for the programme recording (the stream, or the merged
  cards), with its pieces and applause.
- `pieces.json`: the detected pieces named by hand from the printed programme and the spoken
  announcements. Write down, in its `note`, how each name was decided, since programmes change on
  the night (two songs swapped places at Uranienborg) and an encore repeats an earlier title.
- `programme.json`: the acts, with the soloists' full names and instruments as the programme gives
  them.
- A poster or title image for the opening card.

## 2. Choose

    avsegmenter highlights analysis --pieces pieces.json --programme programme.json --choose-only

writes `highlights.json`, one span per chosen piece, and stops. The rules built into the choice:

- Pieces shorter than 60 s are left out. The others compete for the remaining time, one window
  of `--excerpt` seconds each, scored on the level against the piece's median, the build in level
  across the window, and a change of section (a novelty boundary) in its first half; the best
  scores fill the budget.
- A piece with a named soloist always gets in, at `--solo` seconds (14 s by default; 11 s at
  Uranienborg, set by hand). The excerpt starts 2 s
  into the first unbroken close shot of the soloist: during a solo the director cuts to the
  soloist, and the first such close-up is where the solo entry is. The caption carries the full
  name and the instrument ("Vidda – Ludvig Lilaas-Skari, trompet") for the whole excerpt.
- The last piece comes last: its final bars and the start of the applause (`finale_s` 16 s plus
  3 s). At Uranienborg it was extended by hand to carry 12 s of applause, under a 5 s fade.
- Total length about `--total` seconds before crossfades (107 s for nine excerpts).

## 3. Check every excerpt before rendering

Nothing in the choice listens to whether the playing is good or looks at who is in the picture.
For every span:

1. Make a contact sheet of the span (one frame every 2 s) and look at it: is the soloist in the
   picture and playing, is the shot steady, is it the piece the caption says?
2. Listen to the soloists' excerpts. A missed note in an 11 s excerpt is what the family will hear.
   `tools/clean_solo.py` in the Uranienborg folder scores every 11 s window of a solo for
   steadiness of pitch (pYIN on the desk feed: voiced fraction, share of frames more than 35 cents
   off the nearest semitone, short broken notes) and lists the best windows. Check the winner's
   contact sheet too, since it must still be the close shot. [Toolbox item: move this into
   musiscape or avsegmenter as a function.]
3. A soloist the programme does not name gets no caption with a placeholder. Drop the excerpt or
   use the piece without a name; do not guess.

Edit `highlights.json` by hand for any change (start, end, caption, a span removed) and set
`"edited": true`, which stops a rerun of the choice from overwriting it. Put the reason in the
span's `reason` field.

## 4. Render

    avsegmenter highlights analysis --render-only \
      --intro-image poster.jpg --intro-line "Julekonsert" --intro-line "..." \
      --intro-sound-from 337 --fade-out 5 --output highlights-vN.mp4

- Opening card, 5 s: the poster on the left, the lines beside it in EB Garamond Italic, warm white.
  `--intro-sound-from` lays the hall's sound from a moment before the music (the audience settling)
  under the card, faded in; without it the card is silent.
- Crossfades of 0.5 s in picture and sound between excerpts; titles fade in and out within each.
- `--fade-out` sets the closing fade over the applause (5 s; the default 1 s cut the applause off).
- Loudness: measured after the cut and brought to -16 LUFS with a gain and a limiter that should
  not engage (`docs/loudness.md`).
- Number every render (`-v1`, `-v2`, ...), keep each until the next is approved, and copy the
  approved one to the drive with its checksum.

## 5. In the cameras' resolution

The stream is the vision mixer's programme, often 1080p, while the cameras record their own cards
in 4K. `avsegmenter.conform` rebuilds the programme from the cards for just the windows the
highlights need, keeping the director's cuts and the programme's sound:

1. Each camera is placed on the programme's clock from its sound (`alignment.json`; a camera with
   its own microphone needs a full cross-correlation, `tools/check_cam2.py`).
2. For each window, the programme and every camera are read as small grey frames at 50 fps; each
   camera's offset is refined to the frame, and every programme frame is labelled with the camera
   whose frame matches it (r of 0.998 to 1.000 at Uranienborg). Frames no camera matches keep the
   programme picture.
3. The shots are cut from the cards at full resolution, joined, and the programme's sound is laid
   under them. The windows go back to back in one file, with a map from programme time to file
   time.

`tools/conform_4k.py` in the Uranienborg folder is the worked example: it conforms the intro-sound
window and every span with 0.5 s of padding, writes `highlights-4k.json` with the spans remapped,
and the render is then

    avsegmenter highlights analysis --render-only --file analysis/highlights-4k.json \
      --video program4k.mov --height 2160 --intro-sound-from <remapped> ...

Above 1080p the render goes excerpt by excerpt (`render_segmented`, or `--segmented` at any
size): each excerpt's middle and each 0.5 s crossfade is its own short encode, and the pieces are
joined without re-encoding. The one-graph render decodes every excerpt at once; at 2160p it held
14 GB of frames, filled the swap and had to be stopped. The segmented render of the same cut
peaks at about 1 GB.

## 6. What went wrong once, so check it

- A camera started after the concert: camera 2 began 68 s in. Any comparison or conform must start
  after that.
- A camera's own microphone with automatic gain compresses the music (6.8 dB between L10 and L90,
  against 18.9 dB on the recorder beside it): use it to align, never as sound.
- The excerpt that "starts in the close shot" can start just as the picture cuts away, if the
  shot boundaries were read from a proxy at a low frame rate. Look at the sheet.
- Directions from ambiscape's `az` are in degrees; convert before any circular statistic
  (a slip here once reported a directed field as random).
