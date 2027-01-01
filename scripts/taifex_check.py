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
out["來源"]["期交所網站"] = "擋住 GitHub 的電腦（403），不使用"
try:
    info = fm("TaiwanFutOptDailyInfo", "", "2026-01-01", "2026-12-31"); out["來源"]["商品清單"] = [len(info), list(info.columns), info[info.type.astype(str).str.contains("utures")].code.nunique() if "type" in info else None]
except Exception as e: out["來源"]["商品清單"] = repr(e)[:100]
for c in ("CDF", "DHF", "CCF"):
    for ds in ("TaiwanFuturesDaily", "TaiwanFuturesInstitutionalInvestors"):
        try: q = fm(ds, c, "2026-12-01", "2026-12-31"); out["來源"][f"股票期貨 {c} {ds}"] = [len(q), q[q.trading_session == "position"].groupby("date").open_interest.sum().tail(3).tolist() if "trading_session" in q and len(q) else None]
        except Exception as e: out["來源"][f"股票期貨 {c} {ds}"] = repr(e)[:80]
# 評估：收盤後看到，隔天開盤進場；門檻用過去 250 天的百分位，不偷看未來
n = len(D); H = (1, 5, 10, 20)
P = t[t.trading_session == "position"].copy(); P = P[P.close > 0]; pc = P.pivot_table(index="d", columns="contract_date", values="close").reindex(D); po = P.pivot_table(index="d", columns="contract_date", values="open").reindex(D); pv = P.pivot_table(index="d", columns="contract_date", values="volume").reindex(D).fillna(0)
hot = pv.to_numpy().argmax(1); pcn, pon = pc.to_numpy(), po.to_numpy(); cc, oc = np.full(n, np.nan), np.full(n, np.nan)
for i in range(1, n):
    k = hot[i]; oc[i] = pcn[i, k] / pon[i, k] - 1; cc[i] = pcn[i, k] / pcn[i - 1, k] - 1      # 換月日用新契約，新契約前一天也有價格
lg = np.log1p(np.nan_to_num(cc)); cum = np.cumsum(lg); fw = {}
for h in H:
    y = np.full(n, np.nan); i = np.arange(n - h); y[i] = np.exp(np.log1p(oc[i + 1]) + cum[i + h] - cum[i + 1]) - 1; fw[h] = y
out["台指期檢查"] = {"缺": int(np.isnan(cc[1:]).sum()), "和加權日報酬相關": round(float(np.corrcoef(np.nan_to_num(cc[1:]), I.close.pct_change().to_numpy()[1:])[0, 1]), 3), "期間總報酬%": round(float(np.exp(cum[-1]) - 1) * 100), "加權%": round(float(I.close.iloc[-1] / I.close.iloc[0] - 1) * 100)}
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
# 組合分數：三個方向合理的訊號，百分位平均；只用過去 250 天排名
pr = lambda x: x.astype(float).rolling(250, min_periods=200).rank(pct=True)
score = pd.concat([pr(S["外資選擇權偏多"]), pr(S["外資台指期5天加碼多"]), 1 - pr(S["小台散戶偏多"])], axis=1).mean(axis=1, skipna=False); out["訊號"]["三合一分數"] = judge(score)
def sw(pos, cost=.0003):
    """pos[t]：t 日收盤決定、t+1 開盤生效的部位（0~1）。"""
    v, k, r = 1., 0., []; st = np.flatnonzero(~np.isnan(score.to_numpy()))[0]
    for i in range(st + 1, n):
        w0, w1 = k, pos[i - 1]; gap = (1 + cc[i]) / (1 + oc[i]) - 1; v *= (1 + w0 * gap) * (1 + w1 * oc[i]) * (1 - abs(w1 - w0) * cost); k = w1; r.append(v)
    r = np.array(r); d = D[st + 1:]; yr = {int(y): round(float(r[d.year == y][-1] / (r[d.year < y][-1] if (d.year < y).any() else 1) - 1) * 100, 1) for y in sorted(set(d.year))}
    return {"總報酬%": round((r[-1] - 1) * 100, 1), "最大跌幅%": round(float((1 - r / np.maximum.accumulate(r)).max()) * 100, 1), "在場%": round(float(np.mean(pos[st:])) * 100), "換手次數": int((np.abs(np.diff(pos[st:])) > .01).sum()), "逐年": yr}
