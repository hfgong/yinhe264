# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
"""Find the first badly reconstructed MB in a frame, brute-force its layout, rank by picture fit + continuation."""
import sys, os, itertools, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from recon3 import *
GT = os.path.join(HERE, 'gt_0_199.yuv')
fr = frames264(os.environ['YH_REF264'])

def first_bad(s, L, ref, cur, T):
    recs = []; parseP(s, L, table=T, mbs=recs)
    R, out, res = recon3(s, L, ref, T)
    for (m, k), r in zip(out, recs):
        if k == 'skip': continue
        ey, ec = mb_err(R, cur, m); ey0, ec0 = mb_err(ref, cur, m)
        if ey > max(ey0 + 2, 4) or ec > max(ec0 + 2, 4): return r
    return None

def layouts():
    for k, dqpos, inv, cc, nmv in itertools.product(range(0, 7), ('none', 'before', 'after'), (1, 0), range(4), (1, 0, 4)):
        yield dict(k=k, dqpos=dqpos, inv=inv, cc=cc, nmv=nmv)

def try_layout(s, st, lay):
    p = st + 1 + lay['k']
    if lay['dqpos'] == 'before': p += 2
    y, p = vlc(s, p, CBPY)
    if y is None: return None
    if lay['inv']: y ^= 15
    if lay['dqpos'] == 'after': p += 2
    mvs = []
    for _ in range(lay['nmv']):
        a, p = mvd(s, p, 1); b, p2 = (None, p) if a is None else mvd(s, p, 1)
        if a is None or b is None: return None
        p = p2; mvs.append((a, b))
    blocks = []
    for b in range(6):
        coded = ((y >> (3-b)) & 1) if b < 4 else (lay['cc'] >> (b-4)) & 1
        cs = []
        if coded:
            cs, p = coefs(s, p, INTER)
            if cs is None: return None
        blocks.append(cs)
    return p, y, mvs, blocks

def mb_only_err(s, st, lay, m, ref, cur, MVpred):
    t = try_layout(s, st, lay)
    if t is None: return None
    p, y, mvs, blocks = t
    row, col = divmod(m, 22)
    mvx, mvy = (MVpred[0] + mvs[0][0], MVpred[1] + mvs[0][1]) if mvs else (0, 0)
    pred = mc(ref[0], col*16, row*16, mvx, mvy).astype(float)
    for b in range(4):
        if blocks[b]: pred[(b >> 1)*8:(b >> 1)*8+8, (b & 1)*8:(b & 1)*8+8] += block_from_coefs(blocks[b], int(s[:5], 2))
    e = np.abs(np.clip(pred, 0, 255) - cur[0][row*16:row*16+16, col*16:col*16+16]).mean()
    return p, e

def continuation(s, p_after, m, ref, cur, T):
    sub = s[:5] + '1'*(m+1) + s[p_after:]
    return good_run(sub, len(sub.rstrip('0')), ref, cur, T) - (m + 1)

if __name__ == '__main__':
    T = eval(sys.argv[1]); frames = [int(x) for x in sys.argv[2].split(',')]
    for i in frames:
        s, _, _ = bits(fr[i]); L = len(s.rstrip('0'))
        ref, cur = gt_frame(GT, i-1), gt_frame(GT, i)
        r = first_bad(s, L, ref, cur, T)
        if r is None: print(i, 'no bad MB'); continue
        m, st = r['m'], r['start']
        ey0 = np.abs(ref[0] - cur[0]).reshape(18,16,22,16).mean(axis=(1,3)).reshape(-1)[m]
        print(f'frame {i}: first bad MB {m} parsed as {r["kind"]},{r["c"]}; copy-err {ey0:.1f}; bits {s[st:st+48]}')
        cands = []
        for lay in layouts():
            o = mb_only_err(s, st, lay, m, ref, cur, (0, 0))
            if o is None: continue
            p, e = o
            if e > max(ey0 + 1.5, 3): continue
            cont = continuation(s, p, m, ref, cur, T)
            cands.append((cont, -e, s[st+1:st+1+lay['k']], lay, p - st))
        cands.sort(key=lambda x: (-x[0], -x[1]))
        for c in cands[:6]: print('   cont', c[0], 'err %.2f' % -c[1], 'prefix', c[2], c[3], 'len', c[4])
