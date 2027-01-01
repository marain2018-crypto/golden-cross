"""策略七「全球股市」：各國主要指數的每日收盤，換算成同一個起點的漲跌幅。
台股兩個指數先用 FinMind（整理自證交所、櫃買中心），其餘來自 Yahoo Finance。都是價格指數：不含股息、用當地貨幣計算。"""
import base64, re, time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

YEARS = 10
# 代號, 名稱, 地區, Yahoo 代號, 收盤後幾點（UTC）才採用當天的數字, 預設顯示
LIST = [
    ("TW", "台股加權", "亞洲", "^TWII", 6.5, 1), ("SOX", "費城半導體", "美洲", "^SOX", 21.5, 1), ("KR", "韓國首爾", "亞洲", "^KS11", 8, 1),
    ("JP", "日經 225", "亞洲", "^N225", 8, 1), ("SP", "標普 500", "美洲", "^GSPC", 21.5, 1), ("NQ", "那斯達克", "美洲", "^IXIC", 21.5, 1),
    ("DJ", "道瓊工業", "美洲", "^DJI", 21.5, 1), ("TO", "台股櫃買", "亞洲", "^TWOII", 6.5, 0), ("CN", "上海綜合", "亞洲", "000001.SS", 8, 0),
    ("HK", "香港恆生", "亞洲", "^HSI", 9, 0), ("IN", "印度", "亞洲", "^BSESN", 11, 0), ("DE", "德國 DAX", "歐洲", "^GDAXI", 17, 0),
    ("UK", "英國富時", "歐洲", "^FTSE", 17, 0), ("FR", "法國 CAC", "歐洲", "^FCHI", 17, 0), ("EU", "歐洲 50", "歐洲", "^STOXX50E", 17.5, 0),
]
TAIWAN = {"TW": "TAIEX", "TO": "TPEx"}


def note(kind, text):
    print(f"::{kind} title=策略七::" + re.sub(r"\s+", " ", str(text))[:400])


def clean(s, hour, now):
    """去掉空值、重複、週末、以及還沒收盤的當天。"""
    s = s[~s.index.duplicated(keep="last")].sort_index().dropna()
    s = s[(s > 0) & (s.index.dayofweek < 5)]
    done = [now >= d.to_pydatetime().replace(tzinfo=timezone.utc) + timedelta(hours=hour) for d in s.index[-3:]]
    return s[: len(s) - done[::-1].index(True)] if any(done) else s[:-3]


def yahoo(ticker, start):
    import yfinance as yf
    x = yf.Ticker(ticker).history(start=start, interval="1d", auto_adjust=False)["Close"]
    x.index = pd.DatetimeIndex([pd.Timestamp(d.date()) for d in x.index])
    return x


def taiwan(code, start):
    import chip
    return chip.index_history(code, start)["c"]


def fetch(old, now=None, get=yahoo, tw=taiwan, wait=1):
    """回傳 {代號: 每日收盤}；抓不到的沿用上一份，並記下原因。"""
    now = now or datetime.now(timezone.utc)
    start = f"{now.year - YEARS}-01-01" if now.month > 1 else f"{now.year - YEARS - 1}-12-01"
    res, bad = {}, {}
    for k, name, area, t, hour, on in LIST:
        err = None
        for f, a in ([(tw, TAIWAN[k])] if k in TAIWAN else []) + [(get, t), (get, t)]:
            try:
                s = clean(f(a, start), hour, now)
                if len(s) < 200:
                    raise ValueError(f"只有 {len(s)} 天")
                jump = (s / s.shift() - 1).abs().max()
                if jump > .3:
                    raise ValueError(f"單日變動 {jump:.0%}，資料不可信")
                if k in res and len(res[k]) and res[k].index[-1] >= s.index[-1]:
                    break
                res[k] = s
                if (now.date() - s.index[-1].date()).days <= 4:
                    break                                    # 夠新就不用再試備援
            except Exception as e:
                err = f"{type(e).__name__} {str(e)[:40]}"
            time.sleep(wait)
        if k not in res:
            bad[name] = err or "沒有資料"
            if k in old:
                res[k] = old[k]
        elif k in old and old[k].index[-1] > res[k].index[-1]:
            res[k] = pd.concat([res[k], old[k][old[k].index > res[k].index[-1]]])
    return res, bad


def page(res, bad=None):
    if "TW" not in res or len(res) < 4:
        raise ValueError(f"只抓到 {len(res)} 個市場：{bad}")
    use = [x for x in LIST if x[0] in res]
    days = sorted(set().union(*[set(res[x[0]].index) for x in use]))
    M = np.array([res[x[0]].reindex(days).to_numpy(float) for x in use], "<f4")
    return {"date": str(max(s.index[-1] for s in res.values()).date()), "days": [int((d - pd.Timestamp(0)).days) for d in days],
            "m": [{"k": k, "n": n, "a": a, "on": on, "last": str(res[k].index[-1].date())} for k, n, a, t, h, on in use],
            "v": base64.b64encode(M.tobytes()).decode(), "bad": bad or {}}


def back(p):
    """把上一份網頁資料還原成 {代號: 收盤}，當作備援。"""
    if not p or "v" not in p:
        return {}
    M = np.frombuffer(base64.b64decode(p["v"]), "<f4").reshape(len(p["m"]), -1)
    idx = pd.to_datetime(np.array(p["days"]), unit="D")
    return {m["k"]: pd.Series(M[i].astype(float), idx).dropna() for i, m in enumerate(p["m"])}


def demo(day):
    """模擬資料：虛構的走勢。"""
    rng = np.random.default_rng(77)
    idx = pd.bdate_range(end=day, periods=2600)
    g = rng.normal(.0003, .006, 2600)
    return {k: pd.Series(rng.uniform(3000, 30000) * np.exp(np.cumsum(g * rng.uniform(.6, 1.3) + rng.normal(0, .0085 if k in ("SOX", "KR") else .006, 2600))), idx)[rng.random(2600) > .03]
            for k, *_ in LIST}
