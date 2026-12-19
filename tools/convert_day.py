#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
"""Convert one camera-day of YINHEBMW .264 files into a single AV1 MKV.

Each file is decoded with yh264dec and encoded as its own AV1 segment; the segments are then joined with the
ffmpeg concat demuxer, each placed at its real start time (gaps are kept in the timeline), with one chapter
per recording. Audio (8 kHz A-law) is kept as Opus only if any file of the day is not silent.

usage: convert_day.py --dec yh264dec --ffmpeg ffmpeg --out OUT.mkv --work WORKDIR file1.264 file2.264 ...
File names must be CCYYYYMMDDHHMMSS.264 (channel, date, start time).
"""
import argparse, datetime, json, os, re, subprocess, sys

FPS = 25
SILENT_DB = -60.0


def start_time(path):
    m = re.match(r'(\d\d)(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)(\d\d)\.264$', os.path.basename(path))
    if not m: raise SystemExit(f'unexpected file name: {path}')
    _, y, mo, d, h, mi, s = map(int, m.groups())
    return datetime.datetime(y, mo, d, h, mi, s)


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode: raise RuntimeError(f'{cmd[0]} failed ({r.returncode}): {r.stderr[-2000:]}')
    return r


def max_volume(ffmpeg, alaw):
    if os.path.getsize(alaw) == 0: return -200.0
    r = run([ffmpeg, '-hide_banner', '-nostdin', '-f', 'alaw', '-ar', '8000', '-ac', '1', '-i', alaw,
             '-af', 'volumedetect', '-f', 'null', '-'])
    m = re.search(r'max_volume: (-?[\d.]+|-inf) dB', r.stderr)
    return -200.0 if not m or m.group(1) == '-inf' else float(m.group(1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dec', required=True); ap.add_argument('--ffmpeg', required=True)
    ap.add_argument('--out', required=True); ap.add_argument('--work', required=True)
    ap.add_argument('--crf', default='32'); ap.add_argument('--preset', default='5')
    ap.add_argument('--threads', default='4')
    ap.add_argument('files', nargs='+')
    a = ap.parse_args()
    files = sorted(a.files, key=lambda f: (start_time(f), f))
    a.work = os.path.abspath(a.work); a.out = os.path.abspath(a.out)
    os.makedirs(a.work, exist_ok=True)

    # pass 1: decode statistics + audio
    info = []
    for i, f in enumerate(files):
        alaw = os.path.join(a.work, f'{i:04d}.alaw')
        r = run([a.dec, '-s', '-a', alaw, f])
        m = re.search(r'I (\d+) \(bad (\d+)\)\s+P (\d+) \(bad (\d+).*frames out (\d+)', r.stderr)
        nI, bI, nP, bP, nout = map(int, m.groups())
        info.append(dict(file=f, start=start_time(f), frames=nout, badI=bI, badP=bP, nP=nP, alaw=alaw,
                         vol=max_volume(a.ffmpeg, alaw)))
    info = [x for x in info if x['frames'] > 0]
    if not info: raise SystemExit('no decodable frames')
    keep_audio = max(x['vol'] for x in info) > SILENT_DB

    # pass 2: encode each file as a segment
    for i, x in enumerate(info):
        seg = os.path.join(a.work, f'{i:04d}.mkv'); x['seg'] = seg
        if os.path.exists(seg + '.done'): continue
        dec = subprocess.Popen([a.dec, x['file']], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        cmd = [a.ffmpeg, '-hide_banner', '-nostdin', '-y', '-f', 'yuv4mpegpipe', '-i', '-']
        if keep_audio:
            cmd += ['-f', 'alaw', '-ar', '8000', '-ac', '1', '-i', x['alaw'], '-map', '0:v', '-map', '1:a',
                    '-af', 'apad', '-c:a', 'libopus', '-b:a', '16k', '-shortest']
        cmd += ['-c:v', 'libsvtav1', '-preset', a.preset, '-crf', a.crf, '-g', '250',
                '-svtav1-params', f'lp={a.threads}', seg]
        r = subprocess.run(cmd, stdin=dec.stdout, capture_output=True, text=True)
        dec.stdout.close(); dec.wait()
        if r.returncode or dec.returncode: raise RuntimeError(f'encode failed for {x["file"]}: {r.stderr[-1500:]}')
        open(seg + '.done', 'w').close()

    # concat list with real-time placement, chapters
    t0 = info[0]['start']
    lst = os.path.join(a.work, 'concat.txt'); meta = os.path.join(a.work, 'chapters.txt')
    pos = 0.0
    with open(lst, 'w') as L, open(meta, 'w') as M:
        M.write(';FFMETADATA1\n')
        M.write(f'title={os.path.basename(a.out)[:-4]}\n')
        for i, x in enumerate(info):
            dur = x['frames'] / FPS
            # place at real start time if that does not overlap the previous segment
            want = (x['start'] - t0).total_seconds()
            if want > pos: pad = want - pos
            else: pad = 0.0
            if i and pad > 0:   # extend previous segment's slot to create the gap
                prev_slot = info[i - 1]['slot'] + pad
                info[i - 1]['slot'] = prev_slot
            x['slot'] = dur; x['at'] = pos + pad; pos = x['at'] + dur
        for x in info:
            L.write(f"file '{x['seg']}'\nduration {x['slot']:.3f}\n")
            M.write('[CHAPTER]\nTIMEBASE=1/1000\n'
                    f"START={int(x['at'] * 1000)}\nEND={int((x['at'] + x['frames'] / FPS) * 1000)}\n"
                    f"title={x['start']:%H:%M:%S} {os.path.basename(x['file'])}\n")
    tmp = a.out + '.part.mkv'
    run([a.ffmpeg, '-hide_banner', '-nostdin', '-y', '-f', 'concat', '-safe', '0', '-i', lst, '-i', meta,
         '-map', '0', '-map_metadata', '1', '-map_chapters', '1', '-c', 'copy', tmp])
    # verify frame count
    r = run([a.ffmpeg.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-select_streams', 'v:0', '-count_packets',
             '-show_entries', 'stream=nb_read_packets', '-of', 'csv=p=0', tmp])
    got = int(r.stdout.strip()); want = sum(x['frames'] for x in info)
    if got != want: raise RuntimeError(f'frame count mismatch: {got} != {want}')
    os.replace(tmp, a.out)
    summary = dict(out=a.out, files=len(info), frames=want, audio=keep_audio,
                   badP=sum(x['badP'] for x in info), nP=sum(x['nP'] for x in info),
                   badI=sum(x['badI'] for x in info), span_s=pos, recorded_s=want / FPS,
                   inputs=[os.path.basename(x['file']) for x in info])
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
