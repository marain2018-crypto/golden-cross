"""策略八（大盤）：紅綠燈分數、法人期現貨與選擇權部位、夜盤早報、選擇權壓力支撐的移動。
資料：FinMind 公開 API（整理自期交所、證交所每日公布）。分數與燈號的定義和回測完全相同，不偷看未來：
分數＝外資選擇權偏多、外資台指期 5 天加碼、小台散戶偏空 這三項「在過去 250 天排第幾」的平均。60 分以上綠燈、35 分以下紅燈。"""
import json, re, time
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests

import opt

API = "https://api.finmindtrade.com/api/v4/data"
WIN, KEEP, UP, DOWN = 250, 300, 60, 35
GAPS = (1, 5, 20)
ROWS = [   # 代號, 誰, 在哪裡, 單位, 種類（pos 淨部位、flow 20 天累計買賣超、bal 餘額）, 小數
    ("ff", "外資", "台指期", "口", "pos", 0), ("fo", "外資", "選擇權", "億", "pos", 1), ("fs", "外資", "現貨 20 天累計", "億", "flow", 0),
    ("is", "投信", "現貨 20 天累計", "億", "flow", 0), ("if", "投信", "台指期", "口", "pos", 0),
    ("ds", "自營商", "現貨 20 天累計", "億", "flow", 0), ("do", "自營商", "選擇權", "億", "pos", 1),
    ("rt", "散戶", "小台", "口", "pos", 0), ("mg", "散戶", "上市融資餘額", "億", "bal", 0),
]
STUDY = Path(__file__).with_name("flow_study.json")


def note(kind, text):
    print(f"::{kind} title=策略八::" + re.sub(r"\s+", " ", str(text))[:400])


def fm(dataset, start, code=None, end=None):
    p = {"dataset": dataset, "start_date": start, **({"data_id": code} if code else {}), **({"end_date": end} if end else {})}
    for i in range(3):
        try:
            q = requests.get(API, params=p, timeout=90)
            q.raise_for_status()
            j = q.json()
            if j.get("status") != 200:
                raise RuntimeError(j.get("msg"))
            return pd.DataFrame(j["data"])
        except Exception as e:
            err = e
            time.sleep(6 * (i + 1))
    raise RuntimeError(f"{dataset} {code or ''}: {type(err).__name__} {str(err)[:80]}")


def raw(start, get=fm):
    """一次抓齊原始資料。回傳 {名稱: DataFrame}。"""
    r = {"ix": get("TaiwanStockPrice", start, "TAIEX")}
    for c in ("TX", "MTX"):
        r["d" + c] = get("TaiwanFuturesDaily", start, c)
        r["i" + c] = get("TaiwanFuturesInstitutionalInvestors", start, c)
    r["io"] = get("TaiwanOptionInstitutionalInvestors", start, "TXO")
    r["cash"] = get("TaiwanStockTotalInstitutionalInvestors", start)
    r["mg"] = get("TaiwanStockTotalMarginPurchaseShortSale", start)
    return r


def series(r):
    """整理成每日序列（索引＝加權指數的交易日）。部位單位：口、億元。"""
    i = r["ix"]
    i = i[i.close > 0].drop_duplicates("date", keep="last").set_index("date").sort_index()
    D = i.index
    day = lambda d, v: v.groupby(d).sum(min_count=1).reindex(D)
    lots = lambda d: d.long_open_interest_balance_volume - d.short_open_interest_balance_volume

    def who(d, name, n):
        m = d.institutional_investors == name
        return day(d.date[m], n[m])
    tx, mx, io = r["iTX"], r["iMTX"], r["io"]
    oi = r["dMTX"]
    oi = oi[(oi.trading_session == "position") & oi.contract_date.astype(str).str.fullmatch(r"\d{6}")]
    oi = day(oi.date, oi.open_interest)
    small = -sum(who(mx, k, lots(mx)) for k in ("外資", "投信", "自營商"))
    amt = io.long_open_interest_balance_amount - io.short_open_interest_balance_amount
    call = io.call_put.astype(str).str.contains("買")
    side = lambda k: (who(io[call], k, amt[call]) - who(io[~call], k, amt[~call])) / 1e5      # 千元 → 億
    c = r["cash"]
    net = (c.buy - c.sell) / 1e8
    cash = lambda f: day(c.date[c.name.map(f)], net[c.name.map(f)])
    m = r["mg"]
    m = m[m.name == "MarginPurchaseMoney"]
    s = pd.DataFrame({"ix": i.close.astype(float), "ff": who(tx, "外資", lots(tx)) + who(mx, "外資", lots(mx)).fillna(0) / 4,
                      "fo": side("外資"), "do": side("自營商"), "if": who(tx, "投信", lots(tx)) + who(mx, "投信", lots(mx)).fillna(0) / 4,
                      "fs": cash(lambda n: n.startswith("Foreign")).rolling(20).sum(), "is": cash(lambda n: n == "Investment_Trust").rolling(20).sum(),
                      "ds": cash(lambda n: n.startswith("Dealer")).rolling(20).sum(), "rt": small, "rr": small / oi,
                      "mg": day(m.date, m.TodayBalance) / 1e8}, index=D)
    return s


