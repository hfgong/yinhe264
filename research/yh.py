# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
# YINHEBMW .264 decoder library (I-frames solved; P-frames experimental)
import struct, re, os, numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
_src = open(os.path.join(HERE, 'ffsrc/h263data.c')).read() + open(os.path.join(HERE, 'ffsrc/mpeg4data.h')).read()

def arr(name, src=_src):
    m = re.search(re.escape(name) + r'\s*\[[^\]]*\](?:\[[^\]]*\])?\s*=\s*\{(.*?)\};', src, re.S)
    return [int(x, 0) for x in re.findall(r'-?0x[0-9a-fA-F]+|-?\d+', m.group(1))]

def rl(vlcname, runname, levname, lastidx):
    v = arr(vlcname); r = arr(runname); l = arr(levname); tab = {}
    for i in range(len(r)):
        tab[format(v[2*i], f'0{v[2*i+1]}b')] = (i >= lastidx, r[i], l[i])
    tab[format(v[2*len(r)], f'0{v[2*len(r)+1]}b')] = 'ESC'
    mx_l = {}; mx_r = {}
    for i in range(len(r)):
        k = i >= lastidx
        mx_l[(k, r[i])] = max(mx_l.get((k, r[i]), 0), l[i])
        mx_r[(k, l[i])] = max(mx_r.get((k, l[i]), 0), r[i])
    return tab, mx_l, mx_r

INTRA = rl('ff_mpeg4_intra_vlc', 'ff_mpeg4_intra_run', 'ff_mpeg4_intra_level', 67)
INTER = rl('ff_inter_vlc', 'ff_inter_run', 'ff_inter_level', 58)
cb = arr('ff_h263_cbpy_tab'); CBPY = {format(cb[2*i], f'0{cb[2*i+1]}b'): i for i in range(16)}
mv = arr('ff_mvtab'); MVT = {format(mv[2*i], f'0{mv[2*i+1]}b'): i for i in range(33)}
IMBTYPE = {'1': 0, '01': 3, '001': 1, '000': 2}       # intra MB type -> cbpc (bit1=U, bit0=V)
DCSIZE = {'011': 0, '11': 1, '10': 2, '010': 3, '001': 4, '0001': 5, '00001': 6, '000001': 7,
          '0000001': 8, '00000001': 9, '000000001': 10, '0000000001': 11, '00000000001': 12}

def vlc(s, p, t, maxl=14):
    for L in range(1, maxl + 1):
        c = s[p:p+L]
        if c in t: return t[c], p + L
    return None, p

def frames264(fn):
    d = open(fn, 'rb').read(); p = 64; fr = []
    while p + 8 <= len(d):
        if d[p:p+4] == b'00dc':
            ln, = struct.unpack('<I', d[p+12:p+16]); fr.append(d[p+16:p+16+ln]); p += 16 + ln
        else:
            ln, = struct.unpack('<I', d[p+4:p+8]); p += 8 + ln
    return fr

def bits(payload):
    il, = struct.unpack('<I', payload[:4]); w = payload[4:]
    w = w + b'\0' * (-len(w) % 4)
    sw = b''.join(w[j:j+4][::-1] for j in range(0, len(w), 4))
    return ''.join(f'{b:08b}' for b in sw), (il - len(w) == 1 if False else None), il

def is_key(payload, nominal_len):
    il, = struct.unpack('<I', payload[:4]); return il == nominal_len + 1

def m4diff(b):
    n = len(b)
    if n == 0: return 0
    u = int(b, 2)
    return u if b[0] == '1' else u - ((1 << n) - 1)

def dcx(s, p):
    for L in range(2, 12):
        if s[p:p+L] in DCSIZE: n = DCSIZE[s[p:p+L]]; break
    else: return None, p, None
    p += L; ap = s[p] == '1'; p += 1
    b = s[p:p+n]; p += n
    if n > 8: p += 1
    return m4diff(b), p, ap

def coefs(s, p, rlt):
    tab, mx_l, mx_r = rlt; out = []
    while True:
        t, p = vlc(s, p, tab)
        if t is None: return None, p
        if t == 'ESC':
            if s[p] == '0' or s[p:p+2] == '10':
                typ = 1 if s[p] == '0' else 2; p += typ
                t, p = vlc(s, p, tab)
                if t is None or t == 'ESC': return None, p
                last, run, lev = t
                if typ == 1: lev += mx_l[(last, run)]
                else: run += mx_r[(last, lev)] + 1
                lev = -lev if s[p] == '1' else lev; p += 1
            else:
                p += 2; last = s[p] == '1'; run = int(s[p+1:p+7], 2); lev = int(s[p+8:p+20], 2); p += 21
                if lev >= 2048: lev -= 4096
        else:
            last, run, lev = t; lev = -lev if s[p] == '1' else lev; p += 1
        out.append((run, lev))
        if last or len(out) > 64: return out, p

