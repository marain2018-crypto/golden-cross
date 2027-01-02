"""策略八（個股）：10 種籌碼和 1、5、20 個交易日前相比變了多少。
借券賣出餘額、當沖來自證交所與櫃買中心；千張大戶、小股東來自集保結算所每週公布的股權分散表；
三大法人、融資融券、權證沿用策略一、四、六已經抓好的資料。歷史存在網站自己的加密檔 data/cxhist.json。"""
import base64, csv, io, json, re, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import requests

DAYS, WEEKS, BUDGET = 60, 30, 9 * 60
GAPS = (1, 5, 20)
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
MK = ("上市", "上櫃")
NONE = -2 ** 31
# 名稱, 單位, 增加是 1 或 -1（只影響顏色深淺的正負）, 哪一邊算進分數：u 加分、d 扣分。
# 依 2024/12～2026/12 的回測（chipsx_study.json）決定：只有外資買賣超、投信買超、借券賣出增加，前後兩段都有效；融資和一般說法相反，其他看不出關係。
KIND = [("外資", "張", 1, "ud"), ("投信", "張", 1, "u"), ("自營商", "張", 1, ""), ("千張大戶", "%", 1, ""), ("小股東", "%", -1, ""),
        ("融資", "張", -1, ""), ("融券", "張", -1, ""), ("借券賣出", "張", -1, "d"), ("當沖", "%", -1, ""), ("權證", "萬", 1, "")]
STUDY = Path(__file__).with_name("chipsx_study.json")
# 多大才算「明顯」：買賣超占「平均成交量×天數」的比例；融資券同理；大戶與當沖是百分點
BIG = {1: (.05, .03, .2, 10), 5: (.03, .015, .2, 7), 20: (.02, .01, .5, 5)}
num = lambda s: int(str(s).replace(",", "").strip() or 0)


def note(kind, text):
    print(f"::{kind} title=策略八::" + re.sub(r"\s+", " ", str(text))[:400])


def roc(day):
    y, m, d = day.split("-")
    return f"{int(y) - 1911}/{m}/{d}"


def parse_sbl(j, market, day):
    """融券借券賣出餘額表：取借券賣出當日餘額（張）。用「前日＋賣出－還券＋調整＝當日」核對。"""
    if market == "上市":
        if j.get("stat") != "OK" or j.get("date") != day.replace("-", ""):
            return None
        if not j.get("data"):
            return None
        F, data = j["fields"], j["data"]
    else:
        t = (j.get("tables") or [{}])[0]
        if t.get("date") != roc(day) or not t.get("data"):
            return None
        F, data = t["fields"], t["data"]
    if len(F) != 15 or "當日賣出" not in F[9] or "當日還券" not in F[10] or "當日調整" not in F[11] or "當日餘額" not in F[12]:
        raise ValueError(f"{market}借券欄位格式改變")
    out, bad = {}, 0
    for x in data:
        code = str(x[0]).strip()
        if len(x) == 15 and re.fullmatch(r"[1-9]\d{3}", code):
            a = [num(v) for v in x[8:13]]
            bad += a[0] + a[1] - a[2] + a[3] != a[4]
            out[code] = round(a[4] / 1000)
    if not out or bad > len(out) * .02:
        raise ValueError(f"{market}借券餘額核對不符 {bad}/{len(out)}")
    return out


def parse_dt(j, market, day):
    """當沖成交股數（張）。"""
    t = (j.get("tables") or [{}, {}])
    if len(t) < 2 or not t[1].get("data"):
        return None
    if (market == "上市" and j.get("date") != day.replace("-", "")) or (market == "上櫃" and t[1].get("date") != roc(day)):
        return None
    if not t[1].get("fields") or "證券代號" not in str(t[1]["fields"][0]):
        return None                                      # 沒有開盤的日子，官方回傳的是別的表
    F = [f.replace(" ", "") for f in t[1]["fields"]]
    if len(F) != 6 or F[3] != "當日沖銷交易成交股數":
        raise ValueError(f"{market}當沖欄位格式改變")
    out = {str(x[0]).strip(): round(num(x[3]) / 1000) for x in t[1]["data"] if re.fullmatch(r"[1-9]\d{3}", str(x[0]).strip())}
    return out or None