def score(s):
    pr = lambda x: x.rolling(WIN, min_periods=200).rank(pct=True) * 100
    c = pd.DataFrame({"fo": pr(s.fo), "ff": pr(s.ff.diff(5)), "rt": 100 - pr(s.rr)})
    return c, c.mean(axis=1, skipna=False)


def night(r, last):
    """最近一次夜盤（隸屬下一個交易日）。沒有新的夜盤就回傳 None。"""
    d = r["dTX"]
    d = d[(d.trading_session == "after_market") & (d.volume > 0) & d.contract_date.astype(str).str.fullmatch(r"\d{6}")]
    d = d[d.date > last]
    if d.empty:
        return None
    x = d[d.date == d.date.max()].sort_values("volume").iloc[-1]
    ref = float(x.close - x.spread)
    if not (x.close > 0 and ref > 0 and abs(x.close / ref - 1) < .12):
        return None
    return {"d": x.date, "m": str(x.contract_date), "c": float(x.close), "h": float(x["max"]), "l": float(x["min"]), "ref": ref, "p": round((x.close / ref - 1) * 100, 2)}


def walls(days, get=opt.finmind):
    """近月選擇權各履約價未平倉：今天，以及 1、5、20 個交易日前。"""
    want = [days[-1]] + [days[-1 - g] for g in GAPS]
    tab = {}
    for d in dict.fromkeys(want):
        tab[d] = opt.tables(get("TaiwanOptionDaily", "TXO", d, d))
        time.sleep(.5)
    t0 = date.fromisoformat(days[-1])
    codes = sorted((opt.expiry(c), c) for c in tab[days[-1]] if len(c) == 6 and (opt.expiry(c) - t0).days > 2)
    if not codes:
        raise ValueError("找不到近月選擇權")
    code = codes[0][1]
    s = opt.summary(tab[days[-1]][code], code, t0)
    F = s["F"]
    ks = [k for k in tab[days[-1]][code].index if abs(k / F - 1) < .115]
    get_ = lambda d, col: [int(v) for v in tab[d][code][col].reindex(ks).fillna(0)] if code in tab[d] else None
    return {"m": code, "x": str(codes[0][0]), "F": F, "k": [int(k) for k in ks], "d": want, "c": [get_(d, "coi") for d in want], "p": [get_(d, "poi") for d in want]}


def page(r, get_opt=opt.finmind, now=None):
    s = series(r)
    c, sc = score(s)
    ok = sc.dropna().index
    if len(ok) < KEEP:
        raise ValueError(f"分數只有 {len(ok)} 天")
    last = ok[-1]
    s, c, sc = s.loc[:last], c.loc[:last], sc.loc[:last]
    rows = []
    for k, who, where, unit, kind, dp in ROWS:
        v = s[k].dropna()
        if len(v) < KEEP:
            raise ValueError(f"{who}{where} 只有 {len(v)} 天")
        rows.append({"k": k, "n": who, "m": where, "u": unit, "t": kind, "last": v.index[-1], "v": [round(float(x), dp) if dp else int(round(x)) for x in s[k].ffill()[-KEEP:]]})
    q = lambda x: [round(float(v), 1) for v in x[-KEEP:]]
    out = {"date": last, "days": list(s.index[-KEEP:]), "ix": q(s.ix), "sc": q(sc), "co": {k: q(c[k]) for k in c}, "rows": rows, "night": night(r, last),
           "study": json.loads(STUDY.read_text("utf-8")) if STUDY.exists() else None}
    try:
        out["opt"] = walls(list(s.index), get_opt)
    except Exception as e:
        out["opt"], out["optErr"] = None, f"{type(e).__name__} {str(e)[:80]}"
    return out


