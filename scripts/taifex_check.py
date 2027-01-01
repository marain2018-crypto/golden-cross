"""期交所資料初步測試：哪些來源抓得到、哪些訊號對大盤有預測力。只輸出統計。"""
import io, json, re, time
import numpy as np, pandas as pd, requests
out, UA = {"來源": {}}, {"User-Agent": "Mozilla/5.0"}
def fm(ds, code, a, b):
    for k in range(3):
        try:
            q = requests.get("https://api.finmindtrade.com/api/v4/data", params=dict(dataset=ds, data_id=code, start_date=a, end_date=b), timeout=90); q.raise_for_status(); return pd.DataFrame(q.json()["data"])
        except Exception as e: err = e; time.sleep(8 * (k + 1))
    raise err
def years(ds, code, y0, y1=2026):
    r = []
    for y in range(y0, y1 + 1):
        try: d = fm(ds, code, f"{y}-01-01", f"{y}-12-31")
        except Exception as e: out["來源"][f"{ds} {code} {y}"] = repr(e)[:90]; continue
        if len(d): r.append(d)
        time.sleep(1)
    d = pd.concat(r, ignore_index=True) if r else pd.DataFrame(); out["來源"][f"{ds} {code}"] = [len(d), str(d.date.min()) if len(d) else None, list(d.columns)]
    return d
END = time.time() + 14 * 60; miss = 0
def tx(path, data):
    global miss
    if time.time() > END or miss >= 4: raise TimeoutError("略過")
    try:
        t0 = time.time(); q = requests.post("https://www.taifex.com.tw/cht/3/" + path, data=data, headers={**UA, "Referer": "https://www.taifex.com.tw/cht/3/" + path}, timeout=25); q.raise_for_status(); t = q.content.decode("cp950", "replace")
        out["來源"].setdefault("期交所回應", [path, q.status_code, round(time.time() - t0, 1), q.headers.get("content-type"), t[:120]]); miss = 0; time.sleep(1.2); return t
    except Exception: miss += 1; raise
idx = years("TaiwanStockPrice", "TAIEX", 2017); idx.index = pd.to_datetime(idx.date); I = idx[["open", "close"]].astype(float); I = I[~I.index.duplicated()]
D = I.index; S = {}
# 1 期貨日資料：未平倉、價差、夜盤
f = {}
for c in ("TX", "MTX", "TMF"):
    d = years("TaiwanFuturesDaily", c, 2017 if c != "TMF" else 2024)
    if not len(d): continue
    d["d"] = pd.to_datetime(d.date); d = d[d.contract_date.astype(str).str.fullmatch(r"\d{6}")]
    f[c] = d
oi = {c: f[c][f[c].trading_session == "position"].groupby("d").open_interest.sum().reindex(D) for c in f}
t = f["TX"]; day = t[(t.trading_session == "position") & (t.volume > 0)].sort_values(["d", "volume"]).groupby("d").last(); ngt = t[(t.trading_session == "after_market") & (t.volume > 0)].sort_values(["d", "volume"]).groupby("d").last()
S["期現貨價差（正價差大）"] = (day.close.reindex(D) / I.close - 1)
# 2 三大法人期貨
def inst(c, y0):
    d = years("TaiwanFuturesInstitutionalInvestors", c, y0); d["d"] = pd.to_datetime(d.date); who = d.institutional_investors; d["n"] = d.long_open_interest_balance_volume - d.short_open_interest_balance_volume
    return {w: d[who == w].groupby("d").n.sum().reindex(D) for w in who.unique()}
