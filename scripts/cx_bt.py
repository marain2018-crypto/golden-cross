"""策略八個股籌碼分數的回測：定義和正式網站相同（chipsx.BIG、方向），收盤後知道、隔天開盤買，和同一天所有股票比。只輸出統計（cx_bt.json）。完整版。"""
import glob, gzip, json, warnings
from collections import Counter
import numpy as np, pandas as pd
import chip, chipsx, surge, update, warrant_bt as wb
warnings.filterwarnings("ignore"); out = {}
names = update.stock_list(); data = update.download(list(names)); day = Counter(x.index[-1] for x in data.values()).most_common(1)[0][0]; sig = {}
for t, x in data.items():
    data[t] = x = x[(x.index <= day) & (x.c > 0) & (x.h > 0) & (x.l > 0)].dropna()
    if len(x) >= 30: sig[t] = surge.compute(x)["d"].to_numpy()
P = chip.Panel(names, data, chip.indexes(day), chip.profile({}, names), day, sig, years=2.9, windows=(60,)); T, n = P.T, P.n; at = {c: j for j, c in enumerate(P.code)}; X = {k: np.full((T, n), np.nan) for k in ("fi", "it", "de", "mg", "ss", "sb", "dt")}; have = np.zeros(T, bool)
for i, d in enumerate(P.ds):
    f = [f"cxh/{m}-{d}.json.gz" for m in chipsx.MK]
    try: R = [json.loads(gzip.decompress(open(p, "rb").read())) for p in f]
    except FileNotFoundError: continue
    have[i] = True
    for m, r in enumerate(R):
        col = P.mk == m
        for k in ("fi", "it", "de", "dt"): X[k][i, col] = 0
        for c, v in r["in"].items():
            if c in at: X["fi"][i, at[c]], X["it"][i, at[c]], X["de"][i, at[c]] = [a / 1000 for a in v]
        for c, v in r["mg"].items():
            if c in at: X["mg"][i, at[c]], X["ss"][i, at[c]] = v
        for c, v in r["sb"].items():
            if c in at: X["sb"][i, at[c]] = v
        for c, v in r["dt"].items():
            if c in at: X["dt"][i, at[c]] = v
lots = np.maximum(pd.DataFrame(P.V / 1000).rolling(20, min_periods=15).mean().to_numpy(), 1); roll = lambda a, g, f="sum": getattr(pd.DataFrame(a).rolling(g, min_periods=g), f)().to_numpy(); lag = lambda a, g: np.r_[np.full((g, n), np.nan), a[:-g]]; rt = X["dt"] / np.where(P.V > 0, P.V / 1000, np.nan) * 100
c = np.cumsum(np.r_[0, have]); full = np.zeros(T, bool); full[41:] = (c[42:] - c[:-42][: len(c) - 42]) >= 41
J = wb.Judge(P, P.traded & (lots >= 500), full); out["範圍"] = {"天": J.days, "從": P.ds[np.flatnonzero(full)[0]], "到": P.ds[np.flatnonzero(full)[-1]], "每天股票": round(float(J.elig[full].sum(1).mean()))}; HS = (5, 10, 20)
for q, g in enumerate(chipsx.GAPS):
    fl, cr, _, dy = chipsx.BIG[g]; Z = {k: roll(X[k], g) / (lots * g) / fl for k in ("fi", "it", "de")} | {k: -(X[k] - lag(X[k], g)) / (lots * g) / cr for k in ("mg", "ss", "sb")}; Z["dt"] = -(roll(rt, g, "mean") - lag(roll(rt, 20, "mean"), g)) / dy
    nm = dict(fi="外資", it="投信", de="自營商", mg="融資", ss="融券", sb="借券賣出", dt="當沖"); o = out[f"{g}天"] = {}
    for k, z in Z.items():
        z = np.nan_to_num(z); o[nm[k] + " 變好"], o[nm[k] + " 變差"] = J.all(z >= 1, HS), J.all(z <= -1, HS); o[nm[k] + " 大幅變好"], o[nm[k] + " 大幅變差"] = J.all(z >= 3, HS), J.all(z <= -3, HS)
    A = np.stack([np.nan_to_num(z) for z in Z.values()]); S = (A >= 1).sum(0) - (A <= -1).sum(0); r = P.A / lag(P.A, g) - 1
    for a, b in (("分數 3 以上", S >= 3), ("分數 2 以上", S >= 2), ("分數 -2 以下", S <= -2), ("分數 -3 以下", S <= -3), ("籌碼好、還沒漲", (S >= 2) & (r < .02)), ("籌碼差、還在漲", (S <= -2) & (r > .01)), ("法人買、散戶退", ((Z["fi"] >= 1) | (Z["it"] >= 1)) & (Z["mg"] >= .5)), ("分數 2 以上＋60MA在上", (S >= 2) & P.up), ("只看股價漲 5%", r > .05), ("只看股價跌 5%", r < -.05)): o[a] = J.all(np.nan_to_num(b, nan=0).astype(bool), HS)
json.dump(out, open("cx_bt.json", "w"), ensure_ascii=False, indent=1, default=float); print("完成", out["範圍"])