def run(today=None):
    today = today or (datetime.utcnow() + timedelta(hours=8)).date()
    p = page(raw((today - timedelta(900)).isoformat()))
    late = {x["n"] + x["m"]: x["last"][5:] for x in p["rows"] if x["last"] < p["date"]}
    note("warning" if p.get("optErr") else "notice", f"{p['date']} 分數 {p['sc'][-1]}，夜盤 {p['night'] and p['night']['d']}" + (f"，較晚公布 {late}" if late else "") + (f"，選擇權 {p['optErr']}" if p.get("optErr") else ""))
    return p


def demo(day, n=620):
    """模擬資料：和正式資料同樣的欄位，走同一套計算。"""
    g = np.random.default_rng(88)
    D = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(end=day, periods=n)]
    walk = lambda m, k, v: m + np.array([x for x in _ar(g, n, k, v)])
    ix = 21000 * np.exp(np.cumsum(g.normal(.0008, .011, n)))
    r = {"ix": pd.DataFrame({"date": D, "close": ix.round(2)})}
    fut = []
    nx = (pd.Timestamp(day) + pd.offsets.BDay(1)).strftime("%Y-%m-%d")
    for d, c in zip(D, ix):
        fut.append([d, "202701", "position", c, c + 60, c - 60, 0., 40000, 90000])
    c = ix[-1] * .991
    fut += [[nx, "202701", "after_market", round(c), round(c + 190), round(c - 80), round(c - ix[-1]), 30000, 0], [nx, "202702", "after_market", round(c), round(c), round(c), -300., 40, 0]]
    r["dTX"] = pd.DataFrame(fut, columns=["date", "contract_date", "trading_session", "close", "max", "min", "spread", "volume", "open_interest"])
    r["dMTX"] = r["dTX"].assign(open_interest=(50000 + 6000 * np.sin(np.arange(len(fut)) / 9)).astype(int))

    def who(base, amount=False):
        o = []
        for name, (m, v) in base.items():
            w = walk(m, .965, v)
            o.append(pd.DataFrame({"date": D, "institutional_investors": name, "long_open_interest_balance_volume": (60000 + w / 2).astype(int), "short_open_interest_balance_volume": (60000 - w / 2).astype(int),
                                   "long_open_interest_balance_amount": (1e6 + w / 2).astype(int), "short_open_interest_balance_amount": (1e6 - w / 2).astype(int)}))
        return pd.concat(o, ignore_index=True)
    r["iTX"] = who({"外資": (-60000, 2600), "投信": (60000, 900), "自營商": (-3000, 700)})
    r["iMTX"] = who({"外資": (-4000, 900), "投信": (300, 90), "自營商": (-500, 500)})
    r["io"] = pd.concat([who({"外資": (2e5, 9e4), "投信": (-1e5, 2e4), "自營商": (1e5, 6e4)}).assign(call_put="買權"), who({"外資": (1e5, 9e4), "投信": (0, 2e4), "自營商": (1e5, 6e4)}).assign(call_put="賣權")], ignore_index=True)
    o = []
    for nm, sd in (("Foreign_Investor", 150), ("Foreign_Dealer_Self", 0), ("Investment_Trust", 30), ("Dealer_self", 15), ("Dealer_Hedging", 40), ("total", 200)):
        x = g.normal(0, 1, n) * sd * 1e8
        o.append(pd.DataFrame({"date": D, "name": nm, "buy": 1e11 + x, "sell": 1e11}))
    r["cash"] = pd.concat(o, ignore_index=True)
    r["mg"] = pd.DataFrame({"date": D[:-1], "name": "MarginPurchaseMoney", "TodayBalance": walk(3.2e11, .99, 2e9)[:-1]})

    def chain(ds, code, a, b):
        i = D.index(a)
        h, out = np.random.default_rng(i // 4 + 3), []
        F = ix[i]
        for k in range(int(F * .85 // 100 * 100), int(F * 1.15), 100):
            big = 3 if k % 500 == 0 else 1
            for cp, far in (("call", k - F), ("put", F - k)):
                base = 1500 * big * np.exp(-((far / F - .035 - (.01 if i % 7 < 3 else 0)) / .035) ** 2) + 40
                out.append({"date": a, "contract_date": "202702", "strike_price": float(k), "call_put": cp, "open_interest": int(base * h.uniform(.75, 1.25)), "volume": 10, "settlement_price": round(max(opt.black(F, k, .08, .22, "C" if cp == "call" else "P"), .1), 1), "close": 0., "trading_session": "position"})
        return out
    return page(r, chain)


def _ar(g, n, k, v):
    x = 0.
    for e in g.normal(0, v, n):
        x = x * k + e
        yield x
