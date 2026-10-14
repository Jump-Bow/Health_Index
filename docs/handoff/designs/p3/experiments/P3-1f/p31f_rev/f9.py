# F9：上線後「系統先發現」的事件不算 → 算數樣本的抓到率偏低
# p＝真實每件被抓到的機率；q＝被抓到時「最早由本系統發現」的機率（沒抓到的不可能由本系統先發現）
from math import comb
def obs(p, q):
    a = p * (1 - q); return a / (a + (1 - p))
def p_all(m, r):  # m 件全抓到（5～7 件判已驗證的條件）
    return r ** m
def p_missed10(r):  # 10 件時最多抓 1 件＝判抓不到
    return sum(comb(10, k) * r**k * (1-r)**(10-k) for k in range(2))
for p in (0.7, 0.8, 0.9):
    for q in (0.0, 0.5, 0.7, 0.9):
        r = obs(p, q)
        print(f"p={p} q={q} 看到的抓到率={r:.3f} 5件全抓={p_all(5,r):.3f} 10件判抓不到={p_missed10(r):.3f}")