def get(kind, market, day):
    a, b = day.replace("-", ""), day.replace("-", "%2F")
    u = {("sbl", "上市"): f"https://www.twse.com.tw/rwd/zh/marginTrading/TWT93U?date={a}&response=json", ("sbl", "上櫃"): f"https://www.tpex.org.tw/www/zh-tw/margin/sbl?date={b}&response=json",
         ("dt", "上市"): f"https://www.twse.com.tw/rwd/zh/dayTrading/TWTB4U?date={a}&selectType=All&response=json", ("dt", "上櫃"): f"https://www.tpex.org.tw/www/zh-tw/intraday/stat?date={b}&type=Daily&response=json"}[kind, market]
    q = requests.get(u, headers=UA, timeout=30)
    q.raise_for_status()
    return (parse_sbl if kind == "sbl" else parse_dt)(q.json(), market, day)


def tdcc(rows):
    """股權分散表 → (日期, {代號: [千張以上持股%, 10 張以下持股%, 股東人數]})。第 15 級＝超過 1,000 張，1～3 級＝10 張以下，17 級＝合計。"""
    lv, day = {}, None
    for d, code, k, people, _, pct in rows:
        code = code.strip()
        if re.fullmatch(r"[1-9]\d{3}", code):
            day = d
            lv.setdefault(code, {})[int(k)] = (int(people), float(pct))
    out = {c: [v[15][1], round(v[1][1] + v[2][1] + v[3][1], 2), v[17][0]] for c, v in lv.items() if {1, 2, 3, 15, 17} <= set(v)}
    if len(out) < 1000 or not re.fullmatch(r"20\d{6}", day or ""):
        raise ValueError(f"集保資料不完整 {len(out)} 檔")
    return f"{day[:4]}-{day[4:6]}-{day[6:]}", out


def holders(weeks):
    """補最新一週；第一次另外抓開放資料平台的前一週，馬上就能比較。"""
    err = None
    def csv_():
        q = requests.get("https://opendata.tdcc.com.tw/getOD.ashx?id=1-5", headers=UA, timeout=120)
        q.raise_for_status()
        r = list(csv.reader(io.StringIO(q.content.decode("utf-8-sig"))))
        if r[0][:6] != ["資料日期", "證券代號", "持股分級", "人數", "股數", "占集保庫存數比例%"]:
            raise ValueError("集保欄位格式改變")
        return [x for x in r[1:] if len(x) == 6]
    def api():
        q = requests.get("https://openapi.tdcc.com.tw/v1/opendata/1-5", headers=UA, timeout=120)
        q.raise_for_status()
        g = lambda x, k: next(v for n, v in x.items() if n.strip("\ufeff") == k)
        return [[g(x, k) for k in ("資料日期", "證券代號", "持股分級", "人數", "股數", "占集保庫存數比例%")] for x in q.json()]
    for f in (csv_, api) if len(weeks) < 2 else (csv_,):
        try:
            d, v = tdcc(f())
            weeks[d] = v
        except Exception as e:
            err = f"集保 {type(e).__name__} {str(e)[:60]}"
    return {d: weeks[d] for d in sorted(weeks)[-WEEKS:]}, err


def update(cache, days, fetch=get, hold=holders, wait=2.0):
    """補缺的日子，兩個市場同時抓（不同主機）。最新一天的借券晚上才公布，沒有就下次再補。"""
    days, end = days[-DAYS:], time.time() + BUDGET
    res = {k: {m: {d: v for d, v in ((cache.get(k) or {}).get(m) or {}).items() if d in days} for m in MK} for k in ("sbl", "dt")}
    errs = []

    def one(m):
        fail = {"sbl": 0, "dt": 0}
        for d in reversed(days):
            for k in ("sbl", "dt"):
                if d in res[k][m] or fail[k] >= 4 or time.time() > end:
                    continue
                for i in range(2):
                    try:
                        v = fetch(k, m, d)
                        if v:
                            res[k][m][d] = v
                            fail[k] = 0
                        elif d < days[-4]:
                            res[k][m][d] = {}            # 早就該公布卻沒有資料：那天沒有開盤，記下來不再重抓
                        break
                    except Exception as e:
                        if i:
                            fail[k] += 1
                            errs.append(f"{m} {k} {d[5:]} {type(e).__name__} {str(e)[:50]}")
                        else:
                            time.sleep(wait * 3)
                time.sleep(wait)
    with ThreadPoolExecutor(2) as p:
        list(p.map(one, MK))
    res["td"], err = hold(dict(cache.get("td") or {}))
    return res, ([err] if err else []) + errs[:3]


