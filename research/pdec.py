# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
"""YINHEBMW P-frame parser (experimental). One module, configurable, unit-tested."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from yh import *

# kind: 'i' inter, 'q' inter+dquant, '4v' inter 4MV, '4vq', 'intra', 'intraq'; c = chroma cbp (bit0=U, bit1=V)
PTYPE = {'1': ('i', 0), '01': ('4v', 0), '0011': ('q', 0), '0010': ('i', 3), '0001': ('i', 1),
         '00001': ('q', 0), '000001': ('i', 1), '0000001': ('q', 0), '00000001': ('i', 3)}

def mvd(s, p, fbits=1):
    t, p = vlc(s, p, MVT)
    if t is None: return None, p
    if t == 0: return 0, p
    sg = s[p] == '1'; p += 1
    r = int(s[p:p+fbits], 2) if fbits else 0; p += fbits
    v = ((t - 1) << fbits) + r + 1
    return (-v if sg else v), p

def coefs_h263(s, p):
    """H.263 inter TCOEF with the H.263 fixed-length escape (last1 run6 level8)."""
    tab = INTER[0]; out = []
    while True:
        t, p = vlc(s, p, tab)
        if t is None: return None, p
        if t == 'ESC':
            last = s[p] == '1'; run = int(s[p+1:p+7], 2); lev = int(s[p+7:p+15], 2); p += 15
            if lev in (0, 128): return None, p
            if lev > 128: lev -= 256
        else:
            last, run, lev = t; lev = -lev if s[p] == '1' else lev; p += 1
        out.append((run, lev))
        if last or len(out) > 64: return out, p

class Fail(Exception): pass

def parseP(s, L, table=None, esc='m4', fbits=1, strict=True, mbs=None):
    """Return (n_mbs_parsed, end_pos, ok). mbs: optional list collecting per-MB records."""
    T = table or PTYPE
    p = 5; m = 0
    try:
        while m < 396:
            if s[p] == '1':
                p += 1; m += 1
                if mbs is not None: mbs.append((m-1, 'skip'))
                continue
            st = p; p += 1
            k, p = vlc(s, p, T, 8)
            if k is None: raise Fail('type')
            kind, c = k
            rec = {'m': m, 'kind': kind, 'c': c, 'start': st}
            intra = kind.startswith('intra') or kind.startswith('I')
            if kind in ('I', 'Iq'):
                c, p = vlc(s, p, IMBTYPE)
                if c is None: raise Fail('imbtype')
                rec['c'] = c
            elif kind.startswith('intra'): rec['acpred'] = s[p] == '1'; p += 1
            y, p = vlc(s, p, CBPY)
            if y is None: raise Fail('cbpy')
            if not intra and not kind.endswith('y'): y ^= 15
            rec['cbpy'] = y
            if kind.endswith('q'): rec['dq'] = s[p:p+2]; p += 2
            if not intra:
                mvs = []
                for _ in range(0 if kind.startswith('n') else (4 if kind.startswith('4v') else 1)):
                    x, p = mvd(s, p, fbits)
                    if x is None: raise Fail('mv')
                    yv, p = mvd(s, p, fbits)
                    if yv is None: raise Fail('mv')
                    mvs.append((x, yv))
                rec['mv'] = mvs
            blocks = []
            for b in range(6):
                dc = None; apb = False
                if intra:
                    dc, p, apb = dcx(s, p)
                    if dc is None: raise Fail('dc')
                coded = ((y >> (3 - b)) & 1) if b < 4 else (c >> (b - 4)) & 1
                cs = []
                if coded:
                    if intra: cs, p = coefs(s, p, INTRA)
                    elif esc == 'm4': cs, p = coefs(s, p, INTER)
                    else: cs, p = coefs_h263(s, p)
                    if cs is None: raise Fail('coef')
                blocks.append((dc, cs, apb))
            rec['blocks'] = blocks; rec['end'] = p
            if mbs is not None: mbs.append(rec)
            m += 1
        ok = (m == 396) and ((0 <= p - L <= 3) if strict else abs(p - L) <= 8)
        return m, p, ok
    except (Fail, IndexError, ValueError):
        return m, p, False

if __name__ == '__main__':
    # unit tests on known frames
    allskip = '01001' + '1' * 396
    assert parseP(allskip, len(allskip)) == (396, 401, True)
    one = '01001' + '1' * 100 + '011110100' + '1' * 295      # inter MB, MV (0,+1)
    recs = []; r = parseP(one, len(one), mbs=recs)
    assert r[2], r
    mb = [x for x in recs if isinstance(x, dict)][0]
    assert mb['m'] == 100 and mb['kind'] == 'i' and mb['mv'] == [(0, 1)], mb
    ch = '01001' + '1' * 5 + '00001111101111' + '1' * 390      # one chroma block, single coef
    recs = []; r = parseP(ch, len(ch), mbs=recs); assert r[2], r
    mb = [x for x in recs if isinstance(x, dict)][0]
    assert mb['c'] == 1 and mb['blocks'][4][1] == [(0, -1)], mb
    print('unit tests OK')
