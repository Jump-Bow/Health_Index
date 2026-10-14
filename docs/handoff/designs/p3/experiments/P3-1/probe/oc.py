"""三態規則（事件為單位）的作業特性：真實每件事件被抓到的機率 p、m 件事件時，判通過／未通過／證據不足的機率（精確二項）。"""
import json
from scipy.stats import beta, binom
def lo(x,n): return 0.0 if x<=0 else float(beta.ppf(0.05,x,n-x+1))
def up(x,n): return 1.0 if x>=n else float(beta.ppf(0.95,x+1,n-x))
out={}
for m in (3,5,8,10,15,20):
    row={}
    for p in (0.3,0.5,0.6,0.7,0.8,0.9,0.95):
        pv=sum(binom.pmf(x,m,p) for x in range(m+1) if lo(x,m)>0.5)
        pm=sum(binom.pmf(x,m,p) for x in range(m+1) if up(x,m)<0.5)
        row[str(p)]={"verified":round(pv,3),"missed":round(pm,3)}
    row["min_x_verified"]=next((x for x in range(m+1) if lo(x,m)>0.5),None)
    row["max_x_missed"]=max((x for x in range(m+1) if up(x,m)<0.5),default=None)
    out[m]=row
print(json.dumps(out,indent=1))
