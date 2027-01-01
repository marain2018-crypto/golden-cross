"""檢查各國指數抓不抓得到；只輸出筆數與漲跌幅統計。"""
import json, time
import pandas as pd
import world
t = time.time(); res, bad = world.fetch({}); out = {"抓不到": bad, "秒": round(time.time() - t)}
for k, n, *_ in world.LIST:
    if k not in res: continue
    s = res[k]; b = s[:"2025-12-31"].iloc[-1]; y = s["2026-01-01":"2026-12-31"]; i = y.idxmax(); w = y.resample("W-FRI").last().dropna(); gap = pd.Series(s.index[1:] - s.index[:-1]).max().days
    out[n] = {"天數": len(s), "從": str(s.index[0].date()), "到": str(s.index[-1].date()), "2026全年%": round((y.iloc[-1] / b - 1) * 100, 1), "2026最高%": round((y.max() / b - 1) * 100, 1), "最高日": str(i.date()), "最大單日%": round(float((s / s.shift() - 1).abs().max()) * 100, 1), "最長空白天": int(gap)}
out["加權2026最高收盤"] = round(float(res["TW"]["2026"].max()), 2)
a = world.yahoo("^TWII", "2026-01-01"); c = pd.concat([a, res["TW"]], axis=1).dropna(); out["加權兩個來源最大差%"] = round(float((c.iloc[:, 0] / c.iloc[:, 1] - 1).abs().max()) * 100, 3)
p = world.page(res, bad); q = world.back(p); out["還原誤差"] = max(float((q[k] / res[k] - 1).abs().max()) for k in res); out["檔案KB"] = len(json.dumps(p)) // 1024
json.dump(out, open("world_check.json", "w"), ensure_ascii=False, indent=1); print(out)
