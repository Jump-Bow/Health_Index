from scipy.stats import beta, binom
def lo(x,m): return 0.0 if x==0 else beta.ppf(0.05,x,m-x+1)
def up(x,m): return 1.0 if x==m else beta.ppf(0.95,x+1,m-x)
print("m  min_x_verified  max_x_missed")
for m in range(1,21):
    v=[x for x in range(m+1) if lo(x,m)>0.5]
    ms=[x for x in range(m+1) if up(x,m)<0.5]
    print(m, v[0] if v else None, ms[-1] if ms else None)
print("2/6 upper", up(2,6), "lower", lo(2,6))
print("5/6 lower", lo(5,6), "6/7 lower", lo(6,7), "7/8", lo(7,8), "9/10", lo(9,10), "8/9", lo(8,9))
# specificity: prob single-window event detected by chance with q
for q in (0.12,0.3,0.56):
    for n in (1,3,5):
        need=n//2+1
        p=1-binom.cdf(need-1,n,q)
        print(q,n,round(p,3), "5 all:", round(p**5,4))
# cluster
print("cluster3 m=10 p=.5:", 0.5**3, "cluster2:", 0.5**5)
