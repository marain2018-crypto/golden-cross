"""技術指標計算。所有參數集中在這裡，想改就改這一區。"""
import numpy as np
import pandas as pd

import surge

FAST, SLOW = 60, 240          # 均線
RECENT = 20                   # 保留最近幾個交易日內的黃金交叉
KD_N = 9                      # KD(9,3,3)
MACD_P = (12, 26, 9)
MIN_BARS = 30                 # 上市天數少於這個數字就不列入
VP_WINDOWS = (60, 120, 240)   # 分價圖回看天數
VP_BINS = 40                  # 分價圖價格格數
SHOW_D, SHOW_W, SHOW_M = 240, 104, 60


def kd(df):
    """台灣常用算法：K = 2/3 前K + 1/3 RSV，D = 2/3 前D + 1/3 K，起始值 50。"""
    lo = df.l.rolling(KD_N).min()
    hi = df.h.rolling(KD_N).max()
    rng = hi - lo
    rsv = ((df.c - lo) / rng.where(rng > 0) * 100).to_numpy()
    k = np.full(len(df), np.nan)
    d = k.copy()
    pk = pd_ = 50.0
    for i in range(KD_N - 1, len(df)):
        r = pk if np.isnan(rsv[i]) else rsv[i]   # 9 期內完全沒波動時維持前值
        pk = pk * 2 / 3 + r / 3
        pd_ = pd_ * 2 / 3 + pk / 3
        k[i], d[i] = pk, pd_
    return k, d


def macd(c):
    f, s, g = MACD_P
    dif = c.ewm(span=f, adjust=False).mean() - c.ewm(span=s, adjust=False).mean()
    dea = dif.ewm(span=g, adjust=False).mean()
    return dif, dea


def resample(df, rule):
    return df.resample(rule).agg({"o": "first", "h": "max", "l": "min", "c": "last", "v": "sum"}).dropna()


def volume_profile(df, bins=VP_BINS):
    """把每日成交量平均攤到當天最低～最高價，累加成分價量。
    這是日線估算，不是逐筆成交的真實分價。"""
    lo, hi = float(df.l.min()), float(df.h.max())
    if hi <= lo:
        return None
    step = (hi - lo) / bins
    edges = lo + step * np.arange(bins + 1)
    L, H, V = (df[x].to_numpy(float) for x in "lhv")
    vol = np.zeros(bins)
    for l, h, v in zip(L, H, V):
        if h > l:
            ov = np.clip(np.minimum(edges[1:], h) - np.maximum(edges[:-1], l), 0, None)
            vol += v * ov / (h - l)
        else:
            vol[min(int((l - lo) / step), bins - 1)] += v
    if vol.sum() <= 0:
        return None
    p = int(vol.argmax())
    a, b, c = edges[p], edges[p + 1], float(df.c.iloc[-1])
    return {"lo": round(lo, 3), "step": round(step, 5), "vol": [int(x) for x in vol], "poc": p,
            "a": round(a, 2), "b": round(b, 2),
            "pos": 1 if c > b else -1 if c < a else 0}    # 1 站上 / 0 在量區內 / -1 跌破


def r(x, n=2):
    return [None if pd.isna(i) else round(float(i), n) for i in x]


def last_cross(ma_f, ma_s):
    """回傳距今幾個交易日前發生黃金交叉（0 = 最新交易日）；不符合則 None。"""
    diff = (ma_f - ma_s).to_numpy()
    n = len(diff)
    if n < 2 or not diff[-1] > 0:            # 交叉後又死亡交叉的不算
        return None
    for ago in range(min(RECENT, n - 1)):
        i = n - 1 - ago
        if diff[i] > 0 and diff[i - 1] <= 0:  # 前一日為 NaN 時比較為 False
            return ago
    return None


def analyse(df):
    """df: DatetimeIndex + o,h,l,c,v。回傳 (清單摘要, 圖表明細) 或 None。"""
    df = df[(df.c > 0) & (df.h > 0) & (df.l > 0)].dropna()
    if len(df) < MIN_BARS:
        return None
    ma_f, ma_s = df.c.rolling(FAST).mean(), df.c.rolling(SLOW).mean()
    ago = last_cross(ma_f, ma_s)
    dk, dd = kd(df)
    dif, dea = macd(df.c)
    out, last = {}, {}
    for key, rule, n in (("w", "W-FRI", SHOW_W), ("m", "ME", SHOW_M)):
        x = resample(df, rule)
        k, d = kd(x)
        # 當期尚未結束時，標示實際最後交易日
        t = [i.strftime("%Y-%m-%d") for i in x.index]
        t[-1] = df.index[-1].strftime("%Y-%m-%d")
        out[key] = {"t": t[-n:], "k": r(k[-n:], 1), "d": r(d[-n:], 1)}
        last[key] = [out[key]["k"][-1], out[key]["d"][-1]]
    n = SHOW_D
    t = df.index.strftime("%Y-%m-%d").tolist()
    out["d"] = {"t": t[-n:], **{x: r(df[x].iloc[-n:]) for x in "ohlc"},
                "v": [int(x) for x in df.v.iloc[-n:]],
                "f": r(ma_f.iloc[-n:]), "s": r(ma_s.iloc[-n:]),
                "k": r(dk[-n:], 1), "d": r(dd[-n:], 1),
                "dif": r(dif.iloc[-n:], 3), "dea": r(dea.iloc[-n:], 3)}
    fs_d, fs_s = surge.chart_and_summary(df, n)
    out["d"].update(fs_d)
    out["six"] = fs_s.pop("table")
    out["sig"] = fs_s.pop("sig")          # 每天「兩欄都亮」是否成立，只給策略五用，不寫進檔案
    out["vp"] = {str(w): volume_profile(df.iloc[-w:]) for w in VP_WINDOWS}
    c = df.c
    summary = {
        "close": round(float(c.iloc[-1]), 2),
        "chg": round(float(c.iloc[-1] / c.iloc[-2] - 1) * 100, 2),
        "ab": None if len(df) < SLOW else bool(ma_f.iloc[-1] > ma_s.iloc[-1]),
        "ago": ago, "cross": None if ago is None else t[-1 - ago],
        "lots": int(df.v.iloc[-20:].mean() / 1000),
        "kd": [round(float(dk[-1]), 1), round(float(dd[-1]), 1)],
        "kw": last["w"], "km": last["m"],
        "osc": round(float(dif.iloc[-1] - dea.iloc[-1]), 3),
        "vp": {w: (v["pos"] if v else None) for w, v in out["vp"].items()},
        **fs_s,
    }
    return summary, out
