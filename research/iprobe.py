# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (C) 2026 hfgong
"""Brute-force intra/inter layouts for the first failing MB of a frame and rank them by continuation length."""
import sys,itertools,numpy as np;sys.path.insert(0,'.')
from probe import *
T={'1':('i',0),'0001':('i',1),'0000':('i',2),'0010':('i',3),'01':('I',0),'0011':('q',0)}
def intra_try(s,p,c,dq):
    if dq=='before': p+=2
    y,p=vlc(s,p,CBPY)
    if y is None: return None
    if dq=='after': p+=2
    for b in range(6):
        dc,p,ap=dcx(s,p)
        if dc is None: return None
        coded=((y>>(3-b))&1) if b<4 else (c>>(b-4))&1
        if coded:
            cs,p=coefs(s,p,INTRA)
            if cs is None: return None
    return p
cases=[(6,209),(14,146),(22,288),(38,192),(40,256),(54,136),(55,167),(70,147),(84,282)]
for i,m0 in cases:
    s,_,_=bits(fr[i]); L=len(s.rstrip('0')); ref,cur=gt_frame(GT,i-1),gt_frame(GT,i)
    recs=[]; parseP(s,L,table=T,mbs=recs)
    x=[r for r in recs if isinstance(r,dict) and r['m']==m0][0]; st=x['start']
    res=[]
    for k in range(3,9):
        for c in range(4):
            for dq in ('none','before','after'):
                p=intra_try(s,st+1+k,c,dq)
                if p is None: continue
                res.append((continuation(s,p,m0,ref,cur,T),'intra',s[st+1:st+1+k],c,dq))
    for lay in layouts():
        o=try_layout(s,st,lay)
        if o is None: continue
        res.append((continuation(s,o[0],m0,ref,cur,T),'inter',s[st+1:st+1+lay['k']],lay))
    res.sort(key=lambda r:-r[0])
    print(i,m0,s[st:st+12],'top:',res[:4],flush=True)
