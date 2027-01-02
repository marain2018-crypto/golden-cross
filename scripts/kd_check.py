"""真實資料核對：正式版 kd.page 和回測程式 kd_bt 每週的買點、月底賣出是不是同一批。只輸出統計。"""
import json, time
from collections import Counter
import numpy as np, pandas as pd
import chip, kd, kd_bt as kb, update
names = update.stock_list(); data = update.download(list(names)); day = Counter(x.index[-1] for x in data.values()).most_common(1)[0][0]
t0 = time.time(); p, bad = kd.page(names, data, day, None); sec = round(time.time() - t0, 1); out = {"日期": p["date"], "檔數": len(p["code"]), "錯": bad, "秒": sec, "KB": len(json.dumps(p, allow_nan=False)) // 1000, "週結束": p["wend"], "月結束": p["mend"], "下一天": p["next"]}
T = p["t"]; tick = {v[0]: t for t, v in names.items()}; A, B, X, Y, px = set(), set(), set(), set(), 0
for c, s in zip(p["code"], p["s"]):
    x = data[tick[c]]; x = x[~x.index.duplicated(keep="last")]; x = x[(x.index <= day) & (x.c > 0) & (x.h > 0) & (x.l > 0)].dropna(); ds = [d.strftime("%Y-%m-%d") for d in x.index]
    W, M = (kb.bars(x, x.index.to_period(r).asi8) for r in ("W-FRI", "M")); up = (x.c.rolling(60).mean() > x.c.rolling(240).mean()).to_numpy(); first = T[p["wk"][0]]; wk = x.index.to_period("W-FRI").asi8
    for i in np.flatnonzero(W["x"] & (M["k"] > M["d"]) & (M["k0"] > M["d0"]) & up):
        if ds[i] >= "2026-01-01": B.add((c, int(wk[i])))
    for i in np.flatnonzero(M["dead"]):
        if ds[i] >= "2026-01-01": Y.add((c, ds[i][:7]))
    for e in s[12]:
        d = T[e[0]]
        if d >= "2026-01-01" and e[1] & 7 == 7 and not e[1] & 32: A.add((c, int(pd.Timestamp(d).to_period("W-FRI").ordinal)))
        if len(e) > 4 and e[4] >= 0 and T[e[4]] >= "2026-01-01": X.add((c, T[e[4]][:7]))
        if len(e) > 3 and T[e[2]] in ds and abs(x.o.iloc[ds.index(T[e[2]])] - e[3]) > .006: px += 1
out |= {"2026 買點": [len(A), len(B), len(A & B)], "月死亡交叉（正式版有用到的都在回測裡）": [len(X), len(X - Y)], "買進價不同": px, "每週買點": [sum(e[0] == w and e[1] & 7 == 7 for s in p["s"] for e in s[12]) for w in p["wk"]]}
out["對不上的月數"] = Counter(len(data[tick[c]].index.to_period("M").unique()) for c, m in X - Y).most_common(5)
print("::notice title=核對::" + json.dumps(out, ensure_ascii=False))
