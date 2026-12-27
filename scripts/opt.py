"""策略三：台指選擇權壓力支撐、三大法人台指期成本估算、課程訊號與回測。
資料：FinMind 公開 API（整理自期交所每日行情）、Yahoo Finance 加權指數 15 分 K 與日 K。
所有權利金理論價用 Black-76、利率 0；單位為指數點，選擇權 1 點 50 元、台指期 1 點 200 元。"""
import math, re, time
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import requests

API = "https://api.finmindtrade.com/api/v4/data"
HIST = 60                   # 回測用的選擇權歷史天數
BB_N, BB_K = 24, 1.98       # 課程「天地合捕」圖上的布林通道參數
PIVOT = 3                   # 日 K 轉折點左右各幾根
COST = 2.0                  # 回測每一腳每次進出的滑價＋手續費（點）
TAX = 0.001                 # 選擇權交易稅：權利金千分之一
WHO = {"外資": "外資", "投信": "投信", "自營商": "自營商"}
# 國曆固定假日；農曆假日與颱風假無法預知，網頁上會註明以期交所公告為準
FIXED = {(1, 1), (2, 28), (4, 4), (4, 5), (5, 1), (9, 28), (10, 10), (10, 25), (12, 25)}
def closed(d):
    """週末、國定假日，以及假日逢週六補週五、逢週日補週一。"""
    off = lambda x: (x.month, x.day) in FIXED
    return d.weekday() > 4 or off(d) or (d.weekday() == 4 and off(d + timedelta(1))) or (d.weekday() == 0 and off(d - timedelta(1)))


N = lambda x: .5 * math.erfc(-x / math.sqrt(2))


def finmind(dataset, code, start, end):
    for i in range(3):
        try:
            q = requests.get(API, params=dict(dataset=dataset, data_id=code, start_date=start, end_date=end), timeout=60)
            q.raise_for_status()
            j = q.json()
            if j.get("status") != 200:
                raise RuntimeError(j.get("msg"))
            return j["data"]
        except Exception as e:
            err = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"{dataset} {start}: {type(err).__name__} {err}")


# ---------- 契約 ----------
def expiry(code):
    """202612W4＝12 月第 4 個星期三；F4＝第 4 個星期五；202701＝第 3 個星期三。遇假日順延。"""
    y, m = int(code[:4]), int(code[4:6])
    wd, n = (4, int(code[7])) if code[6:7] == "F" else (2, int(code[7]) if code[6:7] == "W" else 3)
    d = date(y, m, 1)
    d += timedelta((wd - d.weekday()) % 7 + 7 * (n - 1))
    while closed(d):
        d += timedelta(1)
    return d


def settled(code, tdays):
    """實際結算日：表定日期起第一個真的有開盤的日子；還沒到就用表定日期。tdays 為已排序的交易日。"""
    e = expiry(code)
    return next((d for d in tdays if d >= e), e)


def black(F, K, T, s, cp):
    if T <= 0 or s <= 0:
        return max(F - K, 0) if cp == "C" else max(K - F, 0)
    v = s * math.sqrt(T)
    a = (math.log(F / K) + v * v / 2) / v
    c = F * N(a) - K * N(a - v)
    return c if cp == "C" else c - F + K


def implied(F, K, T, straddle):
    lo, hi = .01, 5.
    f = lambda s: black(F, K, T, s, "C") + black(F, K, T, s, "P") - straddle
    if T <= 0 or f(lo) > 0 or f(hi) < 0:
        return None
    for _ in range(60):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if f(m) < 0 else (lo, m)
    return (lo + hi) / 2


def below(F, K, T, s):
    """市場隱含的「到期時指數 <= K」機率。"""
    v = s * math.sqrt(T)
    return N((math.log(K / F) + v * v / 2) / v) if v > 0 else float(F <= K)