ZZ = [0,1,8,16,9,2,3,10,17,24,32,25,18,11,4,5,12,19,26,33,40,48,41,34,27,20,13,6,7,14,21,28,35,42,49,56,57,50,43,36,29,22,15,23,30,37,44,51,58,59,52,45,38,31,39,46,53,60,61,54,47,55,62,63]
AH = [0,1,2,3,8,9,16,17,10,11,4,5,6,7,15,14,13,12,19,18,24,25,32,33,26,27,20,21,22,23,28,29,30,31,34,35,40,41,48,49,42,43,36,37,38,39,44,45,46,47,50,51,56,57,58,59,52,53,54,55,60,61,62,63]
AV = [0,8,16,24,1,9,2,10,17,25,32,40,48,56,57,49,41,33,26,18,3,11,4,12,19,27,34,42,50,58,35,43,51,59,20,28,5,13,6,14,21,29,36,44,52,60,37,45,53,61,22,30,7,15,23,31,38,46,54,62,39,47,55,63]
_C = np.array([[(np.sqrt(1/8) if k == 0 else np.sqrt(2/8)) * np.cos((2*n+1)*k*np.pi/16) for n in range(8)] for k in range(8)])
def idct(F): return _C.T @ F @ _C
def fdct(b): return _C @ b @ _C.T

def deq(l, QP):
    if l == 0: return 0
    a = (2*abs(l) + 1) * QP - (1 - QP % 2)
    return a if l > 0 else -a

def dcscale(QP, luma):
    if luma: return 8 if QP < 5 else (2*QP if QP < 9 else (QP + 8 if QP < 25 else 2*QP - 16))
    return 8 if QP < 5 else ((QP + 13)//2 if QP < 25 else QP - 6)

def decode_I(s, QP=None, info=None):
    """Returns (Y,U,V,nMB,endpos). info: optional list to collect per-block records."""
    if QP is None: QP = int(s[:5], 2)
    p = 5; L = {}; Q = {}
    Y = np.zeros((288, 352)); U = np.zeros((144, 176)); V = np.zeros((144, 176))
    for m in range(396):
        v, p = vlc(s, p, IMBTYPE)
        if v is None: return Y, U, V, m, p
        y, p = vlc(s, p, CBPY)
        if y is None: return Y, U, V, m, p
        for b in range(6):
            d, p, ap = dcx(s, p)
            if d is None: return Y, U, V, m, p
            coded = ((y >> (3-b)) & 1) if b < 4 else (v >> (b-4)) & 1
            cs = []
            if coded:
                cs, p = coefs(s, p, INTRA)
                if cs is None: return Y, U, V, m, p
            mx, my = m % 22, m // 22
            if b < 4: pl, bx, by = 'Y', mx*2 + (b & 1), my*2 + (b >> 1)
            else: pl, bx, by = 'UV'[b-4], mx, my
            sc_ = dcscale(QP, b < 4); DEF = (1024 + sc_//2) // sc_
            A = L.get((pl, bx-1, by), DEF); B = L.get((pl, bx-1, by-1), DEF); C = L.get((pl, bx, by-1), DEF)
            left = not (abs(A - B) < abs(B - C))
            L[(pl, bx, by)] = lv = (A if left else C) + d
            sc = (AV if left else AH) if ap else ZZ
            Fq = np.zeros(64, dtype=int); pos = 0
            for run, lev in cs:
                pos += run + 1
                if pos < 64: Fq[sc[pos]] = lev
            Fq = Fq.reshape(8, 8)
            if ap:
                nb = Q.get((pl, bx-1, by)) if left else Q.get((pl, bx, by-1))
                if nb is not None:
                    if left: Fq[1:, 0] += nb[1:, 0]
                    else: Fq[0, 1:] += nb[0, 1:]
            Q[(pl, bx, by)] = Fq
            F = np.zeros((8, 8))
            for i, j in zip(*np.nonzero(Fq)): F[i, j] = deq(int(Fq[i, j]), QP)
            F[0, 0] = lv * sc_
            blk = idct(F)
            if info is not None: info.append((m, b, coded, len(cs)))
            if pl == 'Y': Y[by*8:by*8+8, bx*8:bx*8+8] = blk
            elif pl == 'U': U[by*8:by*8+8, bx*8:bx*8+8] = blk
            else: V[by*8:by*8+8, bx*8:bx*8+8] = blk
    return Y, U, V, 396, p

def gt_frame(path, n):
    d = open(path, 'rb').read()[n*152064:(n+1)*152064]
    Y = np.frombuffer(d[:101376], np.uint8).reshape(288, 352).astype(float)
    U = np.frombuffer(d[101376:126720], np.uint8).reshape(144, 176).astype(float)
    V = np.frombuffer(d[126720:], np.uint8).reshape(144, 176).astype(float)
    return Y, U, V
