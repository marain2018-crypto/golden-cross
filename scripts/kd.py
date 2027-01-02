"""策略十一：月周KD。月KD 看方向、周KD 找買點。

買點＝月KD 上個月底已經是多頭（K 在 D 上面）、60MA 在 240MA 上面、這週周KD 黃金交叉（週末收盤才算數），下一個交易日開盤買。
賣出＝月底收盤出現月KD 死亡交叉，下一個交易日開盤賣。KD 算法和 indicators.kd 相同；「當期還沒結束」的 KD 用當下的高低收計算。
條件由網頁切換（旗標見 flags），規則改這裡時 docs/index.html 的策略十一也要一起改。回測數字在 kd_study.json（2016/12～2026/12）。"""
import base64, json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

import calendar9
from indicators import FAST, KD_N, SLOW

NW, NM, NP = 30, 24, 12           # 送給網頁的週數、月數、每週長條圖的週數
BACK = 500                        # 只看最近幾個交易日內的交叉（約兩年）
STOP = .1                         # 停損選項
STUDY = Path(__file__).with_name("kd_study.json")


def note(kind, text):
    print(f"::{kind} title=策略十一::{text}")


def closed(a, b):
    """a～b 之間不開盤的平日（固定假日；颱風假無法事先知道）。"""
    off = {f"2027-{x[:2]}-{x[2:]}" for x in calendar9.DATE["off"].split()} | {f"{y}-01-01" for y in range(a.year, b.year + 1)}
    return sorted(d for d in off if a.isoformat() <= d <= b.isoformat() and date.fromisoformat(d).weekday() < 5)


def after(d, off):
    """d 之後的第一個交易日。"""
    d += timedelta(1)
    while d.weekday() > 4 or d.isoformat() in off:
        d += timedelta(1)
    return d


def bars(x, per):
    """每天看到的「當期還沒結束」的 KD 與 MACD 柱。per＝每天屬於哪一週或哪一月（遞增整數）。k0、d0 是上一期結束時的值。"""
    h, l, c = (x[k].to_numpy(float) for k in "hlc")
    b = np.r_[0, np.cumsum(np.diff(per) != 0)]
    n, last = b[-1] + 1, np.r_[np.diff(b) != 0, True]
    s = pd.Series(h).groupby(b); H, ch = s.max().to_numpy(), s.cummax().to_numpy()
    s = pd.Series(l).groupby(b); L, cl = s.min().to_numpy(), s.cummin().to_numpy()
    C, w = c[last], KD_N - 1
    K, D, E1, E2, S = (np.full(n, np.nan) for _ in range(5))
    pk = pd_ = 50.0
    for i in range(n):
        if i >= w:
            a, z = L[i - w:i + 1].min(), H[i - w:i + 1].max()
            r = (C[i] - a) / (z - a) * 100 if z > a else pk
            pk = pk * 2 / 3 + r / 3
            pd_ = pd_ * 2 / 3 + pk / 3
            K[i], D[i] = pk, pd_
        E1[i] = C[i] if i == 0 else E1[i - 1] * 11 / 13 + C[i] * 2 / 13
        E2[i] = C[i] if i == 0 else E2[i - 1] * 25 / 27 + C[i] * 2 / 27
        S[i] = 0 if i == 0 else S[i - 1] * .8 + (E1[i] - E2[i]) * .2
    pH, pL = pd.Series(H).rolling(w).max().shift(1).to_numpy(), pd.Series(L).rolling(w).min().shift(1).to_numpy()
    prev = lambda v: np.r_[np.nan, v[:-1]][b]
    hi, lo = np.maximum(pH[b], ch), np.minimum(pL[b], cl)
    k0, d0 = np.where(b == w, 50.0, prev(K)), np.where(b == w, 50.0, prev(D))
    with np.errstate(all="ignore"):
        r = np.where(hi > lo, (c - lo) / (hi - lo) * 100, k0)
    k = k0 * 2 / 3 + r / 3
    d = d0 * 2 / 3 + k / 3
    dif = np.where(b == 0, 0, prev(E1) * 11 / 13 + c * 2 / 13 - prev(E2) * 25 / 27 - c * 2 / 27)
    osc = np.where(b < 34, np.nan, (dif - prev(S)) * .8)
    return dict(k=k, d=d, k0=k0, d0=d0, osc=osc, last=last, b=b, H=H, L=L)


def line(B, done):
    """下一次確認時，收盤在哪個價格以上 K 才會在 D 上面。回傳（上一期 K、D、價格、需要的 RSV）。done＝最後一期已經結束，要看的是下一期。"""
    w = KD_N - 1
    k0, d0 = (B["k"][-1], B["d"][-1]) if done else (B["k0"][-1], B["d0"][-1])
    a = -w if done else -w - 1
    lo, hi = B["L"][a:].min(), B["H"][a:].max()
    r = 3 * d0 - 2 * k0
    return k0, d0, lo + (hi - lo) * r / 100, r