def detail(hist, market, code):
    """給個股圖表：借券餘額、當沖張數、大戶與小股東每週持股。"""
    g = lambda k: [[d, v[code]] for d, v in sorted(hist[k][market].items()) if code in v]
    return {"sb": g("sbl"), "dt": g("dt"), "td": [[d, *v[code]] for d, v in sorted(hist["td"].items()) if code in v]}


def page(hist, stocks, days, flows, credit, wr):
    """stocks：[(代號, 市場, 平均張數, DataFrame)]，只放最新交易日有資料的股票；days：交易日（舊到新）。
    v 是實際變化量、z 是強度（1＝明顯，正負代表對股價好或壞），都是 股票×期間×10 種。"""
    days = days[-DAYS:]
    days = [d for d in days if d == days[-1] or any(flows[m].get(d) for m in MK)]      # 價格來源偶爾多出沒有開盤的日子，兩個市場都沒有法人資料就拿掉
    td, top = sorted(hist["td"]), lambda t: max((d for d in t if d in days and t[d]), default=None)
    last = {"法人": {m: top(flows[m]) for m in MK}, "信用": {m: top(credit[m]) for m in MK}, "借券": {m: top(hist["sbl"][m]) for m in MK}, "當沖": {m: top(hist["dt"][m]) for m in MK}}
    wn = {}
    if wr and wr.get("code"):
        K = len(wr["days"])
        N = np.frombuffer(base64.b64decode(wr["n"]), "<i4").reshape(-1, K)
        wn = {c: N[i] for i, c in enumerate(wr["code"])}
    n = len(stocks)
    V, Z, PX = np.full((n, 3, 10), np.nan), np.full((n, 3, 10), np.nan), np.full((n, 3), np.nan)
    at = {d: i for i, d in enumerate(days)}

    def two(table, d, g, code):
        """(最新值, g 天前的值)，缺任何一天就回傳 None。"""
        if d is None or at[d] - g < 0:
            return None
        a, b = table.get(d, {}).get(code), table.get(days[at[d] - g], {}).get(code)
        return None if a is None or b is None else (a, b)
    for i, (code, m, lots, df) in enumerate(stocks):
        c, vol = df.c.to_numpy(float), dict(zip(df.index[-DAYS - 5:].strftime("%Y-%m-%d"), df.v.to_numpy(float)[-DAYS - 5:] / 1000))
        if "a" in df:
            c = df["a"].to_numpy(float)
        lots = max(lots, 1)
        for q, g in enumerate(GAPS):
            fl, cr, wk, dy = BIG[g]
            if len(c) > g and c[-1 - g] > 0:
                PX[i, q] = (c[-1] / c[-1 - g] - 1) * 100
            d = last["法人"][m]
            if d and at[d] - g + 1 >= 0 and all(x in flows[m] for x in days[at[d] - g + 1:at[d] + 1]):
                s = np.sum([flows[m][x].get(code, [0] * 6) for x in days[at[d] - g + 1:at[d] + 1]], axis=0) / 1000
                for k in range(3):
                    V[i, q, k] = s[2 * k] - s[2 * k + 1]
                    Z[i, q, k] = V[i, q, k] / (lots * g) / fl
            if len(td) > 1:
                back = [w for w in td if (np.datetime64(td[-1]) - np.datetime64(w)).astype(int) >= (25 if g == 20 else 6)]
                a, b = hist["td"][td[-1]].get(code), hist["td"][back[-1]].get(code) if back else None
                if a and b:
                    for k, s in ((3, 1), (4, -1)):
                        V[i, q, k] = a[k - 3] - b[k - 3]
                        Z[i, q, k] = s * V[i, q, k] / wk
            x = two(credit[m], last["信用"][m], g, code)
            if x:
                for k in (5, 6):
                    V[i, q, k] = x[0][k - 5] - x[1][k - 5]
                    Z[i, q, k] = -V[i, q, k] / (lots * g) / cr
            x = two(hist["sbl"][m], last["借券"][m], g, code)
            if x:
                V[i, q, 7] = x[0] - x[1]
                Z[i, q, 7] = -V[i, q, 7] / (lots * g) / cr
            d = last["當沖"][m]
            if d:
                r = [hist["dt"][m][x].get(code, 0) / vol[x] * 100 if hist["dt"][m].get(x) and vol.get(x) else np.nan for x in days[max(0, at[d] - g - 19):at[d] + 1]]
                if len(r) == g + 20 and np.isfinite(r[-g:]).all() and np.isfinite(r[:-g]).sum() >= 15:
                    V[i, q, 8] = np.mean(r[-g:])
                    Z[i, q, 8] = -(V[i, q, 8] - np.nanmean(r[:-g])) / dy
            a = wn.get(code)
            if a is not None and len(a) > g + 20:
                V[i, q, 9] = a[-g:].sum()
                base = max(50., np.abs(a[-g - 20:-g]).mean()) * g ** .5
                Z[i, q, 9] = V[i, q, 9] / base / 3 if abs(V[i, q, 9]) >= 100 else V[i, q, 9] / 1e4
    sc = np.array([1, 1, 1, 100, 100, 1, 1, 1, 10, 1])                       # 百分比存成整數，網頁再除回來
    pack = lambda a, t, bad: base64.b64encode(np.where(np.isnan(a), bad, a).astype(t).tobytes()).decode()
    dates = {"外資": last["法人"], "融資": last["信用"], "借券賣出": last["借券"], "當沖": last["當沖"]}
    return {"date": days[-1], "gaps": list(GAPS), "kind": [list(k) for k in KIND], "code": [s[0] for s in stocks], "scale": sc.tolist(),
            "v": pack(np.round(V * sc), "<i4", NONE), "z": pack(np.clip(np.round(Z * 20), -127, 127), "i1", -128), "px": pack(np.round(PX * 100), "<i4", NONE),
            "last": {k: {m: v[m] for m in MK} for k, v in dates.items()}, "weeks": td, "wr": wr["date"] if wr and wr.get("date") else None,
            "study": json.loads(STUDY.read_text("utf-8")) if STUDY.exists() else None}


