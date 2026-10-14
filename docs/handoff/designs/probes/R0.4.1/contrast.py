"""WCAG 2.x 對比與灰階亮度（確定性計算；只讀色碼，不 import 專案）。"""
def lin(c):
    c = c / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
def rgb(h):
    h = h.lstrip('#')
    if len(h) == 3: h = ''.join(x * 2 for x in h)
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))
def L(h):
    r, g, b = (lin(x) for x in rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
def cr(a, b):
    la, lb = sorted((L(a), L(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)
def gray(h):  # 常見「轉灰階」：亮度 → sRGB 灰階值 0-255
    y = L(h)
    s = 12.92 * y if y <= 0.0031308 else 1.055 * y ** (1 / 2.4) - 0.055
    return round(s * 255)
rows = {
 "首頁/分頁列 chip alarm 需要確認":            ("#b42332", "#fcebed"),
 "首頁/分頁列 chip healthy 未觸發告警":        ("#23734d", "#eaf4ee"),
 "首頁/分頁列 chip placeholder 待建模/待啟用": ("#946200", "#fff4da"),
 "首頁/分頁列 chip data_unavailable 無法判斷": ("#4b5a6b", "#e9edf2"),
 "首頁/分頁列 chip stale 過期（無專屬規則）":  ("#1c2b3e", "#edf1f5"),
 "首頁 chip pg-status warning（無規則）":      ("#1c2b3e", "#edf1f5"),
 "產線卡 ● 未觸發告警 (fleet _OK on 白)":      ("#23734d", "#ffffff"),
 "產線卡 ● 需要確認 (fleet _BAD on 白)":       ("#b42332", "#ffffff"),
 "產線卡 ○ 待建模 (#b26a00 on 白)":            ("#b26a00", "#ffffff"),
 "產線卡 ○ 資料源不可得/過期/未知 (#888 on 白)": ("#888888", "#ffffff"),
 "即時摘要 demo_app _OK (#16a34a on 白)":      ("#16a34a", "#ffffff"),
 "即時摘要 demo_app _BAD (#dc2626 on 白)":     ("#dc2626", "#ffffff"),
 "即時摘要 demo_app 其他 (#b26a00 on 白)":     ("#b26a00", "#ffffff"),
 "效能未驗證橘 #c2410c on 白":                 ("#c2410c", "#ffffff"),
 "AMBER #946200 on 白":                        ("#946200", "#ffffff"),
 "#ef6c00 on 白":                              ("#ef6c00", "#ffffff"),
}
print("WCAG 對比（文字/底）與灰階值（0 黑-255 白）")
for k, (fg, bg) in rows.items():
    print(f"{cr(fg, bg):5.2f}  fg灰{gray(fg):3d} bg灰{gray(bg):3d}  {k}")
print("\n時間線點（白底）灰階值：")
for k, h in {"紅 持續告警 #b42332": "#b42332", "黃 單次超標 #946200": "#946200", "灰 無法判讀 #637080": "#637080", "綠 未超標 #23734d": "#23734d"}.items():
    print(f"  灰{gray(h):3d}  對白 {cr(h, '#ffffff'):4.2f}  {k}")