def tables(rows):
    """把一天的原始資料整理成 {契約: DataFrame(index=履約價, cols=c/p 的 oi, px, vol)}，只用一般交易時段。"""
    d = pd.DataFrame(rows)
    d = d[(d.trading_session == "position") & d.contract_date.str.fullmatch(r"\d{6}([WF]\d)?")]
    out = {}
    for code, g in d.groupby("contract_date"):
        if g.duplicated(["strike_price", "call_put"]).any():
            raise ValueError(f"{code} 履約價重複")
        g = g.assign(px=g.settlement_price.where(g.settlement_price > 0, g.close))
        t = g.pivot(index="strike_price", columns="call_put", values=["open_interest", "px", "volume"]).fillna(0)
        t.columns = [b[0] + {"open_interest": "oi", "px": "px", "volume": "v"}[a] for a, b in t.columns]
        if {"coi", "poi"} <= set(t.columns) and t.coi.sum() + t.poi.sum() > 0:
            out[code] = t.sort_index()
    return out


def summary(t, code, day):
    """一個契約的遠期價、隱含波動率、壓力支撐、最大痛點。資料不足時回傳 None。"""
    x = expiry(code)
    T = (x - day).days / 365
    both = t[(t.cpx > 0) & (t.ppx > 0)]
    if T <= 0 or len(both) < 5:
        return None
    k = (both.cpx - both.ppx).abs().idxmin()
    F = float(k + both.cpx[k] - both.ppx[k])       # 買賣權平價推得的到期指數預期值
    straddle = float(both.cpx[k] + both.ppx[k])
    iv = implied(F, float(k), T, straddle)
    if not iv:
        return None
    def wall(side, up):
        s = t[(t.index > F) if up else (t.index < F)]
        s = s[s[side + "oi"] > 0].sort_values([side + "oi"], ascending=False, kind="stable").head(3)
        res = []
        for K, r in s.iterrows():
            pr = below(F, K, T, iv)
            res.append({"k": float(K), "oi": int(r[side + "oi"]), "px": float(r[side + "px"]),
                        "be": round(float(K + r.cpx if up else K - r.ppx), 1), "p": round(pr if up else 1 - pr, 3)})
        return res
    ks = t.index.to_numpy(float)
    pain = [float((t.coi * np.clip(s - ks, 0, None)).sum() + (t.poi * np.clip(ks - s, 0, None)).sum()) for s in ks]
    return {"code": code, "exp": x.isoformat(), "days": (x - day).days, "F": round(F, 1), "atm": float(k), "iv": round(iv, 4),
            "straddle": round(straddle, 1), "R": wall("c", True), "S": wall("p", False), "pain": float(ks[int(np.argmin(pain))]),
            "coi": int(t.coi.sum()), "poi": int(t.poi.sum()), "pcr": round(float(t.poi.sum() / max(t.coi.sum(), 1)) * 100, 1)}


def pick(sums):
    """最近週選（含週三、週五）與最近月選。"""
    s = sorted(sums, key=lambda a: (a["exp"], a["code"]))
    return next((a["code"] for a in s if len(a["code"]) > 6), None), next((a["code"] for a in s if len(a["code"]) == 6), None)