def demo(names, data, days):
    """模擬資料：格式和官方整理後相同。"""
    g = np.random.default_rng(19)
    days = days[-DAYS:]
    res = {"sbl": {m: {d: {} for d in days[:-1]} for m in MK}, "dt": {m: {d: {} for d in days} for m in MK}, "td": {}}
    wk = [d for d in days if np.datetime64(d).astype("datetime64[D]").astype(int) % 7 == 1][-6:]
    for i, (t, (code, _, m)) in enumerate(names.items()):
        v = data[t].v.to_numpy()[-len(days):] / 1000
        sb = np.maximum(0, g.uniform(50, 4000) + np.cumsum(g.normal(0, max(v.mean() * .02, 1), len(days)))).round().astype(int)
        dt = (v * np.clip(g.uniform(.05, .5) + np.cumsum(g.normal(0, .02, len(days))), 0, .9)).round().astype(int)
        for j, d in enumerate(days):
            if j < len(days) - 1 and i % 23:
                res["sbl"][m][d][code] = int(sb[j])
            res["dt"][m][d][code] = int(dt[j])
        b, s = g.uniform(25, 80), g.uniform(5, 15)
        for d in wk:
            b, s = np.clip(b + g.normal(0, .45), 5, 92), np.clip(s + g.normal(0, .2), .5, 40)
            res["td"].setdefault(d, {})[code] = [round(float(b), 2), round(float(s), 2), int(g.integers(2000, 90000))]
    return res
