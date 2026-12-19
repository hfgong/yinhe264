# research/

Exploratory Python used to reverse-engineer the format. It is kept as a record of the method (see `../NOTES.md`),
not as a polished library; the production decoder is `../src/yh264dec.c`.

| file | purpose |
|---|---|
| `yh.py` | container parsing, bit-order fix, VLC tables (parsed from `ffsrc/`), keyframe decoder |
| `pdec.py` | configurable P-frame parser (type table passed in as a dict) |
| `precon.py`, `recon3.py` | picture-level checker: reconstruct parsed MBs from the reference export's previous frame and compare |
| `probe.py`, `iprobe.py` | brute-force the layout of the first badly reconstructed MB |
| `vote.py` | learn type-table codes by voting over first-failure MBs across frames |
| `ifit.py`, `ifit3.py` | score / greedily refine candidate type tables in parallel |
| `psize.py` | parse-success rate by frame size over the archive |
| `pm.py` | MPEG-1/2 tables for testing alternative coefficient codes |
| `ffsrc/` | table files copied unmodified from FFmpeg (LGPL-2.1-or-later, headers retained) |

Inputs are read from environment variables (`YH_REF264`: a `.264` file that has a vendor MPEG-4 export;
`YH_DVR_ROOT`: a directory of `<date>/<camera>/*.264`) and from local data files (`gt_*.yuv` decoded from the
vendor export, `*.pkl` frame samples) that are not part of the repository.