# ---------- 法人台指期 ----------
def inst_cost(rows, settle):
    """淨部位加權成本估算：同方向加碼用當日該方向平均成交價加權；減碼成本不變；翻倉重算。"""
    d = pd.DataFrame(rows)
    out = {}
    for who, g in d.groupby("institutional_investors"):
        if who not in WHO:
            continue
        g = g.sort_values("date")
        rec, cost, prev, fresh = [], None, None, 0.0
        for r in g.itertuples():
            px = lambda a, v: a * 1000 / (v * 200) if v else None
            bl, sl = px(r.long_deal_amount, r.long_deal_volume), px(r.short_deal_amount, r.short_deal_volume)
            pos = r.long_open_interest_balance_volume - r.short_open_interest_balance_volume
            mark = settle.get(r.date) or bl or sl
            add = (bl if pos > 0 else sl) or mark
            if prev is None:
                cost, fresh = mark, 0.0
            elif pos == 0:
                cost, fresh = None, 0.0
            elif prev == 0 or pos * prev < 0:
                cost, fresh = add, 1.0
            elif abs(pos) > abs(prev):
                w = (abs(pos) - abs(prev)) / abs(pos)
                cost, fresh = cost * (1 - w) + add * w, fresh * (1 - w) + w
            rec.append({"t": r.date, "bl": bl and round(bl, 1), "sl": sl and round(sl, 1), "lv": int(r.long_deal_volume), "sv": int(r.short_deal_volume),
                        "lo": int(r.long_open_interest_balance_volume), "so": int(r.short_open_interest_balance_volume),
                        "net": int(pos), "cost": cost and round(cost, 1), "fresh": round(fresh, 3), "mark": mark and round(mark, 1)})
            prev = pos
        out[who] = rec
    return out


# ---------- 課程訊號 ----------
def bands(b):
    ma = b.c.rolling(BB_N).mean()
    sd = b.c.rolling(BB_N).std(ddof=0)
    b = b.assign(ma=ma, ub=ma + BB_K * sd, lb=ma - BB_K * sd)
    pc, pu, pl = b.c.shift(), b.ub.shift(), b.lb.shift()
    b["up"] = (b.c > b.ub) & (pc <= pu)      # 突破天線
    b["dn"] = (b.c < b.lb) & (pc >= pl)      # 跌破地線
    return b


def pivots(d):
    """過壓／破撐：收盤突破最近一個已確認的轉折高點／跌破轉折低點。轉折要等右邊 PIVOT 根走完才算確認，不偷看未來。"""
    w = 2 * PIVOT + 1
    ph = d.h.where(d.h == d.h.rolling(w, center=True).max()).shift(PIVOT).ffill()
    pl = d.l.where(d.l == d.l.rolling(w, center=True).min()).shift(PIVOT).ffill()
    pc = d.c.shift()
    return d.assign(ph=ph, pl=pl, over=(d.c > ph) & (pc <= ph.shift()), under=(d.c < pl) & (pc >= pl.shift()))


# ---------- 回測 ----------
def stat(x):
    x = [float(a) for a in x]
    if not x:
        return {"n": 0}
    eq = np.cumsum(x)
    dd = float((np.maximum.accumulate(np.r_[0, eq]) - np.r_[0, eq]).max())
    return {"n": len(x), "win": round(sum(a > 0 for a in x) / len(x), 3), "avg": round(float(np.mean(x)), 1), "sum": round(float(eq[-1]), 1),
            "worst": round(min(x), 1), "best": round(max(x), 1), "dd": round(dd, 1)}


def final_price(b, day):
    """最後結算價近似：到期日加權指數最後 30 分鐘。"""
    x = b[b.index.date == day]
    return float(x.c.iloc[-2:].mean()) if len(x) else None


LEGS = {   # 課程原版與優化版：(買+1/賣-1, C/P, 相對價平的點數)
    "BC": ("dn", [(1, "C", 200)]), "BP": ("up", [(1, "P", -200)]), "SC": ("up", [(-1, "C", 0)]), "SP": ("dn", [(-1, "P", 0)]),
    "SP+": ("dn", [(-1, "P", 0), (1, "P", -400)]), "SC+": ("up", [(-1, "C", 0), (1, "C", 400)])}


