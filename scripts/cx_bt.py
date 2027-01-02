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
# ---------- 第二輪：扣掉「股價本身漲跌」的影響，並試新分數 ----------
class Fair(wb.Judge):
    """每天把股票依過去 g 天漲跌分 10 組、再依 60MA 在上或在下分 2 組，只和同一組的股票比。"""
    def __init__(s, J, r):
        s.P, s.elig, s.ok, s.mid, s.days, s.F, s.B = J.P, J.elig, J.ok, J.mid, J.days, {}, {}
        for h in HS:
            f = J.F[h].copy()
            for i in np.flatnonzero(J.ok):
                a = np.flatnonzero(J.elig[i] & ~np.isnan(f[i]) & ~np.isnan(r[i]))
                if len(a) < 100: f[i] = np.nan; continue
                b = np.argsort(np.argsort(r[i, a])) * 10 // len(a) * 2 + P.up[i, a]; k = np.bincount(b, minlength=20); m = np.bincount(b, f[i, a], 20) / np.maximum(k, 1)
                v = np.full(n, np.nan); v[a] = f[i, a] - np.where(k[b] >= 5, m[b], np.nan); f[i] = v
            s.F[h], s.B[h] = f, np.zeros(T)
S2 = {}; out["第二輪"] = {"比較": {}, "分數": {}, "組合": {}}; i0 = int(np.flatnonzero(full)[0])
for q, g in enumerate(chipsx.GAPS):
    fl, cr, _, dy = chipsx.BIG[g]; z0 = np.nan_to_num; r = P.A / lag(P.A, g) - 1; F = Fair(J, r); o = out["第二輪"]["比較"][f"{g}天"] = {}; sc = out["第二輪"]["分數"][f"{g}天"] = {}
    f, i_, d_ = (z0(roll(X[k], g) / (lots * g) / fl) for k in ("fi", "it", "de")); m, ss, sb = (z0((X[k] - lag(X[k], g)) / (lots * g) / cr) for k in ("mg", "ss", "sb")); dt = z0((roll(rt, g, "mean") - lag(roll(rt, 20, "mean"), g)) / dy)
    for t, v in (("外資買", f), ("投信買", i_), ("自營商買", d_), ("融資增", m), ("融券增", ss), ("借券增", sb), ("當沖增", dt)): o[t], o[t[:-1] + {"買": "賣", "增": "減"}[t[-1]]] = F.all(v >= 1, HS), F.all(v <= -1, HS)
    a = (f >= 1).astype(int) - (f <= -1) + (i_ >= 1) - (sb >= 1); b = a + (m >= 1) - (m <= -1); S2[g] = a, b, f, i_, sb, r
    R = {"甲 2": a >= 2, "甲 1": a == 1, "甲 0": a == 0, "甲 -1": a == -1, "甲 -2": a <= -2, "乙 3": b >= 3, "乙 2": b >= 2, "乙 -2": b <= -2, "乙 -3": b <= -3, "外資投信都買": (f >= 1) & (i_ >= 1), "外資投信都賣": (f <= -1) & (i_ <= -1), "外資賣借券增": (f <= -1) & (sb >= 1),
         "甲 2＋60MA在上": (a >= 2) & P.up, "甲 2＋60MA在下": (a >= 2) & ~P.up, "甲 2＋還沒漲": (a >= 2) & (z0(r) < .02), "甲 2＋漲超過5%": (a >= 2) & (z0(r) > .05), "甲 -2＋還在漲": (a <= -2) & (z0(r) > .01)}
    for t, v in R.items(): sc[t] = {"比全部": J.all(v, HS), "比同漲幅": F.all(v, HS), "每天": round(float((v & J.elig)[full].sum(1).mean()), 1)}
    for t in ("甲 2", "乙 3", "外資投信都買", "甲 2＋60MA在上", "甲 2＋還沒漲"):
        for h in (0, 10, 20):
            on = R[t] & J.elig; on = on.astype(int) if h == 0 else wb.hold(on, h); v, mk = chip.curve(P, np.where(full[:, None] | (h > 0), on, 0), i0); out["第二輪"]["組合"][f"{g}天 {t}，{'條件不在就賣' if h == 0 else f'抱{h}天'}"] = [round((v[-1] - 1) * 100, 1), chip.fall(v), round(float((on[i0:] > 0).sum(1).mean()), 1)]
v = [1.]
for i in range(i0 + 1, T):
    a = J.elig[i - 1] & ~np.isnan(P.A[i]) & ~np.isnan(P.A[i - 1]); v.append(v[-1] * (1 + np.nanmean(P.A[i][a] / P.A[i - 1][a] - 1) if a.any() else 1))
out["第二輪"]["組合"]["大盤含息"] = [round((mk[-1] - 1) * 100, 1), chip.fall(mk), 0]; out["第二輪"]["組合"]["全部股票平均"] = [round((v[-1] - 1) * 100, 1), chip.fall(np.array(v)), 0]
json.dump(out, open("cx_bt.json", "w"), ensure_ascii=False, indent=1, default=float); print("完成", out["範圍"])
