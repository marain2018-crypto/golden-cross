"""股票期貨資金流回測：未平倉突然大增、期貨溢價，之後股票有沒有比較好。只輸出統計（sf_bt.json）。"""
import gzip, json, re, sys, time, warnings
from collections import Counter
from pathlib import Path
import numpy as np, pandas as pd, requests
import chip, surge, update, warrant_bt as wb
warnings.filterwarnings("ignore")
API = "https://api.finmindtrade.com/api/v4/data"; H = Path("sf"); H.mkdir(exist_ok=True); out = {"來源": {}}
def fm(**k):
    for i in range(4):
        q = requests.get(API, params=k, timeout=120)
        if q.status_code == 402: time.sleep(600); continue          # 免費額度用完就等下一小時
        if q.ok: return pd.DataFrame(q.json()["data"])
        time.sleep(15 * (i + 1))
    raise RuntimeError(f"HTTP {q.status_code}")
names = update.stock_list(); norm = lambda s: re.sub(r"(-KY|-DR|-創|[*\s])", "", s); by = {norm(v[1]): v[0] for v in names.values()}
info = fm(dataset="TaiwanFutOptDailyInfo"); info = info[info.type.astype(str).str.contains("utures")]; M = {}
for c, n in zip(info.code.astype(str), info.name.astype(str)):
    m = re.fullmatch(r"(.+?)期貨", n.strip())
    if re.fullmatch(r"[A-Z][A-Z0-9]F", c) and m and not m[1].startswith("小型") and norm(m[1]) in by: M.setdefault(by[norm(m[1])], []).append(c)
out["來源"]["對到股票的期貨"] = len(M); out["來源"]["名稱例"] = info.name.head(12).tolist(); print(out, flush=True)
t0, bad, errs = time.time(), 0, Counter()
for s, cs in M.items():
    p = H / f"{s}.json.gz"
    if p.exists(): continue
    if time.time() - t0 > 95 * 60 or bad > 40: break
    try:
        for c in sorted(cs, key=lambda c: (c[-2].isdigit(), c)):
            d = fm(dataset="TaiwanFuturesDaily", data_id=c, start_date="2022-01-01", end_date="2026-12-31")
            if len(d): break
            time.sleep(12.3)
        if not len(d): p.write_bytes(gzip.compress(b"[]")); errs["沒有資料"] += 1; continue
        d = d[(d.trading_session == "position") & d.contract_date.astype(str).str.fullmatch(r"\d{6}")]
        g = d.sort_values(["date", "contract_date"]); near = g[g.close > 0].groupby("date").first(); r = pd.DataFrame({"oi": g.groupby("date").open_interest.sum(), "vol": g.groupby("date").volume.sum(), "near": near.close, "ct": near.contract_date})
        p.write_bytes(gzip.compress(json.dumps([[i, int(a), int(b), None if pd.isna(x) else float(x), str(k)] for i, a, b, x, k in r.reset_index().itertuples(index=False)]).encode()))
    except Exception as e: bad += 1; errs[repr(e)[:70]] += 1; print(s, repr(e)[:100], flush=True)
    time.sleep(12.3)
F = {p.name[:4]: json.loads(gzip.decompress(p.read_bytes())) for p in H.glob("*.json.gz")}; F = {k: v for k, v in F.items() if v}; out["來源"]["抓到"] = len(F); out["來源"]["錯誤"] = dict(errs.most_common(6))
data = update.download([t for t in names if names[t][0] in F or hash(t) % 1 == 0]); day = Counter(x.index[-1] for x in data.values()).most_common(1)[0][0]; prof, idx, sig = chip.profile({}, names), chip.indexes(day), {}
for t, x in data.items():
    x = x[x.index <= day]; data[t] = x = x[(x.c > 0) & (x.h > 0) & (x.l > 0)].dropna()
    if len(x) >= 30: sig[t] = surge.compute(x)["d"].to_numpy()