def replay(b, daily, hist, kind):
    """依課程規則逐根 15 分 K 模擬。hist：{日期: [契約摘要]}。只用進場前一日的隱含波動率。"""
    days = sorted(hist)
    tdays = sorted({t.date() for t in b.index})
    seen = {s["code"] for d in days for s in hist[d]}
    isk = lambda c: (c[6:7] == "F") == (kind == "F")
    exps = sorted((settled(c, tdays), c) for c in seen if isk(c))
    regime, cur = {}, 0
    for t, r in daily.iterrows():
        cur = 1 if r.over else -1 if r.under else cur
        regime[t.date()] = cur
    rdays = sorted(regime)
    out = {}
    for name, (sig, legs) in LEGS.items():
        plus, res, pos = name.endswith("+"), [], None
        rows = list(b.itertuples())
        for i, r in enumerate(rows):
            now = r.Index
            if pos:
                e, S = pos["exp"], r.c
                end = i + 1 == len(rows) or rows[i + 1].Index.date() != now.date()
                T = max((datetime.combine(e, datetime.min.time()) + timedelta(hours=13.5) - now.to_pydatetime()).total_seconds(), 0) / 31536000
                settle = now.date() >= e and end
                if settle or getattr(r, "up" if sig == "dn" else "dn"):
                    F = final_price(b, now.date()) if settle else S
                    val = sum(q * black(F, k, 0 if settle else T, pos["iv"], cp) for q, cp, k in pos["legs"])
                    fee = 0 if settle else sum(COST + TAX * black(F, k, T, pos["iv"], cp) for _, cp, k in pos["legs"])
                    res.append({"in": pos["t"], "out": str(now)[:16], "pl": val - pos["paid"] - pos["fee"] - fee, "how": "結算" if settle else "反向訊號"})
                    pos = None
                    continue
            if pos or not getattr(r, sig):
                continue
            prev = [d for d in days if d < now.date().isoformat()]
            ex = [(e, c) for e, c in exps if e > now.date()]
            if not prev or not ex:
                continue
            if plus:      # 優化版：日 K 已破撐時不做多方、已過壓時不做空方
                p = [d for d in rdays if d < now.date()]
                if p and regime[p[-1]] == (-1 if sig == "dn" else 1):
                    continue
            e, code = ex[0]
            iv = next((s["iv"] for s in hist[prev[-1]] if s["code"] == code), None) or (hist[prev[-1]][0]["iv"] if hist[prev[-1]] else None)
            if not iv:
                continue
            T = (datetime.combine(e, datetime.min.time()) + timedelta(hours=13.5) - now.to_pydatetime()).total_seconds() / 31536000
            atm = round(r.c / 100) * 100
            L = [(q, cp, atm + off) for q, cp, off in legs]
            px = [black(r.c, k, T, iv, cp) for _, cp, k in L]
            pos = {"exp": e, "iv": iv, "legs": L, "t": str(now)[:16], "paid": sum(q * a for (q, _, _), a in zip(L, px)),
                   "fee": sum(COST + TAX * a for a in px)}
        out[name] = {**stat([x["pl"] for x in res]), "trades": [{**x, "pl": round(x["pl"], 1)} for x in res[-12:]]}
    return out


def wall_test(hist, daily, b):
    """壓力支撐守住率，並和市場隱含機率比較：實際高於隱含，才代表未平倉量有額外參考價值。"""
    days, px = sorted(hist), {t.date().isoformat(): r for t, r in daily.iterrows()}
    tdays = [t.date() for t in daily.index]
    res = {}
    for kind in ("週選", "月選"):
        rows, nxt = [], []
        for i, d in enumerate(days):
            w, m = pick(hist[d])
            code = w if kind == "週選" else m
            s = next((x for x in hist[d] if x["code"] == code), None)
            if not s or len(s["R"]) < 1 or len(s["S"]) < 1:
                continue
            if i + 1 < len(days) and days[i + 1] in px:
                q = px[days[i + 1]]
                nxt.append((q.h <= max(x["k"] for x in s["R"]), q.l >= min(x["k"] for x in s["S"])))
            e = settled(code, tdays)
            if e <= tdays[-1]:
                f = final_price(b, e) or float(px[e.isoformat()].c)
                if f:
                    rows.append((code, d, s, f))
        first = {}
        for code, d, s, f in rows:          # 每個契約只取第一次成為最近契約的那天，避免重複計算
            first.setdefault(code, (s, f))
        T = []
        for j in range(3):
            a = [(f <= s["R"][j]["k"], s["R"][j]["p"]) for s, f in first.values() if len(s["R"]) > j]
            c = [(f >= s["S"][j]["k"], s["S"][j]["p"]) for s, f in first.values() if len(s["S"]) > j]
            mean = lambda z, q: round(float(np.mean([y[q] for y in z])), 3) if z else None
            T.append({"R": mean(a, 0), "Rp": mean(a, 1), "S": mean(c, 0), "Sp": mean(c, 1), "n": len(a)})
        res[kind] = {"rank": T, "next": {"n": len(nxt), "hi": round(float(np.mean([a for a, _ in nxt])), 3) if nxt else None,
                                         "lo": round(float(np.mean([a for _, a in nxt])), 3) if nxt else None}}
    return res