q = score.to_numpy(); ma = (I.close > I.close.rolling(60).mean()).to_numpy(); q0 = np.nan_to_num(q, nan=.5)
def hys(up, dn):
    k, r = 1., []
    for x in q0: k = 1. if x >= up else 0. if x <= dn else k; r.append(k)
    return np.array(r)
out["紅綠燈"] = {"一直抱台指期": sw(np.ones(n)), "分數0.4以上才抱": sw((q0 >= .4).astype(float)), "分數0.5以上才抱": sw((q0 >= .5).astype(float)), "0.6進0.35出": sw(hys(.6, .35)), "0.55進0.4出": sw(hys(.55, .4)), "分數當比例": sw(np.clip(q0 * 2 - .3, 0, 1)), "只看60日線": sw(ma.astype(float)), "60日線或分數高": sw((ma | (q0 >= .6)).astype(float)), "60日線且分數不低": sw((ma & (q0 >= .35)).astype(float))}
g = pd.DataFrame({"n": ngt.close.reindex(D), "k": ngt.contract_date.reindex(D)}); pk = np.array([pcn[i - 1, list(pc.columns).index(k)] if i and isinstance(k, str) and k in pc.columns else np.nan for i, k in enumerate(g.k)]); g["r"] = g.n / pk - 1; g["gap"] = (1 + cc) / (1 + oc) - 1; g["aft"] = oc; g["nx"] = fw[5]; g["io"] = I.open / I.close.shift(1) - 1; g["ia"] = I.close / I.open - 1; g = g.dropna()
u = lambda q: {"天": len(q), "期貨開盤跳空": round(q.gap.mean() * 100, 2), "期貨開盤後": round(q.aft.mean() * 100, 2), "期貨開盤後上漲%": round((q.aft > 0).mean() * 100, 1), "加權開盤跳空": round(q.io.mean() * 100, 2), "加權開盤後": round(q.ia.mean() * 100, 2)}
out["夜盤"] = {"夜盤vs期貨開盤": round(float(g.r.corr(g.gap)), 3), "夜盤vs期貨開盤後": round(float(g.r.corr(g.aft)), 3), "夜盤vs加權全天": round(float(g.r.corr((1 + g.io) * (1 + g.ia) - 1)), 3), "加權開盤方向猜對%": round(float((np.sign(g.r) == np.sign(g.io)).mean() * 100), 1), **{k: u(g[c]) for k, c in (("漲1%以上", g.r >= .01), ("小漲", (g.r > 0) & (g.r < .01)), ("小跌", (g.r <= 0) & (g.r > -.01)), ("跌1%以上", g.r <= -.01))}}
# 結算日（每月第三個週三）前後、星期
third = pd.Series([d.weekday() == 2 and 15 <= d.day <= 21 for d in D], D); ret = I.close.pct_change(); k = np.flatnonzero(third.to_numpy()); out["結算"] = {t: [round(float(np.nanmean(ret.to_numpy()[[i + j for i in k if 0 <= i + j < n]])) * 100, 3), round(float(np.mean(ret.to_numpy()[[i + j for i in k if 0 < i + j < n]] > 0)) * 100, 1)] for t, j in (("結算前2天", -2), ("結算前1天", -1), ("結算當天", 0), ("結算後1天", 1), ("結算後2天", 2))}; out["結算"]["平常"] = [round(float(ret.mean()) * 100, 3), round(float((ret > 0).mean()) * 100, 1)]
json.dump(out, open("taifex_check.json", "w"), ensure_ascii=False, indent=1, default=str); print("ok")
