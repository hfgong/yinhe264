# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
"""YUV picture-level checker + type-table fit for YINHEBMW P-frames."""
import sys, os, itertools, pickle, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from precon import *

def cmv(v):
    # H.263 chroma vector: luma/2, quarter positions rounded to half-pel
    q = v // 2 if v >= 0 else -((-v) // 2)
    return q | (1 if v % 2 else 0) if v >= 0 else -((-q) | (1 if (-v) % 2 else 0))

PMODE = "mpeg4"
IGNORE_DQ = False
RECON = None
def intra_block(dc, cs, ap, LV, QQ, key, QP, luma):
    sc_ = dcscale(QP, luma); DEF = (1024 + sc_//2) // sc_
    pl, bx, by = key
    def get(k):
        if k in LV: return LV[k]
        if PMODE == 'recon' and RECON is not None and k[1] >= 0 and k[2] >= 0:
            P = RECON[{'Y': 0, 'U': 1, 'V': 2}[k[0]]]
            return int(round(P[k[2]*8:k[2]*8+8, k[1]*8:k[1]*8+8].mean() * 8 / sc_))
        return DEF
    A = get((pl, bx-1, by)); B = get((pl, bx-1, by-1)); C = get((pl, bx, by-1))
    left = not (abs(A - B) < abs(B - C))
    LV[key] = lv = (A if left else C) + dc
    sc = (AV if left else AH) if ap else ZZ
    Fq = np.zeros(64, dtype=int); pos = 0
    for run, lev in cs:
        pos += run + 1
        if pos < 64: Fq[sc[pos]] = lev
    Fq = Fq.reshape(8, 8)
    if ap:
        nb = QQ.get((pl, bx-1, by)) if left else QQ.get((pl, bx, by-1))
        if nb is not None:
            if left: Fq[1:, 0] += nb[1:, 0]
            else: Fq[0, 1:] += nb[0, 1:]
    QQ[key] = Fq
    F = np.zeros((8, 8))
    for i2, j2 in zip(*np.nonzero(Fq)): F[i2, j2] = deq(int(Fq[i2, j2]), QP)
    F[0, 0] = lv * sc_
    return np.clip(idct(F), 0, 255)

def recon3(s, L, ref, table):
    """ref = (Y,U,V). Returns ((Y,U,V), [(m,kind)], parse_result)."""
    recs = []; res = parseP(s, L, table=table, mbs=recs)
    QP = int(s[:5], 2)
    Y, U, V = (a.copy() for a in ref); MV = {}; out = []; LV = {}; QQ = {}
    for r in recs:
        if isinstance(r, tuple):
            MV[r[0]] = (0, 0); out.append((r[0], 'skip')); continue
        m = r['m']; row, col = divmod(m, 22); x, y = col*16, row*16
        if 'dq' in r and not IGNORE_DQ:
            QP = max(1, min(31, QP + {'00': -1, '01': -2, '10': 1, '11': 2}[r['dq']]))
        if r['kind'].startswith('intra') or r['kind'].startswith('I'):
            global RECON
            RECON = (Y, U, V)
            if PMODE == 'mbonly': LV.clear(); QQ.clear()
            for b in range(6):
                dc, cs, ap = r['blocks'][b]
                if b < 4:
                    bx, by = col*2 + (b & 1), row*2 + (b >> 1)
                    Y[by*8:by*8+8, bx*8:bx*8+8] = intra_block(dc, cs, ap, LV, QQ, ('Y', bx, by), QP, True)
                else:
                    P = U if b == 4 else V
                    P[row*8:row*8+8, col*8:col*8+8] = intra_block(dc, cs, ap, LV, QQ, ('UV'[b-4], col, row), QP, False)
            MV[m] = (0, 0); out.append((m, 'intra')); continue
        if r['mv']:
            px, py = median_pred(MV, m); dx, dy = r['mv'][0]
            mvx = (px + dx + 32) % 64 - 32; mvy = (py + dy + 32) % 64 - 32
        else: mvx = mvy = 0
        MV[m] = (mvx, mvy)
        pred = mc(ref[0], x, y, mvx, mvy).astype(float)
        for b in range(4):
            cs = r['blocks'][b][1]
            if cs: pred[(b >> 1)*8:(b >> 1)*8+8, (b & 1)*8:(b & 1)*8+8] += block_from_coefs(cs, QP)
        Y[y:y+16, x:x+16] = np.clip(pred, 0, 255)
        for b, P, R in ((4, U, ref[1]), (5, V, ref[2])):
            pc = mc(R, col*8, row*8, cmv(mvx), cmv(mvy), 8).astype(float)
            cs = r['blocks'][b][1]
            if cs: pc += block_from_coefs(cs, QP)
            P[row*8:row*8+8, col*8:col*8+8] = np.clip(pc, 0, 255)
        out.append((m, r['kind']))
    return (Y, U, V), out, res

def mb_err(A, B, m):
    r, c = divmod(m, 22)
    ey = np.abs(A[0][r*16:r*16+16, c*16:c*16+16] - B[0][r*16:r*16+16, c*16:c*16+16]).mean()
    eu = np.abs(A[1][r*8:r*8+8, c*8:c*8+8] - B[1][r*8:r*8+8, c*8:c*8+8]).mean()
    ev = np.abs(A[2][r*8:r*8+8, c*8:c*8+8] - B[2][r*8:r*8+8, c*8:c*8+8]).mean()
    return ey, max(eu, ev)

def good_run(s, L, ref, cur, T):
    R, out, res = recon3(s, L, ref, T)
    n = 0
    for m, k in out:
        if k != 'skip':
            ey, ec = mb_err(R, cur, m); ey0, ec0 = mb_err(ref, cur, m)
            if ey > max(ey0 + 2, 4) or ec > max(ec0 + 2, 4): break
        n += 1
    return n + (100 if res[2] else 0)
