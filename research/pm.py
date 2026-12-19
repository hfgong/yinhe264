# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
"""MPEG-1/2 table helpers parsed from ffsrc/mpeg12data.c (used to test alternative coefficient tables)."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from yh import *
_m12 = open(os.path.join(HERE, 'ffsrc/mpeg12data.c')).read()
def a12(n): return arr(n, _m12)
v = a12('ff_mpeg1_vlc_table'); R = a12('ff_mpeg12_run'); LV = a12('ff_mpeg12_level')
N = len(R)
M1 = {format(v[2*i], f'0{v[2*i+1]}b'): (R[i], LV[i]) for i in range(N)}
M1[format(v[2*N], f'0{v[2*N+1]}b')] = 'ESC'
M1[format(v[2*N+2], f'0{v[2*N+3]}b')] = 'EOB'
t = a12('ff_mpeg12_mbAddrIncrTable'); MBAI = {format(t[2*i], f'0{t[2*i+1]}b'): i+1 for i in range(33)}
MBAI[format(t[66], f'0{t[67]}b')] = 'ESC'; MBAI[format(t[68], f'0{t[69]}b')] = 'STUFF'
t = a12('ff_mpeg12_mbPatTable'); CBP12 = {format(t[2*i], f'0{t[2*i+1]}b'): i for i in range(64) if t[2*i+1] > 0}
t = a12('ff_mpeg12_mbMotionVectorTable'); MV12 = {format(t[2*i], f'0{t[2*i+1]}b'): i for i in range(17)}
PTYPE = {'1': ('mc', 1, 0), '01': ('nomc', 1, 0), '001': ('mc', 0, 0), '00011': ('intra', 1, 0),
         '00010': ('mc', 1, 1), '00001': ('nomc', 1, 1), '000001': ('intra', 1, 1)}
dl = a12('ff_mpeg12_vlc_dc_lum_code'); dlb = a12('ff_mpeg12_vlc_dc_lum_bits')
DCL = {format(dl[i], f'0{dlb[i]}b'): i for i in range(12)}
dc_ = a12('ff_mpeg12_vlc_dc_chroma_code'); dcb = a12('ff_mpeg12_vlc_dc_chroma_bits')
DCC = {format(dc_[i], f'0{dcb[i]}b'): i for i in range(12)}

def ac12(s, p, first_special, mpeg2esc=False):
    out = []; first = True
    while True:
        if first and first_special and s[p] == '1':
            out.append((0, -1 if s[p+1] == '1' else 1)); p += 2; first = False; continue
        first = False
        t, p = vlc(s, p, M1, 17)
        if t is None: return None, p
        if t == 'EOB': return out, p
        if t == 'ESC':
            run = int(s[p:p+6], 2); p += 6
            if mpeg2esc:
                lev = int(s[p:p+12], 2); p += 12
                if lev >= 2048: lev -= 4096
            else:
                lev = int(s[p:p+8], 2); p += 8
                if lev == 0: lev = int(s[p:p+8], 2); p += 8
                elif lev == 128: lev = int(s[p:p+8], 2) - 256; p += 8
                elif lev > 128: lev -= 256
            out.append((run, lev))
        else:
            run, lev = t; lev = -lev if s[p] == '1' else lev; p += 1; out.append((run, lev))
        if len(out) > 64: return None, p

def mv12(s, p, fcode=1):
    c, p = vlc(s, p, MV12, 11)
    if c is None: return None, p
    if c: p += 1 + (fcode - 1)
    return c, p

def parseP12(s, L, fcode=1, mpeg2esc=False, limit=396, trace=None):
    p = 5; m = -1
    while True:
        inc = 0
        while True:
            t, p = vlc(s, p, MBAI, 11)
            if t is None: return m + 1, p, 'mbai'
            if t == 'STUFF': continue
            if t == 'ESC': inc += 33; continue
            inc += t; break
        m += inc
        if m >= limit: return m, p, 'overrun'
        k, p = vlc(s, p, PTYPE, 6)
        if k is None: return m, p, 'type'
        kind, coded, q = k
        if q: p += 5
        if kind == 'mc':
            for _ in range(2):
                c, p = mv12(s, p, fcode)
                if c is None: return m, p, 'mv'
        cbp = 63 if kind == 'intra' else 0
        if kind != 'intra' and coded:
            cbp, p = vlc(s, p, CBP12, 9)
            if cbp is None: return m, p, 'cbp'
        if trace is not None: trace.append((m, kind, q, cbp, p))
        for b in range(6):
            if not (cbp >> (5-b)) & 1: continue
            if kind == 'intra':
                n, p = vlc(s, p, DCL if b < 4 else DCC, 10)
                if n is None: return m, p, 'dc'
                p += n
                cs, p = ac12(s, p, False, mpeg2esc)
            else:
                cs, p = ac12(s, p, True, mpeg2esc)
            if cs is None: return m, p, 'ac'
        if m == limit - 1 or p >= L: return m + 1, p, 'end'