F = {c: inst(c, 2018 if c != "TMF" else 2024) for c in ("TX", "MTX", "TMF")}; w = next(k for k in F["TX"] if "外" in k); dl = next(k for k in F["TX"] if "自營" in k)
big = F["TX"][w] + F["MTX"][w].fillna(0) / 4
S["外資台指期淨多單高"] = big; S["外資台指期5天加碼多"] = big.diff(5); S["自營台指期淨多單高"] = F["TX"][dl]
S["小台散戶偏多"] = -sum(F["MTX"].values()) / oi["MTX"]
if "TMF" in oi: S["微台散戶偏多"] = -sum(F["TMF"].values()) / oi["TMF"]
# 3 三大法人選擇權
d = years("TaiwanOptionInstitutionalInvestors", "TXO", 2018)
if len(d):
    d["d"] = pd.to_datetime(d.date); d["n"] = d.long_open_interest_balance_amount - d.short_open_interest_balance_amount; out["買賣權標示"] = [sorted(map(str, d.call_put.unique())), sorted(d.institutional_investors.unique())]
    cp = d.call_put.astype(str); C = cp.str.contains("買") | cp.str.lower().str.contains("call")
    for nm, k in (("外資", w), ("自營", dl)):
        x = d.institutional_investors == k; a = d[x & C].groupby("d").n.sum().reindex(D) - d[x & ~C].groupby("d").n.sum().reindex(D); S[f"{nm}選擇權偏多"] = a; S[f"{nm}選擇權5天轉多"] = a.diff(5)
for nm in ("OpenInterestOfLargeTradersFutures", "PutCallRatio", "DailyMarketReportFut", "MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate"):
    try: t0 = time.time(); q = requests.get("https://openapi.taifex.com.tw/v1/" + nm, headers=UA, timeout=25); j = q.json(); out["來源"]["開放資料 " + nm] = [q.status_code, len(j), list(j[0])[:12], round(time.time() - t0, 1)]
    except Exception as e: out["來源"]["開放資料 " + nm] = repr(e)[:120]
# 4 期交所網站：賣買權比、大額交易人
r = []
for m in pd.period_range("2018-01", "2026-12", freq="M")[::-1]:
    try:
        x = tx("pcRatioDown", {"queryStartDate": m.start_time.strftime("%Y/%m/%d"), "queryEndDate": m.end_time.strftime("%Y/%m/%d")}); L = [l.split(",") for l in x.splitlines() if re.match(r"\d{4}/", l)]; r += [(l[0], float(l[6])) for l in L if len(l) > 6]
    except Exception as e: out["來源"]["賣買權比 " + str(m)] = repr(e)[:80]
if r: p = pd.Series(dict(r)); p.index = pd.to_datetime(p.index); S["賣買權未平倉比高"] = p.reindex(D); out["來源"]["賣買權比"] = [len(p), str(p.index.min().date())]
B = []
for m in pd.period_range("2018-01", "2026-12", freq="M")[::-1]:
    try:
        x = tx("largeTraderFutDown", {"queryStartDate": m.start_time.strftime("%Y/%m/%d"), "queryEndDate": m.end_time.strftime("%Y/%m/%d")}); L = [l.strip().rstrip(",").split(",") for l in x.splitlines()]
        if "大額欄位" not in out: out["大額欄位"] = L[0][:12]; out["大額開頭"] = [x[:60] for x in x.splitlines()[:3]]
        B += [[*map(str.strip, l[:10])] for l in L[1:] if len(l) >= 10 and re.match(r"\d{4}/", l[0])]
    except Exception as e: out["來源"]["大額 " + str(m)] = repr(e)[:80]
if B:
    b = pd.DataFrame(B, columns=["d", "c", "n", "m", "t", "b5", "s5", "b10", "s10", "oi"]); b["d"] = pd.to_datetime(b.d); num = lambda s: pd.to_numeric(s.str.replace(",", ""), errors="coerce")
    for k in ("b5", "s5", "b10", "s10", "oi"): b[k] = num(b[k])
    out["來源"]["大額交易人"] = [len(b), str(b.d.min().date()), str(b.d.max().date()), int(b.c.nunique())]; last = b[b.d == b.d.max()]; out["大額最新一天"] = {"契約數": int(last.c.nunique()), "例": last.n.drop_duplicates().tolist()[:6], "月份別": sorted(last.m.unique())[:6], "類別": sorted(last.t.unique())}
    a = b[(b.c == "TX") & (b.m.str.strip().isin(["999999", "所有契約", "999999 "]))]
    for ty, nm in (("0", "前十大交易人台指期偏多"), ("1", "前十大特定法人台指期偏多")):
        z = a[a.t == ty].drop_duplicates("d").set_index("d"); S[nm] = ((z.b10 - z.s10) / z.oi).reindex(D)
