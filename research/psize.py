# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
"""Parse-success rate of a candidate P-frame type table by frame size over a sample of the archive.
usage: YH_DVR_ROOT=<dir with <date>/<camera>/*.264> python3 psize.py "<table dict>" """
import os
import sys,glob,collections,random;sys.path.insert(0,'.');from pdec import *
T=eval(sys.argv[1]) if len(sys.argv)>1 else {'1':('i',0),'0001':('i',1),'0010':('i',3),'00001':('q',0),'01':('4v',0)}
random.seed(1)
files=sorted(glob.glob(os.path.join(os.environ['YH_DVR_ROOT'], '*/*/*.264')))
B=collections.defaultdict(lambda:[0,0]); MB=collections.defaultdict(list)
for fn in random.sample(files,40):
    fr=frames264(fn)
    for k in random.sample(range(len(fr)),min(60,len(fr))):
        if k%100==0: continue
        x=fr[k]; s,_,_=bits(x); L=len(s.rstrip('0'))
        recs=[]; m,p,ok=parseP(s,L,table=T,mbs=recs)
        b=min(len(x)//200*200,3000)
        B[b][0]+=ok; B[b][1]+=1; MB[b].append(m)
for b in sorted(B): print(f'{b:5d}-{b+199:5d} B  frames {B[b][1]:4d}  exact {B[b][0]:4d} ({100*B[b][0]/B[b][1]:3.0f}%)  median MBs reached {sorted(MB[b])[len(MB[b])//2]}')
