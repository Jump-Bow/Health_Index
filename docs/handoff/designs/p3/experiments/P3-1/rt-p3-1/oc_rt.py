# independent recompute: CP bounds, OC, clustering effect, base-rate specificity
import numpy as np
from scipy.stats import beta, binom
def lo(x,n): return 0.0 if x<=0 else float(beta.ppf(0.05,x,n-x+1))
def up(x,n): return 1.0 if x>=n else float(beta.ppf(0.95,x+1,n-x))
for x,n in [(5,5),(6,6),(7,8),(8,9),(9,10),(15,20),(4,4)]:
    print("lo",x,n,round(lo(x,n),4))
for x,n in [(0,5),(0,4),(1,8),(1,10),(5,20),(1,7),(2,10)]:
    print("up",x,n,round(up(x,n),4))
print("min verified / max missed per m")
for m in range(1,21):
    mv=next((x for x in range(m+1) if lo(x,m)>0.5),None)
    mm=max((x for x in range(m+1) if up(x,m)<0.5),default=None)
    print(m,mv,mm)
print("OC")
for m in (5,8,10,20):
    for p in (0.5,0.6,0.7,0.8,0.9):
        pv=sum(binom.pmf(x,m,p) for x in range(m+1) if lo(x,m)>0.5)
        pm=sum(binom.pmf(x,m,p) for x in range(m+1) if up(x,m)<0.5)
        print(m,p,round(pv,4),round(pm,4))
# specificity: model with normal single-window rate q; event with s scored windows; P(detected)=P(Bin(s,q) > s/2)
print("chance detection under normal single rate q")
for q in (0.1,0.2,0.3,0.56):
    for s in (1,2,3,5,20):
        pdet=float(binom.sf(s//2, s, q))  # >0.5 means >= floor(s/2)+1
        print(q,s,round(pdet,4), "P(5/5)=",round(pdet**5,5))