# 評估：收盤後看到，隔天開盤進場；門檻用過去 250 天的百分位，不偷看未來
O, C = I.open.to_numpy(), I.close.to_numpy(); n = len(D); H = (1, 5, 10, 20)
fw = {h: np.r_[C[h:] / O[1:n - h + 1] - 1, np.full(h, np.nan)] for h in H}
def nw(x, L):
    x = x - x.mean(); g = (x * x).sum() + 2 * sum((1 - k / (L + 1)) * (x[k:] * x[:-k]).sum() for k in range(1, L + 1)); return np.sqrt(max(g, 1e-18)) / len(x)
def judge(s):
    s = s.astype(float); pct = s.rolling(250, min_periods=200).rank(pct=True).to_numpy(); ok = ~np.isnan(pct); res = {"可用天數": int(ok.sum())}
    if ok.sum() < 200: return res
    mid = np.flatnonzero(ok)[ok.sum() // 2]
    for h in H:
        y = fw[h]; v = ok & ~np.isnan(y); hi, lo = v & (pct >= .8), v & (pct <= .2); m = y[v].mean(); z = np.zeros(n); z[hi] = (y[hi] - y[hi].mean()) / hi.sum(); z[lo] -= (y[lo] - y[lo].mean()) / lo.sum(); q = z[v]; L = h; se = np.sqrt(max((q * q).sum() + 2 * sum((1 - k / (L + 1)) * (q[k:] * q[:-k]).sum() for k in range(1, L + 1)), 1e-18)); df = y[hi].mean() - y[lo].mean(); e = np.arange(n) < mid
        hv = lambda c: round(float((y[hi & c].mean() - y[lo & c].mean()) * 100), 2) if (hi & c).sum() > 10 and (lo & c).sum() > 10 else None
        res[f"{h}天"] = {"高": round(y[hi].mean() * 100, 2), "低": round(y[lo].mean() * 100, 2), "平常": round(m * 100, 2), "差": round(df * 100, 2), "t": round(float(df / se), 2), "前半差": hv(e), "後半差": hv(~e)}
    return res
out["訊號"] = {k: judge(v) for k, v in S.items()}
# 夜盤：清晨 5 點收盤時已知，看當天開盤跳空與開盤後
g = pd.DataFrame({"n": ngt.close.reindex(D), "p": day.close.reindex(D).shift(1), "o": I.open, "c": I.close}); g["r"] = g.n / g.p - 1; g["gap"] = g.o / g.c.shift(1) - 1; g["aft"] = g.c / g.o - 1; g = g.dropna(); u = lambda q: {"天": len(q), "開盤跳空": round(q.gap.mean() * 100, 2), "開盤後到收盤": round(q.aft.mean() * 100, 2), "開盤後上漲機率": round((q.aft > 0).mean() * 100, 1)}
out["夜盤"] = {"相關_夜盤與開盤": round(float(g.r.corr(g.gap)), 3), "相關_夜盤與開盤後": round(float(g.r.corr(g.aft)), 3), "方向猜對開盤": round(float((np.sign(g.r) == np.sign(g.gap)).mean() * 100), 1), **{k: u(g[c]) for k, c in (("夜盤漲1%以上", g.r >= .01), ("夜盤小漲", (g.r > 0) & (g.r < .01)), ("夜盤小跌", (g.r <= 0) & (g.r > -.01)), ("夜盤跌1%以上", g.r <= -.01))}}
# 結算日（每月第三個週三）前後、星期
third = pd.Series([d.weekday() == 2 and 15 <= d.day <= 21 for d in D], D); ret = I.close.pct_change(); k = np.flatnonzero(third.to_numpy()); out["結算"] = {t: [round(float(np.nanmean(ret.to_numpy()[[i + j for i in k if 0 <= i + j < n]])) * 100, 3), round(float(np.mean(ret.to_numpy()[[i + j for i in k if 0 < i + j < n]] > 0)) * 100, 1)] for t, j in (("結算前2天", -2), ("結算前1天", -1), ("結算當天", 0), ("結算後1天", 1), ("結算後2天", 2))}; out["結算"]["平常"] = [round(float(ret.mean()) * 100, 3), round(float((ret > 0).mean()) * 100, 1)]
json.dump(out, open("taifex_check.json", "w"), ensure_ascii=False, indent=1, default=str); print("ok")