P = chip.Panel(names, data, idx, prof, day, sig, years=5.0, windows=(60,)); at = {d: i for i, d in enumerate(P.ds)}; T, n = P.T, P.n
OI, V, NR = (np.full((T, n), np.nan) for _ in range(3))
for j, c in enumerate(P.code):
    for d, a, b, x, k in F.get(c, []):
        if d in at: i = at[d]; OI[i, j], V[i, j], NR[i, j] = a, b, x if x else np.nan
have = ~np.isnan(OI); ok = have.sum(1) > 30; C = np.where(P.C > 0, P.C, np.nan)
elig = have & P.traded & (P.amt20 >= .5) & (pd.DataFrame(OI).rolling(20).mean().to_numpy() >= 200)
J = wb.Judge(P, elig, ok & (np.arange(T) > 30)); out["範圍"] = {"可用天數": J.days, "從": P.ds[np.flatnonzero(J.ok)[0]], "到": P.ds[np.flatnonzero(J.ok)[-1]], "每天可比股票": round(float(J.elig[J.ok].sum(1).mean()), 1)}
lag = lambda x, k: np.r_[np.full((k, n), np.nan), x[:-k]]; d1, d5 = OI - lag(OI, 1), OI / lag(OI, 5) - 1; base = pd.DataFrame(np.abs(d1)).rolling(20).mean().shift(1).to_numpy(); z = d1 / np.maximum(base, 20); r1, r5 = P.A / lag(P.A, 1) - 1, P.A / lag(P.A, 5) - 1
vx = V / np.maximum(pd.DataFrame(V).rolling(20).mean().shift(1).to_numpy(), 20); share = OI * 2000 * C / 1e8 / np.maximum(P.amt20, .1); bs = NR / C - 1; bz = bs - pd.DataFrame(bs).rolling(20).mean().shift(1).to_numpy()
sel = {"未平倉單日暴增3倍": z >= 3, "暴增3倍且股價漲": (z >= 3) & (r1 > 0), "暴增3倍且股價跌": (z >= 3) & (r1 < 0), "未平倉5天增30%": d5 >= .3, "5天增30%且股價漲": (d5 >= .3) & (r5 > 0), "5天增30%且股價跌": (d5 >= .3) & (r5 < 0), "5天增30%但股價漲不到3%": (d5 >= .3) & (np.abs(r5) < .03), "5天減20%且股價漲": (d5 <= -.2) & (r5 > 0), "5天減20%且股價跌": (d5 <= -.2) & (r5 < 0), "期貨量暴增3倍": vx >= 3, "期貨量暴增3倍且股價漲": (vx >= 3) & (r1 > 0), "期貨突然溢價1%": bz >= .01, "期貨突然折價1%": bz <= -.01, "增30%＋60MA在上": (d5 >= .3) & (r5 > 0) & P.up, "增30%＋站上大量區": (d5 >= .3) & (r5 > 0) & (P.pos[60] == 1), "只看股價5天漲": r5 > .05, "只看股價5天跌": r5 < -.05}
with np.errstate(all="ignore"): out["分組"] = {k: J.all(np.nan_to_num(v, nan=0).astype(bool), (1, 5, 10, 20)) for k, v in sel.items()}
out["分十組"] = {}
for nm, v in (("未平倉5天變化", d5), ("單日倍數", z), ("期貨溢價變化", bz), ("未平倉占股票成交", share)):
    u = np.where(J.elig, v, np.nan); rk = np.argsort(np.argsort(np.where(np.isnan(u), np.inf, u), 1), 1); cnt = (~np.isnan(u)).sum(1, keepdims=True); g = np.where(np.isnan(u), -1, np.minimum(9, rk * 10 // np.maximum(cnt, 1))); out["分十組"][nm] = [[J.one(g == k, h).get("贏同類") for h in (1, 5, 10, 20)] for k in range(10)]
json.dump(out, open("sf_bt.json", "w"), ensure_ascii=False, indent=1, default=float); print("完成", out["範圍"])
