# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
"""Greedy refinement of the P-frame MB-type table using ifit.score (picture-checked)."""
import os,sys;sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from multiprocessing import Pool
import ifit, recon3 as R3
base={'1':('i',0),'0001':('i',1),'0000':('i',2),'0010':('i',3),'011':('Ic',0),'0101':('Ic',3),'0100':('Ic',1),'0011':('q',0)}
def job(a):
    name,code,ign=a; T=dict(base); T['0011']=code; R3.IGNORE_DQ=ign; return name,ifit.score(T)
J=[('q0 applied',('q',0),False),('q0 ignored',('q',0),True)]+[(f'{k}{c}',(k,c),False) for k in ('q','i','n','nq','4v','Ic','Icq') for c in range(4)]
if __name__=='__main__':
    with Pool(8) as P:
        for r in sorted(P.map(job,J),key=lambda r:-r[1][1])[:10]: print(r,flush=True)