def stock(x, ref, wend, mend):
    """一檔股票的資料。ref：{'i': 日期→編號, 'w': 週→那一週最後交易日的編號}。資料太短回傳 None。"""
    wid, mid = x.index.to_period("W-FRI").asi8, x.index.to_period("M").asi8
    W, M, T = bars(x, wid), bars(x, mid), len(x)
    if np.isnan(W["d"][-1]) or np.isnan(M["d"][-1]):
        return None
    o, c = x.o.to_numpy(float), x.c.to_numpy(float)
    up = (x.c.rolling(FAST).mean() > x.c.rolling(SLOW).mean()).to_numpy()
    we, me = W["last"].copy(), M["last"].copy()
    we[-1], me[-1] = wend, mend
    i = np.arange(T)
    with np.errstate(invalid="ignore"):
        x_ = np.flatnonzero((W["k"] > W["d"]) & (W["k0"] <= W["d0"]) & (we | (i == T - 1)) & (W["b"] > KD_N - 1) & (i >= T - BACK))
        dead = np.flatnonzero((M["k"] < M["d"]) & (M["k0"] >= M["d0"]) & me & (M["b"] > KD_N - 1))      # 剛上市、第一個月KD 沒有上一期可比，不算交叉
        mb, conf, hz = M["k"] > M["d"], M["k0"] > M["d0"], M["osc"] > 0
    at = ref["i"].reindex(x.index).to_numpy()
    p = lambda j: [int(at[j]), round(float(o[j + 1]), 2) if j + 1 < T else 0]
    ev = []
    for j in x_:
        un = j == T - 1 and not wend
        fl = mb[j] * 1 | conf[j] * 2 | up[j] * 4 | hz[j] * 8 | (mb[j] and not conf[j]) * 16 | un * 32
        e = [int(ref["w"].get(wid[j], at[j])), int(fl)]
        if j + 1 < T:
            b = j + 1
            e += [int(at[b]), round(float(o[b]), 2)]
            z, s = dead[dead > j], np.flatnonzero(c[b:] < o[b] * (1 - STOP))
            if len(z) or len(s):
                e += p(z[0]) if len(z) else [-1, 0]
            if len(s):
                e += p(b + s[0])
        if min(at[j], e[0]) >= 0:
            ev.append(e)
    wk0, wd0, nb, nr = line(W, wend)
    mk0, md0, sp, sr = line(M, mend)
    f = lambda v, n=2: round(float(v), n)
    wd, md = np.flatnonzero(W["last"]), np.flatnonzero(M["last"])
    pad = lambda v, n: np.r_[np.full(max(0, n - len(v)), np.nan), v[-n:]]
    kd = np.concatenate([pad(W["k"][wd], NW), pad(W["d"][wd], NW), pad(M["k"][md], NM), pad(M["d"][md], NM)])
    was = wd[-2] if len(wd) > 1 else -1
    g = lambda B, j: f(B["k"][j] - B["d"][j]) if not np.isnan(B["d"][j]) else 0
    return [g(W, -1), g(M, -1), g(W, was), g(M, was), f(wk0), f(wd0), f(mk0), f(md0), f(nb) if nr < 100 else 0, f(sp) if sr > 0 else 0, int(up[-1]), int(hz[-1]), ev], \
        np.where(np.isnan(kd), 255, np.round(kd * 2)).astype(np.uint8)


def page(names, data, day, bond=None):
    use = {t: x for t, x in data.items() if t in names and len(x) and day in x.index}
    cnt = Counter(i for x in use.values() for i in x.index[-BACK - 60:])
    ds = pd.DatetimeIndex(sorted(d for d, n in cnt.items() if d <= day and n > len(use) * .4))
    off = closed(ds[0].date(), (day + pd.Timedelta(days=150)).date())
    nxt = pd.Timestamp(after(day.date(), set(off)))
    wend, mend = nxt.to_period("W-FRI") != day.to_period("W-FRI"), nxt.to_period("M") != day.to_period("M")
    wid = ds.to_period("W-FRI").asi8
    ref = {"i": pd.Series(np.arange(len(ds)), index=ds), "w": {w: j for j, w in enumerate(wid)}}       # 同一週後面的日期會蓋掉前面的
    ref["i"] = ref["i"].reindex(ref["i"].index.union(pd.DatetimeIndex(sorted(cnt)))).fillna(-1).astype(int)
    codes, rows, blob, bad = [], [], [], 0
    for t, x in use.items():
        x = x[~x.index.duplicated(keep="last")]
        x = x[(x.index <= day) & (x.c > 0) & (x.h > 0) & (x.l > 0)].dropna(subset=list("ohlc"))
        try:
            r = stock(x, ref, wend, mend) if len(x) > 30 and x.index[-1] == day else None
        except Exception as e:
            bad += 1
            if bad < 4:
                print("策略十一有一檔算不出來", type(e).__name__, e)
            continue
        if r and np.isfinite(r[0][:10]).all():
            codes.append(names[t][0]), rows.append(r[0]), blob.append(r[1])
    if len(rows) < len(use) * .5:
        raise RuntimeError(f"只算出 {len(rows)} 檔（{bad} 檔有錯）")
    iso = lambda a: [d.strftime("%Y-%m-%d") for d in a]
    wk = sorted(ref["w"].values())[-NP:]
    return {"date": iso([day])[0], "wend": bool(wend), "mend": bool(mend), "next": nxt.strftime("%Y-%m-%d"), "off": [d for d in off if d > iso([day])[0]], "t": iso(ds), "wk": wk,
            "code": codes, "s": rows, "kd": base64.b64encode(np.concatenate(blob).tobytes()).decode(), "nw": NW, "nm": NM,
            "cb": above(bond), "study": json.loads(STUDY.read_text("utf-8"))}, bad


def above(bond):
    """策略十「自動篩選」裡的股票：股價高於轉換價、還沒全部轉換、還沒到期。"""
    if not bond or not bond.get("list"):
        return []
    i = {k: bond["cols"].index(k) for k in ("sc", "stk", "conv", "bal", "end")}
    return sorted({r[i["sc"]] for r in bond["list"] if r[i["sc"]] and r[i["stk"]] and r[i["conv"]] and r[i["stk"]] > r[i["conv"]] and (r[i["bal"]] or 0) > 0 and (r[i["end"]] or "") > bond["date"]})


def count(p):
    """給註記用：預設規則這一週有幾檔。只有數量，沒有代號。"""
    return sum(any(e[0] == p["wk"][-1] and e[1] & 7 == 7 for e in s[12]) for s in p["s"])
