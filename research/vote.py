# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
"""Learn the P-frame MB type table from picture evidence by voting over first-failure MBs."""
import sys, os, pickle, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from probe import *
from multiprocessing import Pool
D = pickle.load(open(os.path.join(HERE, 'rdata.pkl'), 'rb'))

def lay_to_kind(lay):
    base = 'n' if lay['nmv'] == 0 else ('4v' if lay['nmv'] == 4 else 'i')
    if lay['dqpos'] != 'none': base = {'n': 'nq', 'i': 'q', '4v': '4vq'}[base]
    if not lay['inv'] and base in ('n',): base = 'ny'
    return base

def kind_ok(lay):
    # pdec supports: i, q (dq after cbpy), 4v, n, nq (dq after cbpy), ny (non-inverted, no mv)
    if lay['dqpos'] == 'before': return False
    if lay['nmv'] == 4 and lay['dqpos'] != 'none': return False
    if not lay['inv'] and (lay['nmv'] != 0 or lay['dqpos'] != 'none'): return False
    return True

def one(args):
    (s, L, ref, cur), T = args
    r = first_bad(s, L, ref, cur, T)
    if r is None: return None
    m, st = r['m'], r['start']
    ey0 = np.abs(ref[0] - cur[0]).reshape(18, 16, 22, 16).mean(axis=(1, 3)).reshape(-1)[m]
    best = None
    for lay in layouts():
        if not kind_ok(lay): continue
        o = mb_only_err(s, st, lay, m, ref, cur, (0, 0))
        if o is None: continue
        p, e = o
        if e > max(ey0 + 1.5, 3): continue
        cont = continuation(s, p, m, ref, cur, T)
        key = (cont, -e)
        if best is None or key > best[0]:
            best = (key, s[st+1:st+1+lay['k']], lay)
    return best

if __name__ == '__main__':
    T = eval(sys.argv[1])
    with Pool(int(os.environ.get('NP', '8'))) as pool:
        for it in range(int(sys.argv[2]) if len(sys.argv) > 2 else 4):
            res = pool.map(one, [(d, T) for d in D])
            votes = collections.Counter()
            for b in res:
                if b and b[0][0] >= 3 and b[1]:
                    votes[(b[1], lay_to_kind(b[2]), b[2]['cc'])] += 1
            sc = sum(good_run(s, L, ref, cur, T) for s, L, ref, cur in D)
            print('iter', it, 'score', sc, 'votes', votes.most_common(8), flush=True)
            # adopt the top vote whose code keeps the table prefix-free (replace conflicting codes)
            for (code, kind, cc), n in votes.most_common():
                if n < 2: break
                T2 = {k: v for k, v in T.items() if not (k.startswith(code) or code.startswith(k)) or k == code}
                T2[code] = (kind, cc)
                if '1' not in T2: continue
                sc2 = sum(good_run(s, L, ref, cur, T2) for s, L, ref, cur in D)
                print('   try', code, kind, cc, '->', sc2, flush=True)
                if sc2 > sc: T = T2; print('   ADOPT', T, flush=True); break
            else:
                print('no improving vote; stop'); break
    print('FINAL', T)
