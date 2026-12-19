# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
"""Picture-level checker for YINHEBMW P-frame grammar hypotheses (luma only)."""
import sys, os, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pdec import *

def deq_inter(l, QP):
    if l == 0: return 0
    a = (2*abs(l) + 1) * QP - (1 - QP % 2)
    return a if l > 0 else -a

def block_from_coefs(cs, QP, scan=ZZ):
    F = np.zeros(64); pos = -1
    for r, l in cs:
        pos += r + 1
        if pos > 63: break
        F[scan[pos]] = deq_inter(l, QP)
    return idct(F.reshape(8, 8))

def mc(ref, x, y, mvx, mvy, size=16):
    """half-pel bilinear prediction, edge-clamped."""
    H, W = ref.shape
    fx, fy = x*2 + mvx, y*2 + mvy
    ix, iy = fx >> 1, fy >> 1; hx, hy = fx & 1, fy & 1
    ys = np.clip(np.arange(iy, iy + size + 1), 0, H-1); xs = np.clip(np.arange(ix, ix + size + 1), 0, W-1)
    P = ref[np.ix_(ys, xs)]
    a = P[:size, :size]; b = P[:size, 1:size+1]; c = P[1:size+1, :size]; d = P[1:size+1, 1:size+1]
    if hx and hy: return (a + b + c + d + 2) // 4
    if hx: return (a + b + 1) // 2
    if hy: return (a + c + 1) // 2
    return a.copy()

def median_pred(MV, m):
    r, c = divmod(m, 22)
    A = MV.get(m-1) if c > 0 else None
    B = MV.get(m-22) if r > 0 else None
    C = MV.get(m-21) if (r > 0 and c < 21) else None
    if r == 0: return A or (0, 0)
    A = A or (0, 0); B = B or (0, 0); C = C or (0, 0)
    return tuple(sorted(v)[1] for v in zip(A, B, C))

def recon(s, L, ref, table, QP0=None, mvpred=True, scan=ZZ):
    """Returns (Y, per-MB list of (m, kind), parse result)."""
    recs = []; res = parseP(s, L, table=table, mbs=recs)
    QP = QP0 or int(s[:5], 2)
    Y = ref.copy(); MV = {}; out = []; LV = {}; QQ = {}
    for r in recs:
        if isinstance(r, tuple):
            MV[r[0]] = (0, 0); out.append((r[0], 'skip')); continue
        m = r['m']; row, col = divmod(m, 22); x, y = col*16, row*16
        if r['kind'].startswith('intra'):
            sc_ = dcscale(QP, True); DEF = (1024 + sc_//2) // sc_
            for b in range(4):
                dc, cs, ap = r['blocks'][b]
                bx, by = col*2 + (b & 1), row*2 + (b >> 1)
                A = LV.get((bx-1, by), DEF); B = LV.get((bx-1, by-1), DEF); C = LV.get((bx, by-1), DEF)
                left = not (abs(A - B) < abs(B - C))
                LV[(bx, by)] = lv = (A if left else C) + dc
                sc = (AV if left else AH) if ap else ZZ
                Fq = np.zeros(64, dtype=int); pos = 0
                for run, lev in cs:
                    pos += run + 1
                    if pos < 64: Fq[sc[pos]] = lev
                Fq = Fq.reshape(8, 8)
                if ap:
                    nb = QQ.get((bx-1, by)) if left else QQ.get((bx, by-1))
                    if nb is not None:
                        if left: Fq[1:, 0] += nb[1:, 0]
                        else: Fq[0, 1:] += nb[0, 1:]
                QQ[(bx, by)] = Fq
                F = np.zeros((8, 8))
                for i2, j2 in zip(*np.nonzero(Fq)): F[i2, j2] = deq(int(Fq[i2, j2]), QP)
                F[0, 0] = lv * sc_
                Y[by*8:by*8+8, bx*8:bx*8+8] = np.clip(idct(F), 0, 255)
            out.append((m, 'intra')); MV[m] = (0, 0); continue
        dx, dy = r['mv'][0] if r['mv'] else (0, 0)
        if not r['mv']: MV[m] = (0, 0)
        if mvpred and r['mv']:
            px, py = median_pred(MV, m); mvx, mvy = px + dx, py + dy
            mvx = (mvx + 32) % 64 - 32; mvy = (mvy + 32) % 64 - 32
        else: mvx, mvy = dx, dy
        MV[m] = (mvx, mvy)
        pred = mc(ref, x, y, mvx, mvy).astype(float)
        for b in range(4):
            cs = r['blocks'][b][1]
            if cs:
                by, bx = (b >> 1)*8, (b & 1)*8
                pred[by:by+8, bx:bx+8] += block_from_coefs(cs, QP, scan)
        Y[y:y+16, x:x+16] = np.clip(pred, 0, 255)
        out.append((m, r['kind']))
    return Y, out, res

if __name__ == '__main__':
    fr = frames264(os.environ['YH_REF264'])
    G = [gt_frame('gt_0_11.yuv', i)[0] for i in range(12)]
    T = eval(sys.argv[1]) if len(sys.argv) > 1 else PTYPE
    for i in (2, 4, 6, 1, 3):
        s, _, _ = bits(fr[i]); L = len(s.rstrip('0'))
        for mvp in (True, False):
            Y, out, res = recon(s, L, G[i-1], T, mvpred=mvp)
            line = ''
            for m, k in out:
                r, c = divmod(m, 22)
                e = np.abs(Y[r*16:r*16+16, c*16:c*16+16] - G[i][r*16:r*16+16, c*16:c*16+16]).mean()
                e0 = np.abs(G[i-1][r*16:r*16+16, c*16:c*16+16] - G[i][r*16:r*16+16, c*16:c*16+16]).mean()
                line += '.' if k == 'skip' else ('+' if e < e0*0.7 and e < 6 else ('=' if e <= e0 + 1 else '-'))
            print(i, 'mvpred' if mvp else 'rawmv', res[:2], line[:120])