def breakout_test(d, ahead=5):
    f = d.c.shift(-ahead) / d.c - 1
    ok = f.notna() & d.ph.notna() & d.pl.notna()
    g = lambda m: {"n": int((m & ok).sum()), "up": round(float((f[m & ok] > 0).mean()), 3) if (m & ok).any() else None,
                   "avg": round(float(f[m & ok].mean()) * 100, 2) if (m & ok).any() else None}
    return {"ahead": ahead, "years": round(len(d) / 245, 1), "over": g(d.over), "under": g(d.under), "all": g(pd.Series(True, index=d.index))}


# ---------- 組裝 ----------
def build(days_rows, cache, inst_rows, fut_rows, bars, daily):
    """days_rows：{日期: 原始選擇權列}（至少最新一天）；cache：{日期: [摘要]}。"""
    tab = {d: tables(r) for d, r in days_rows.items()}
    hist = dict(cache)
    for d, t in tab.items():
        hist[d] = [s for s in (summary(x, c, date.fromisoformat(d)) for c, x in t.items()) if s]
    hist = {d: hist[d] for d in sorted(hist)[-HIST:] if hist[d]}
    today = max(d for d in tab if hist.get(d))
    prevs = [d for d in sorted(tab) if d < today]
    old = tab[prevs[-1]] if prevs else {}
    cons = []
    for s in sorted(hist[today], key=lambda a: (a["exp"], a["code"]))[:8]:
        t = tab[today][s["code"]]
        o = old.get(s["code"])
        dif = lambda col: (t[col] - (o[col].reindex(t.index).fillna(0) if o is not None else 0)).astype(int)
        cc, pc = dif("coi"), dif("poi")
        known = o is not None
        s = {**s, "R": [{**x, "chg": int(cc[x["k"]]) if known else None} for x in s["R"]], "S": [{**x, "chg": int(pc[x["k"]]) if known else None} for x in s["S"]]}
        z = t[(t.index > s["F"] * .86) & (t.index < s["F"] * 1.14)]
        s["ch"] = {"k": [int(x) for x in z.index], "co": [int(x) for x in z.coi], "po": [int(x) for x in z.poi], "cp": [round(float(x), 1) for x in z.cpx],
                   "pp": [round(float(x), 1) for x in z.ppx], "cd": [int(x) for x in cc[z.index]] if known else None, "pd": [int(x) for x in pc[z.index]] if known else None}
        cons.append(s)
    wk, mo = pick(cons)
    f = pd.DataFrame(fut_rows)
    f = f[(f.trading_session == "position") & f.contract_date.str.fullmatch(r"\d{6}") & (f.settlement_price > 0)]
    near = f.sort_values(["date", "contract_date"]).groupby("date").first()
    settle = near.settlement_price.to_dict()
    fd = max(settle)
    ds = sorted(settle)
    b, d = bands(bars), pivots(daily)
    tail = b[b.index.date >= sorted(set(b.index.date))[-10:][0]]
    r = lambda x, k=1: [None if pd.isna(v) else round(float(v), k) for v in x]
    marks = [{"t": str(t)[:16], "s": "up" if x.up else "dn"} for t, x in b[b.up | b.dn].iterrows()]
    brk = [{"t": str(t.date()), "s": "over" if x.over else "under"} for t, x in d[d.over | d.under].tail(6).iterrows()]
    z = d.iloc[-1]
    return {"date": today, "week": wk, "month": mo, "cons": cons,
            "fut": {"date": fd, "month": str(near.contract_date[fd]), "settle": settle[fd], "close": float(near.close[fd]),
                    "chg": round(settle[fd] - settle[ds[-2]], 1) if len(ds) > 1 else None},
            "inst": {k: v[-60:] for k, v in inst_cost(inst_rows, settle).items()}, "instn": len({x["date"] for x in inst_rows}),
            "bars": {"t": [str(t)[:16] for t in tail.index], **{k: r(tail[k]) for k in ("o", "h", "l", "c", "ma", "ub", "lb")}}, "marks": marks[-12:],
            "daily": {"date": str(d.index[-1].date()), "close": round(float(z.c), 1), "ph": r([z.ph])[0], "pl": r([z.pl])[0], "events": brk,
                      "t": [str(t.date()) for t in d.index[-120:]], **{k: r(d[k].iloc[-120:]) for k in ("o", "h", "l", "c")},
                      "phs": r(d.ph.iloc[-120:]), "pls": r(d.pl.iloc[-120:])},
            "bt": {"W": replay(b, d, hist, "W"), "F": replay(b, d, hist, "F"), "wall": wall_test(hist, d, b), "brk": breakout_test(d),
                   "days": len(hist), "from": min(hist), "bars_from": str(b.index[0])[:10]}}, hist


