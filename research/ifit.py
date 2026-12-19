# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
"""Score candidate P-frame MB-type tables on large frames (big.pkl) and reference frames (rdata.pkl), in parallel."""
import sys,pickle,os
from multiprocessing import Pool
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from pdec import parseP
import recon3 as R3
B=pickle.load(open('big.pkl','rb')); D=pickle.load(open('rdata.pkl','rb'))
base={'1':('i',0),'0001':('i',1),'0000':('i',2),'0010':('i',3),'011':('Ic',0),'0101':('Ic',3),'0011':('q',0)}
def score(T):
    ex=sum(parseP(s,L,table=T)[2] for s,L in B)
    g=sum(R3.good_run(s,L,r,c,T) for s,L,r,c in D)
    return ex,g
C=[(k,c) for k in ('Ic','Icq','q','n','nq','4v','i') for c in range(4)]
def job(a):
    X,Y=a; T=dict(base); T['01001']=X; T['01000']=Y; return score(T),X,Y
if __name__=='__main__':
    with Pool(8) as P:
        print('orig I(c1)/I(c2):',job((('Ic',1),('Ic',2))),flush=True)
        r=sorted(P.map(job,[(x,('Ic',2)) for x in C]),reverse=True); print('vary 01001:',r[:6],flush=True)
        bx=r[0][1]
        r=sorted(P.map(job,[(bx,y) for y in C]),reverse=True); print('vary 01000:',r[:6],flush=True)
