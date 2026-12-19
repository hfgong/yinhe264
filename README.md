# yinhe264

Decoder for the proprietary `YINHEBMW` ".264" recordings made by a 2007-era Chinese DVR / capture card
(likely Yinhe 银河天影). Despite the suffix, the video is **not H.264**: it is a vendor variant of
H.263/MPEG-4 Part 2, a sibling of FFmpeg's IMM4 ("Infinity") codec.

* `src/yh264dec.c` — fast C decoder → Y4M on stdout (`-a file.alaw` dumps the G.711 A-law audio, `-s` stats only).
* `research/` — Python reference parser + picture-level checker used to reverse-engineer the format.
* `tools/gen_tables.py` — generates `src/tables.h` from the research tables.
* `NOTES.md` — format description and the reverse-engineering method/lessons.

```
make
./build/yh264dec -a audio.alaw rec.264 | ffmpeg -i - -f alaw -ar 8000 -ac 1 -i audio.alaw ... out.mkv
```
Frames that fail to parse are concealed by repeating the previous picture until the next keyframe.

## License
LGPL-2.1-or-later (see `LICENSE`). `research/ffsrc/` contains table files copied from FFmpeg, which are
LGPL-2.1-or-later (copyright the FFmpeg authors, original headers kept); `src/tables.h` is generated from
them plus the vendor-specific tables found here. Everything else: Copyright (C) 2026 hfgong.
