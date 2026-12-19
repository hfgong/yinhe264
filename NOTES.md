# Reverse-engineering an unknown video codec — lessons from the YINHEBMW `.264` DVR files

Written while decoding 2007-era Yinhe DVR recordings (352x288, 25 fps, no vendor software available).

## What worked, in order

1. **Peel the container first.** Find the chunk headers (here `00dc` video / `00db` A-law audio, AVI-like),
   per-frame length fields and flags. The length field's low bits flagged keyframes (len+1) vs P-frames (len+3).
   Keyframe spacing (every 100 frames) matched the vendor export's I-frames one-for-one.

2. **Get ground truth.** One file had the DVR's own MPEG-4 AVI export with the same frame count.
   Decoded pictures (block means, DC values) are the only way to tell a *right* parse from a lucky one.

3. **Fix the bit order before anything else.** The bitstream was MSB-first inside byte-swapped 32-bit words.
   Every frame then started with the same 5 bits (`00110` = quantizer 6), which is the tell that the order is right.

4. **Distrust the file suffix and the marketing.** "264" was not H.264. The keyframes were built from
   H.263/MPEG-4 Part 2 parts (MPEG-4 DC sizes and intra AC tables, H.263 CBPY) with small vendor twists.
   2006–07 Chinese DVRs often labelled in-house MPEG-4 derivatives as "H.264".

5. **Assume "standard parts, custom glue".** Vendors reuse standard VLC tables but change the
   macroblock-type code, element order, or add/remove a bit. Found here:
   - Keyframes: custom MB-type VLC `{1:cbpc0, 01:cbpc3, 001:cbpc1, 000:cbpc2}` (chroma bit0 = U),
     plus a per-block AC-prediction bit after the DC size (MPEG-4 puts one per macroblock).
   - P-frames: H.263-style COD skip bit, inverted CBPY, H.263 MVD table with 1 residual bit (f_code 2),
     H.263 inter TCOEF, and again a custom MB-type code (`1`, `0001`, `0010`, `00001` …).

6. **Use the success criterion "parse ends exactly at the end of the frame, with exactly N macroblocks".**
   Random grammars almost never land exactly on the end. This is a very strong, cheap test for brute force.

7. **Statistics that paid off**
   - Frame-size patterns (small/large alternation, keyframe period).
   - Fixed leading bits across all frames → header length and bit order.
   - **Find the most degenerate samples.** Scanning the whole archive for the *smallest* P-frames found
     frames that were a 5-bit header + exactly 396 `1` bits = "all macroblocks skipped". That proved the
     skip flag and the frame layout in one shot. Frames with one non-skipped macroblock then give that
     macroblock's bit string *exactly* (length = frame − header − 395). 15,000 such isolated macroblocks
     turned the guessing problem into fitting a grammar to labelled examples.
   - Group the isolated strings by prefix; a few prefixes cover almost everything. The constant
     prefix is the type code; the varying tail shows the element structure (e.g. a free last bit = sign).
   - Recognise standard codes in the tails (e.g. `0111s`, `00111s` = H.263 "last coefficient, run 0/1, level 1").

8. **Grow the grammar incrementally.** Parse slightly bigger frames with what is known, and tabulate the
   bits at the first failure point across hundreds of thousands of frames. The most common failure prefix
   is the next thing to learn.

## What wasted time

- **Brute-forcing whole-frame grammars before isolating single macroblocks.** Huge search spaces,
  and one unknown element derails the rest of the frame so nothing scores.
- **A harness bug:** ffmpeg's `ff_h263_inter_MCBPC` index layout is bit2 = intra, bit3 = DQUANT,
  bit4 = 4MV (not `index>>2` = type). Getting this wrong silently invalidated earlier searches.
  Unit-test helpers on a known-good stream first.
- Matching decoded content against the ground truth at random bit positions (too many chance matches
  in dark/flat areas).
- Looking for vendor DLLs on download sites needing accounts; online search found nothing for this format.

## Useful references

- ffmpeg sources for standard tables: `libavcodec/h263data.c`, `mpeg4data.h`, `mpeg12data.c`, `h263dec.c`.
- Forensic Focus, "Proprietary video formats — the quick start guide".
- SWGDE, techniques for recovering data from security DVRs (header alignment).
- FFmpeg-devel 2017 thread on a DVR MPEG-4 variant with a non-standard per-frame header.

## Status at the keyframe stage (historical; see the final tables below)

