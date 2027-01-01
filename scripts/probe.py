"""只測試權證資料來源抓不抓得到：輸出筆數與欄位，不含任何股票代號。"""
import json, re, time, requests
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
out = {}
n = lambda s: float(re.sub(r"[,\s]", "", str(s)) or 0) if re.fullmatch(r"[-\d.,\s]*", str(s)) else 0.0
def go(key, url, fn):
    t = time.time()
    for k in range(3):
        try:
            q = requests.get(url, headers=UA, timeout=90)
            r = {"http": q.status_code, "kb": len(q.content) // 1024, "sec": round(time.time() - t, 1)}
            try:
                r.update(fn(q.json()))
            except Exception as e:
                r["err"] = repr(e)[:160]; r["head"] = q.text[:80]
            out[key] = r
            if "err" not in r: break
        except Exception as e:
            out[key] = {"err": repr(e)[:160]}
        time.sleep(6)
    print(key, json.dumps(out[key], ensure_ascii=False)); time.sleep(5)
W = {}
def t86(tag):
    def f(j):
        d = j.get("data") or []
        net = [n(r[17]) for r in d]
        oth = sum(1 for r in d if n(r[18]) != n(r[17]))
        if tag: W[tag] = {r[0].strip(): (r[1].strip(), n(r[17])) for r in d}
        return {"stat": j.get("stat"), "rows": len(d), "投資人淨買": sum(x < 0 for x in net), "投資人淨賣": sum(x > 0 for x in net), "非避險列": oth, "fields": len(j.get("fields") or [])}
    return f
T = "https://www.twse.com.tw/rwd/zh/"
go("T86 認購 20261231", T + "fund/T86?date=20261231&selectType=0999&response=json", t86("c"))
go("T86 認售 20261231", T + "fund/T86?date=20261231&selectType=0999P&response=json", t86("p"))
for d in ("20210104", "20190103", "20150105"):
    go("T86 認購 " + d, T + f"fund/T86?date={d}&selectType=0999&response=json", t86(None))
Q = {}
def mi(tag):
    def f(j):
        ts = [t for t in (j.get("tables") or []) if t.get("data")]
        t = max(ts, key=lambda t: len(t["data"])) if ts else {}
        F = t.get("fields") or []
        if tag and F:
            Q[tag] = {r[0].strip(): r for r in t["data"]}; Q[tag + "F"] = F
        return {"stat": j.get("stat"), "title": t.get("title"), "rows": len(t.get("data") or []), "fields": F}
    return f
go("MI_INDEX 認購 20261231", T + "afterTrading/MI_INDEX?date=20261231&type=0999&response=json", mi("c"))
go("MI_INDEX 認售 20261231", T + "afterTrading/MI_INDEX?date=20261231&type=0999P&response=json", mi("p"))
go("MI_INDEX 認購 20210104", T + "afterTrading/MI_INDEX?date=20210104&type=0999&response=json", mi(None))
def tp(j):
    t = (j.get("tables") or [{}])[0]; d = t.get("data") or []
    w = [r for r in d if re.fullmatch(r"7\d{4}[\dA-Z]", str(r[0]).strip())]
    return {"date": t.get("date"), "rows": len(d), "權證列": len(w), "購": sum("購" in r[1] for r in w), "售": sum("售" in r[1] for r in w), "fields": t.get("fields")}
P = "https://www.tpex.org.tw/www/zh-tw/"
for s in ("AL", "WW"):
    go("櫃買法人 " + s, P + f"insti/dailyTrade?type=Daily&sect={s}&date=2026%2F12%2F31&response=json", tp)
go("櫃買法人 AL 2021", P + "insti/dailyTrade?type=Daily&sect=AL&date=2021%2F01%2F04&response=json", tp)
go("櫃買行情 20261231", P + "afterTrading/dailyQuotes?date=2026%2F12%2F31&id=&response=json", tp)
go("櫃買行情 2021", P + "afterTrading/dailyQuotes?date=2021%2F01%2F04&id=&response=json", tp)
B = {}
def oa(tag):
    def f(j):
        if tag: B[tag] = j
        return {"rows": len(j), "keys": list(j[0])[:30]}
    return f
O, X = "https://openapi.twse.com.tw/v1/opendata/", "https://www.tpex.org.tw/openapi/v1/mopsfin_"
go("權證基本資料 上市", O + "t187ap37_L", oa("L")); go("權證基本資料 上櫃", X + "t187ap37_O", oa("O"))
go("權證每日成交 上市", O + "t187ap42_L", oa("dL")); go("權證每日成交 上櫃", X + "t187ap42_O", oa("dO"))
try:
    k = [x for x in B["L"][0] if "代號" in x][0]; u = [x for x in B["L"][0] if "標的證券" in x][0]
    m = {r[k].strip(): r[u].strip() for r in B["L"]}
    w = W["c"]; hit = [c for c in w if m.get(c)]
    out["對到標的"] = {"認購": len(w), "有標的": len(hit), "標的數": len({m[c] for c in hit})}
    F = Q["cF"]; ci = [i for i, f in enumerate(F) if f.startswith("收盤")][0]; vi = [i for i, f in enumerate(F) if "成交金額" in f][0]
    amt = {}
    for c in hit:
        r = Q["c"].get(c)
        if r: amt[m[c]] = amt.get(m[c], 0) - w[c][1] * n(r[ci])
    a = sorted(amt.values())
    out["估算"] = {"有價格": sum(c in Q["c"] for c in hit), "全部認購成交額億": round(sum(n(r[vi]) for r in Q["c"].values()) / 1e8, 2),
                 "淨買超過500萬的標的": sum(x > 5e6 for x in a), "超過1000萬": sum(x > 1e7 for x in a), "淨賣超過500萬": sum(x < -5e6 for x in a), "最大淨買萬": round(a[-1] / 1e4)}
except Exception as e:
    out["估算"] = repr(e)[:200]
json.dump(out, open("probe.json", "w"), ensure_ascii=False, indent=1)
