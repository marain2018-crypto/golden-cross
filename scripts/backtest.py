"""只做策略五回測：抓公開股價 → 多組條件 → 只輸出統計數字（平均、勝率、次數）到 bt.json，不輸出任何股票名單，不發布網站。"""
import json, sys, time
from collections import Counter

import numpy as np

import chip, surge, update
from indicators import SLOW

t0 = time.time()
names = update.stock_list()
data = update.download(list(names))
day = Counter(x.index[-1] for x in data.values()).most_common(1)[0][0]
prof = chip.profile({}, names)
idx = chip.indexes(day)
sig = {}
for t, x in data.items():
    x = x[x.index <= day]
    x = x[(x.c > 0) & (x.h > 0) & (x.l > 0)].dropna()
    data[t] = x
    if len(x) >= 30:
        sig[t] = surge.compute(x)["d"].to_numpy()
print("準備好", round(time.time() - t0), "秒", len(data))
P = chip.Panel(names, data, idx, prof, day, sig, years=6, windows=(60, 120, 240))
print("表格", round(time.time() - t0), "秒", P.T, P.n)
i0, late = SLOW + 1, np.zeros(P.T, bool)
late[-245:] = True
days = np.zeros(P.T, bool); days[i0:] = True
F = {h: P.forward(h) - chip.COST / 100 for h in chip.HOLDS}


def quick(n, c):
    on = P.listing(n, c)
    new = (on == 1) & days[:, None]
    r = {h: [list(chip.stat(F[h][new & z[:, None]]).values()) for z in (~late, late)] for h in chip.HOLDS}
    v, m = chip.curve(P, on, i0)
    k = len(v) - 245
    dd = lambda x: round(float((1 - x / np.maximum.accumulate(x)).max()) * 100, 1)
    return {"h": r, "ret": [round((v[k] - 1) * 100, 1), round((v[-1] / v[k] - 1) * 100, 1)], "bench": [round((m[k] - 1) * 100, 1), round((m[-1] / m[k] - 1) * 100, 1)], "dd": dd(v), "bdd": dd(m),
            "avg": round(float((on[i0:] > 0).sum(1).mean()), 1), "last": int((on[-1] > 0).sum())}


res = {"day": str(day.date()), "from": P.ds[i0], "cut": P.ds[-245], "stocks": P.n, "var": {}}
res["all"] = {h: [list(chip.stat(F[h][(P.traded & (P.amt20 >= .5)) & (days & z)[:, None]]).values()) for z in (~late, late)] for h in chip.HOLDS}
for n in (1, 3, 5, 10, 20, 60):
    b = chip.base(n)
    V = {p: chip.preset(p, n) for p in ("寬鬆", "建議", "嚴格")}
    V |= {"建議但不看60240": b | {"mx": "不限"}, "建議只剛交叉": b | {"mx": "剛黃金交叉"}, "建議不看大量區": b | {"po": False}, "大量區120": b | {"pw": 120}, "大量區240": b | {"pw": 240},
          "不看量": b | {"v": .5}, "量1.5": b | {"v": 1.5}, "族群不限": b | {"g": -99, "w": 0}, "族群加倍": b | {"g": b["g"] * 2}, "股票減半": b | {"s": b["s"] / 2}, "股票加倍": b | {"s": b["s"] * 2}, "成交1億": b | {"a": 3}, "成交3億": b | {"a": 4}}
    for k, c in V.items():
        res["var"][f"{n}|{k}"] = quick(n, c)
    print(n, round(time.time() - t0), "秒")
res["study"] = {f"{p}-{n}": {k: v for k, v in chip.study(P, n, chip.preset(p, n)).items() if k not in ("t", "v", "m")} for n in (5, 10, 20) for p in ("寬鬆", "建議", "嚴格")}
bad = chip.disposal(day)
res["bad"] = dict(Counter(bad.values()))
import requests
res["keys"] = {}
for u in ("https://openapi.twse.com.tw/v1/announcement/notice", "https://openapi.twse.com.tw/v1/announcement/punish", "https://www.tpex.org.tw/openapi/v1/tpex_trading_warning_information", "https://www.tpex.org.tw/openapi/v1/tpex_disposal_information"):
    try:
        q = requests.get(u, headers=chip.UA, timeout=40)
        j = q.json()
        res["keys"][u] = [q.status_code, len(j), {k: __import__("re").sub(r"\d", "9", str(v))[:40] for k, v in j[0].items() if "ode" not in k and "ame" not in k and "Detail" not in k} if j else None]
    except Exception as e:
        res["keys"][u] = f"{type(e).__name__} {str(e)[:80]}"
res["sec"] = round(time.time() - t0)
json.dump(res, open("bt.json", "w"), ensure_ascii=False, indent=0, default=float)
chip.note("notice", f"回測完成 {res['sec']} 秒，股票 {P.n} 檔")
