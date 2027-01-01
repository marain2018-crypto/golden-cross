"""飆股指標：依使用者的 TradingView 腳本（Pine v6）逐項轉寫，參數名稱對應原腳本。"""
import numpy as np
import pandas as pd

EMA1, EMA2, SIG = 200, 209, 210      # macdFast / macdSlow / macdSig
ADX_N, WR_N = 300, 50                # adxLen / wrLen
WR_TH, DI_M, RSI_M, RSI_D, VR_TH, VR_CAP, SIX_MIN = -20, 50, 77, 57, 150, 150.0, 3
EPS = 1e-10


def ema(x, n):
    """同 ta.ema：前 n 個有效值的平均當起點，之後遞迴。"""
    ok = x.dropna()
    if len(ok) < n:
        return pd.Series(np.nan, index=x.index)
    s = pd.concat([pd.Series([ok.iloc[:n].mean()], index=[ok.index[n - 1]]), ok.iloc[n:]])
    return s.ewm(alpha=2 / (n + 1), adjust=False).mean().reindex(x.index)


def dmi(df, n):
    up, dn, pc = df.h.diff(), -df.l.diff(), df.c.shift()
    tr = pd.concat([df.h - df.l, (df.h - pc).abs(), (df.l - pc).abs()], axis=1).max(axis=1)
    sma = lambda s: s.rolling(n).mean()
    atr = sma(tr)
    ap, an = sma(up.where((up > dn) & (up > 0), 0.0)), sma(dn.where((dn > up) & (dn > 0), 0.0))
    safe = atr.where(atr > EPS)
    pdi, ndi = (100 * ap / safe).where(atr > EPS, 0.0), (100 * an / safe).where(atr > EPS, 0.0)
    tot = pdi + ndi
    dx = (100 * (pdi - ndi).abs() / tot.where(tot > EPS)).where(tot > EPS, 0.0).where(atr.notna())
    return pdi.where(atr.notna()), sma(dx)


def rsi(c, n):
    ch = c.diff()
    au, ad = ch.clip(lower=0).rolling(n).mean(), (-ch).clip(lower=0).rolling(n).mean()
    t = au + ad
    return (100 * au / t.where(t > EPS)).where(t > EPS, 50.0).where(t.notna())


def vr(df, n):
    ch = df.c.diff()
    s = lambda m: df.v.where(m, 0.0).rolling(n).sum()
    uv, dv, fv = s(ch > 0), s(ch < 0), s(ch == 0)
    den = dv + fv * .5
    return (100 * (uv + fv * .5) / den.where(den > 0)).where(den > 0, VR_CAP).where(den.notna())


def higher(df, freq, fn):
    """同 request.security 預設行為：週／月線收完那天才更新，最新一天用當期目前數值。"""
    g = df.groupby(df.index.to_period(freq))
    x = g.agg({"o": "first", "h": "max", "l": "min", "c": "last", "v": "sum"})
    x.index = pd.DatetimeIndex(df.index.to_series().groupby(df.index.to_period(freq)).last())
    return fn(x).reindex(df.index).ffill()


def compute(df):
    p = (df.h + df.l + 2 * df.c) / 4
    e1, e2 = ema(p, EMA1), ema(p, EMA2)
    dif = e1 - e2
    dm = dif - ema(dif, SIG)
    rise = lambda s: s.diff() > EPS
    pdi, adx = dmi(df, ADX_N)
    hh, ll = df.h.rolling(WR_N).max(), df.l.rolling(WR_N).min()
    w = (100 * (df.c - hh) / (hh - ll).where(hh > ll)).where(hh != ll, 0.0).where(hh.notna())
    vals = {
        "pdiM": higher(df, "M", lambda x: dmi(x, 1)[0]), "rsiM": higher(df, "M", lambda x: rsi(x.c, 4)),
        "wr": w, "rsiD": rsi(df.c, 60),
        "vrW": higher(df, "W-SUN", lambda x: vr(x, 2)), "vrM": higher(df, "M", lambda x: vr(x, 2)),
    }
    six = [vals["pdiM"] > DI_M, vals["rsiM"] > RSI_M, w > WR_TH, vals["rsiD"] > RSI_D, vals["vrW"] >= VR_TH, vals["vrM"] >= VR_TH]
    cnt = sum(x.astype(int) for x in six)
    up, c2, c3 = rise(dif), rise(adx), w > WR_TH
    c1, c4 = up & rise(dm) & rise(e1) & rise(e2), cnt >= SIX_MIN
    # 統合：DIF 向上、防爆向上、威廉高檔、飆股六（六跡象 >= 3）四項成立幾項；4 項全滿、3 項半高
    merge = up.astype(int) + c2.astype(int) + c3.astype(int) + c4.astype(int)
    return dict(d=c4 & (merge >= 3), f=merge == 4, dif=dif, adx=adx, w=w, cnt=cnt, up=up, c1=c1, c2=c2, c3=c3, c4=c4,
                a=up & c2 & c3, b=c1 & c2 & c3 & c4, six=six, vals=vals)


def streak(s):
    """到最新一天為止連續成立幾天。"""
    x = s.to_numpy()[::-1]
    return int(len(x) if x.all() else x.argmin())


def chart_and_summary(df, n):
    z = compute(df)
    r = lambda s, k: [None if pd.isna(v) else round(float(v), k) for v in s.iloc[-n:]]
    bits = sum(z[k].astype(int) * m for k, m in (("up", 1), ("c2", 2), ("c3", 4), ("c1", 8), ("c4", 16)))
    d = {"fd": r(z["dif"], 4), "fx": r(z["adx"], 4), "fw": r(z["w"], 2),
         "bits": [int(v) for v in bits.iloc[-n:]], "cnt": [int(v) for v in z["cnt"].iloc[-n:]]}
    last = lambda s, k=2: None if pd.isna(s.iloc[-1]) else round(float(s.iloc[-1]), k)
    names = [("① 月 +DI1", "pdiM", "> 50"), ("② 月 RSI4", "rsiM", "> 77"), ("③ 日 W%R50", "wr", "> −20"),
             ("④ 日 RSI60", "rsiD", "> 57"), ("⑤ 週 VR2", "vrW", "≥ 150"), ("⑥ 月 VR2", "vrM", "≥ 150")]
    table = [[t, last(z["vals"][k]), cond, bool(ok.iloc[-1])] for (t, k, cond), ok in zip(names, z["six"])]
    return d, {"sa": streak(z["a"]), "sb": streak(z["b"]), "sd": streak(z["d"]), "sf": streak(z["f"]), "bits": d["bits"][-1], "cnt": d["cnt"][-1],
               "wr": last(z["w"], 1), "adx": last(z["adx"]), "table": table, "sig": z["d"].to_numpy()}