def yahoo():
    import yfinance as yf
    def get(period, interval):
        x = yf.download("^TWII", period=period, interval=interval, auto_adjust=False, progress=False, timeout=30, multi_level_index=False)
        x = x[["Open", "High", "Low", "Close"]].dropna()
        x.columns = list("ohlc")
        if x.index.tz is not None:
            x.index = x.index.tz_convert("Asia/Taipei").tz_localize(None)
        return x
    b, d = get("60d", "15m"), get("10y", "1d")
    if len(b) < 200 or len(d) < 500:
        raise RuntimeError(f"加權指數資料不足 {len(b)}/{len(d)}")
    return b, d


def run(cache, today=None):
    today = today or (datetime.utcnow() + timedelta(hours=8)).date()
    fut = finmind("TaiwanFuturesDaily", "TX", (today - timedelta(130)).isoformat(), today.isoformat())
    days = sorted({x["date"] for x in fut if x["trading_session"] == "position" and x["open_interest"] > 0})
    want, raw, end = days[-HIST:], {}, time.time() + 8 * 60
    for i, d in enumerate(reversed(want)):
        if d in cache and len(raw) >= 2:          # 最新兩天一定重抓：算增減、並修正盤後更正
            continue
        if time.time() > end or i > 200:
            break
        try:
            rows = finmind("TaiwanOptionDaily", "TXO", d, d)
        except Exception as e:
            print("選擇權", e)
            if not raw and i > 3:
                raise
            continue
        if rows and sum(x["open_interest"] for x in rows) > 0:
            if len(raw) < 2:
                raw[d] = rows
            else:
                cache[d] = [s for s in (summary(x, c, date.fromisoformat(d)) for c, x in tables(rows).items()) if s]
        time.sleep(1)
    if not raw:
        raise RuntimeError("沒有選擇權資料")
    ir = finmind("TaiwanFuturesInstitutionalInvestors", "TX", (today - timedelta(400)).isoformat(), today.isoformat())
    f2 = finmind("TaiwanFuturesDaily", "TX", (today - timedelta(400)).isoformat(), (today - timedelta(131)).isoformat())
    b, d = yahoo()
    return build(raw, cache, ir, f2 + fut, b, d)
