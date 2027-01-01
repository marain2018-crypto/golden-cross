"""策略八正式程式的真實資料驗證，以及 9 種法人動向的回測。只輸出大盤統計（flow_study.json、taifex_check2.json）。"""
import json, time
import numpy as np, pandas as pd
import flow
def yearly(ds, start, code=None):
    r = []
    for y in range(int(start[:4]), 2027):
        d = flow.fm(ds, f"{y}-01-01", code, f"{y}-12-31")
        if len(d): r.append(d)
        time.sleep(.8)
    return pd.concat(r, ignore_index=True)
out = {}
t0 = time.time(); p = flow.run(); out["正式"] = {"秒": round(time.time() - t0), "日期": p["date"], "分數": p["sc"][-6:], "三項": {k: v[-3:] for k, v in p["co"].items()}, "列": [[x["n"], x["m"], x["last"], x["v"][-6:]] for x in p["rows"]], "夜盤": p["night"], "選擇權": p["opt"] and {k: p["opt"][k] for k in ("m", "x", "F", "d")}, "牆": p["opt"] and [[p["opt"]["k"][int(np.argmax([c if k > p["opt"]["F"] else 0 for k, c in zip(p["opt"]["k"], cc)]))] if cc else None, p["opt"]["k"][int(np.argmax([c if k < p["opt"]["F"] else 0 for k, c in zip(p["opt"]["k"], pp)]))] if pp else None] for cc, pp in zip(p["opt"]["c"], p["opt"]["p"])], "KB": len(json.dumps(p)) // 1024, "選擇權錯": p.get("optErr")}
json.dump(out, open("taifex_check2.json", "w"), ensure_ascii=False, indent=1)
r = flow.raw("2017-01-01", yearly) if False else {}
r["ix"] = yearly("TaiwanStockPrice", "2017-01-01", "TAIEX")
for c in ("TX", "MTX"): r["d" + c] = yearly("TaiwanFuturesDaily", "2017-01-01", c); r["i" + c] = yearly("TaiwanFuturesInstitutionalInvestors", "2018-01-01", c)
r["io"] = yearly("TaiwanOptionInstitutionalInvestors", "2018-01-01", "TXO"); r["cash"] = yearly("TaiwanStockTotalInstitutionalInvestors", "2017-01-01"); r["mg"] = yearly("TaiwanStockTotalMarginPurchaseShortSale", "2017-01-01")
s = flow.series(r); c, sc = flow.score(s); D = pd.to_datetime(s.index); n = len(D)
t = r["dTX"]; t = t[(t.trading_session == "position") & (t.close > 0) & t.contract_date.astype(str).str.fullmatch(r"\d{6}")]
pv = lambda k: t.pivot_table(index="date", columns="contract_date", values=k).reindex(s.index)
pcn, pon, v = pv("close").to_numpy(), pv("open").to_numpy(), pv("volume").fillna(0).to_numpy(); hot = v.argmax(1); cc, oc = np.full(n, np.nan), np.full(n, np.nan)
for i in range(1, n): k = hot[i]; oc[i] = pcn[i, k] / pon[i, k] - 1; cc[i] = pcn[i, k] / pcn[i - 1, k] - 1
cum = np.cumsum(np.log1p(np.nan_to_num(cc)))
def fwd(h): y = np.full(n, np.nan); i = np.arange(n - h); y[i] = np.exp(np.log1p(oc[i + 1]) + cum[i + h] - cum[i + 1]) - 1; return y
def judge(x, h):
    pct = x.astype(float).rolling(250, min_periods=200).rank(pct=True).to_numpy(); y = fwd(h); ok = ~np.isnan(pct) & ~np.isnan(y); hi, lo = ok & (pct >= .8), ok & (pct <= .2); z = np.zeros(n); z[hi] = (y[hi] - y[hi].mean()) / hi.sum(); z[lo] -= (y[lo] - y[lo].mean()) / lo.sum(); q = z[ok]
    se = np.sqrt(max((q * q).sum() + 2 * sum((1 - k / (h + 1)) * (q[k:] * q[:-k]).sum() for k in range(1, h + 1)), 1e-18)); mid = np.flatnonzero(ok)[ok.sum() // 2]; e = np.arange(n) < mid; f = lambda m: round(float((y[hi & m].mean() - y[lo & m].mean()) * 100), 2)
    return {"hi": round(float(y[hi].mean() * 100), 2), "lo": round(float(y[lo].mean() * 100), 2), "avg": round(float(y[ok].mean() * 100), 2), "t": round(float((y[hi].mean() - y[lo].mean()) / se), 2), "h1": f(e), "h2": f(~e), "n": int(ok.sum())}
out["回測"] = {k: {f"變化{g}天_看{h}天": judge(s[k].diff(g), h) for g in (1, 5, 20) for h in (5, 10, 20)} | {"位置_看10天": judge(s[k], 10)} for k in [x[0] for x in flow.ROWS] + ["rr"]}
ok = sc.dropna(); out["分數"] = {"首日": ok.index[0], "末五": [round(float(x), 1) for x in ok[-5:]], "看10天": judge(sc, 10)}
k, L = None, []
for x in sc: k = 1 if x >= 60 else 0 if x <= 35 else k; L.append(k)
st = s.index.get_loc(ok.index[0]); val, w, R, B = 1., 0., [], []; pos = [1 if a is None else a for a in L]; val0 = 1.
for i in range(st + 1, n):
    w1 = pos[i - 1]; g = (1 + cc[i]) / (1 + oc[i]) - 1; val *= (1 + w * g) * (1 + w1 * oc[i]) * (1 - abs(w1 - w) * .0003); val0 *= 1 + cc[i]; w = w1; R.append(val); B.append(val0)
R, B = np.array(R), np.array(B); dd = lambda a: round(float((1 - a / np.maximum.accumulate(a)).max() * 100), 1); out["燈號重算"] = {"總報酬": round((R[-1] - 1) * 100, 1), "最大跌幅": dd(R), "一直抱": round((B[-1] - 1) * 100, 1), "一直抱跌幅": dd(B)}
json.dump(out, open("taifex_check2.json", "w"), ensure_ascii=False, indent=1); print("完成")