- Keyframes: fully decoded (`yh.py`, `decode_I`), mean error vs. the vendor export < 1 grey level.
- P-frames: skip flag, MV coding, CBPY and coefficient coding identified; macroblock-type table partly mapped.

## Update: picture-level oracle (2026-12-18)

- **Bug found in my own success test:** allowing a frame to "end early" let mis-synced parses pass.
  All-skip frames carry all 396 skip bits, so a valid parse must reach exactly 396 MBs at the frame end.
- **Parse length is not enough on busy frames.** Built `precon.py`: reconstruct each parsed MB from the
  vendor export's previous frame (median-predicted half-pel MV + H.263 inter dequant/IDCT, intra MBs with
  keyframe-style DC prediction) and compare with the export's current frame. The first MB that reconstructs
  worse than a plain copy marks the desync point exactly.
- Using it: MV + residual semantics and median MV prediction confirmed on the first ~40 MBs of busy frames.
  The first failure (frame 2, MB 18) is an unchanged MB coded with **no motion vector**, a type plain H.263
  lacks. Adding no-MV kinds raised the correctly-reconstructed run from 116 to 382 MBs over 10 test frames.
- Lesson: score hypotheses by *picture agreement*, and make every element kind (intra too) checkable, or the
  search drifts toward whatever goes unchecked.

## Update: P-frame syntax essentially solved (2026-12-18; type table superseded by the next section)

P-frame MB layout: COD bit ('1' = skip, copy co-located MB). Coded MB = '0' + type VLC:

| code | meaning |
|---|---|
| `1`    | inter, no chroma coded |
| `0001` | inter, U coded |
| `0000` | inter, V coded |
| `0010` | inter, U and V coded |
| `01`   | intra MB in exactly the keyframe syntax (custom chroma-type VLC, CBPY, per-block MPEG-4 DC size + AC-pred bit, intra TCOEF) |
| `0011` | rare; inter with 2-bit DQUANT (tentative) |

Inter MB: H.263 CBPY (inverted) → one MVD pair (H.263 mvtab + sign + 1 residual bit, f_code 2), median MV prediction
→ H.263 inter TCOEF with MPEG-4 escapes, H.263 dequant.

Results: reference recording 40/40 test frames parse exactly, 35/40 reconstruct consistently with the vendor export.
Random files: 95–100% of frames <1.6 KB parse exactly, 70–90% up to 2.8 KB, ~50% above 3 KB (long-tail codes left).

What cracked it:
1. The web lead **FFmpeg IMM4** (libavcodec/imm4.c, "Infinity CCTV codec"): same family — 32-bit byte swap,
   skip bit, H.263 CBPY/TCOEF, inter MBs without MV. Its structure suggested a small *complete* type table.
2. **Picture-evidence voting**: brute-force the first mis-reconstructed MB's layout per frame, vote across
   frames, adopt codes that raise the picture score. It found `0000`, completing the prefix code.
3. Testing rare codes on the frames where they occur (large frames), not on the bulk of small frames.


## Update: P-frame type table complete (2026-12-18)

The P-frame MB type code (after COD '0') is a complete prefix code; there is **no DQUANT**:

| code | MB |
|---|---|
| `1` | inter, no chroma | 
| `0001` | inter, U coded |
| `0000` | inter, V coded |
| `0010` | inter, U+V coded |
| `011` | intra, no chroma |
| `0101` | intra, U+V |
| `0100` | intra, U |
| `0011` | intra, V |

Intra MBs in P-frames: CBPY (not inverted), then the keyframe per-block syntax (DC-size VLC, AC-pred bit,
DC diff, intra TCOEF); DC prediction from intra neighbours in the same frame only, else default 1024/dc_scale.

Result on the reference recording: 3,796/3,796 P-frames parse (1 bad), mean PSNR-Y 40.4 dB vs the DVR's own
MPEG-4 export (min 33.3 dB). Most sample files: 0–3 % bad P-frames.

Lesson: a wrong guess ("0011 = DQUANT") silently corrupted *later* MBs via the QP-dependent intra DC default
(85 → 128); the trace of predictor values exposed it. Print the intermediate state, not just pass/fail.

## Converting to AV1
`tools/convert_day.py` decodes each recording, encodes it with SVT-AV1 and joins one camera-day into a single MKV
at real clock times, with a chapter per recording. With concealment, the remaining undecodable P-frames are a
fraction of a percent on typical files.
Lesson: ffmpeg `-shortest` truncated *video* when the A-law track was ~0.1 s short; pad audio with `apad`.
