"""新策略候選測試：月營收（公開資訊觀測站）、創一年新高、動能、低波動，以及和月周KD 搭配。只輸出統計（rev_bt.json）。"""
import gzip, inspect, json, re, sys, time, warnings
from collections import Counter
from pathlib import Path
import numpy as np, pandas as pd, requests
import chip, update, warrant_bt as wb, kd_bt as kb
from kd_bt import keep, trades, YEARS
warnings.filterwarnings("ignore"); wb.HS = HS = (20, 60); MINI = "mini" in sys.argv
H = Path("rev"); H.mkdir(exist_ok=True); S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"


def parse(t):
    """一個月的彙總表：代號 → [當月營收, 去年當月營收]（千元）。"""
    o = {}
    for r in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        c = [re.sub(r"<[^>]+>|&nbsp;|\s", "", x) for x in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S | re.I)]
        if len(c) >= 10 and re.fullmatch(r"\d{4}", c[0]):
            try: o[c[0]] = [float(c[2].replace(",", "") or 0), float(c[4].replace(",", "") or 0)]
            except ValueError: pass
    return o


def fetch():
    bad = []
    for y in range(2015, 2027):
        for m in range(1, 13):
            p = H / f"{y}-{m:02d}.json.gz"
            if p.exists() or (y, m) > (2026, 11): continue
            o = {}
            for mk in ("sii", "otc"):
                for k in (0, 1):
                    for a in range(4):
                        try:
                            q = S.get(f"https://mopsov.twse.com.tw/nas/t21/{mk}/t21sc03_{y - 1911}_{m}_{k}.html", timeout=40)
                            if q.status_code == 404: break
                            q.raise_for_status(); t = q.content.decode("cp950", "ignore"); z = parse(t)
                            if not z and k == 0: raise ValueError("沒有資料 " + re.sub(r"<[^>]+>|\s+", " ", t)[:80])
                            o.update(z); break
                        except Exception as e:
                            if a == 3: bad.append(f"{y}-{m} {mk}{k} {type(e).__name__} {str(e)[:60]}")
                            time.sleep(4 * (a + 1))
                    time.sleep(.7)
            if len(o) > 900: p.write_bytes(gzip.compress(json.dumps(o).encode()))
            else: bad.append(f"{y}-{m} 只有 {len(o)}")
    return bad


bad = [] if MINI else fetch(); R0 = {p.name[:7]: json.loads(gzip.decompress(p.read_bytes())) for p in sorted(H.glob("*.json.gz"))}; print("營收月份", len(R0), list(R0)[:1], list(R0)[-1:], bad[:5], flush=True)
exec(inspect.getsource(update.download).replace('"7y"', f'"{YEARS + 4}y"'), update.__dict__)
names = update.stock_list(); data = update.download(list(names)); day = Counter(x.index[-1] for x in data.values()).most_common(1)[0][0]; prof, idx = chip.profile({}, names), chip.indexes(day, YEARS + 2.5)
for t, x in data.items():
    x = x[~x.index.duplicated(keep="last")]; x = x[x.index <= day]; data[t] = x[(x.c > 0) & (x.h > 0) & (x.l > 0)].dropna()
P = chip.Panel(names, data, idx, prof, day, {}, years=YEARS, windows=()); T, n = P.T, P.n; tick = {names[t][0]: t for t in names}
KS = ("k", "d", "k0", "d0", "x", "dead"); W, M = ({k: np.full((T, n), np.nan) for k in KS} for _ in range(2))
for j, c in enumerate(P.code):
    x = data[tick[c]]
    if len(x) < 60: continue
    i = P.d.get_indexer(x.index); g = i >= 0
    for Z, per in ((W, x.index.to_period("W-FRI").asi8), (M, x.index.to_period("M").asi8)):
        B = kb.bars(x, per)
        for k in KS: Z[k][i[g], j] = B[k][g].astype(float)
b = lambda v: np.nan_to_num(v) > 0; i0 = 250; ok = np.zeros(T, bool); ok[i0:] = True; elig = P.traded & (P.amt20 >= .5) & ~np.isnan(P.ma_s); J = wb.Judge(P, elig, ok); hf = J.mid; yr = np.array([int(d[:4]) for d in P.ds]); yl = sorted(set(yr[i0:]))[1:]
# 營收排成「月 × 股票」；月份往前看，只用已經公布的
ms = pd.period_range(min(R0) if R0 else "2015-01", max(R0) if R0 else "2026-11", freq="M"); at = {c: j for j, c in enumerate(P.code)}; RV, LY = (np.full((len(ms), n), np.nan) for _ in range(2))
for q, m in enumerate(ms):
    for c, (a, l) in R0.get(str(m), {}).items():
        if c in at: RV[q, at[c]], LY[q, at[c]] = a if a > 0 else np.nan, l if l > 0 else np.nan
if MINI: g = np.random.default_rng(0); RV = 1e5 * np.exp(np.cumsum(g.normal(0, .1, RV.shape), 0)); LY = np.r_[RV[:1].repeat(12, 0), RV[:-12]]
roll = lambda a, k, f: getattr(pd.DataFrame(a).rolling(k, min_periods=k), f)().to_numpy(); lag = lambda a, k=1: np.r_[np.full((k, a.shape[1]), np.nan), a[:-k]]
with np.errstate(all="ignore"):
    yoy = RV / LY - 1; y3 = roll(RV, 3, "sum") / roll(LY, 3, "sum") - 1; y12 = roll(RV, 12, "sum") / roll(LY, 12, "sum") - 1; top12 = RV >= roll(RV, 12, "max") - 1e-9; top24 = RV >= roll(RV, 24, "max") - 1e-9; pos = lambda a: np.nan_to_num(a, nan=-9)
    C = {"營收年增 20% 以上": yoy >= .2, "營收年增 50% 以上": yoy >= .5, "營收年減": yoy < 0, "近3月年增 20% 以上": y3 >= .2, "近3月比近12月加速": (y3 > y12) & (y3 > 0), "近3月加速 10 個百分點以上": y3 - y12 >= .1, "單月創 12 個月新高": top12, "創 24 個月新高": top24, "創新高＋年增 20%": top12 & (yoy >= .2), "創24月新高＋年增20%＋加速": top24 & (yoy >= .2) & (y3 > y12), "連 3 月年增 20%": roll((yoy >= .2).astype(float), 3, "min") > 0, "由衰退轉成長": (yoy > .05) & (lag(y3) < 0), "沒有創新高也沒成長": ~top12 & (yoy < .05)}
# 公布日：次月 10 日以後的第一個交易日收盤後知道，隔天開盤買
sd = np.full(len(ms), -1); dts = P.d
for q, m in enumerate(ms):
    d = (m + 1).to_timestamp() + pd.Timedelta(days=9); k = int(dts.searchsorted(d)); sd[q] = k if k < T else -1
def spread(c, hold=False):
    """月訊號攤到交易日：只在公布日為真；hold＝一直到下次公布前都為真。"""
    o = np.zeros((T, n), bool); use = [(q, s) for q, s in enumerate(sd) if s >= 0]
    for a, (q, s) in enumerate(use):
        e = use[a + 1][1] if a + 1 < len(use) else T
        if s == 0 or (a + 1 < len(use) and e == s): continue
        o[s:(e if hold else s + 1)] = np.nan_to_num(c[q]).astype(bool)
    return o
def year(v): return {str(y): round(float(v[np.flatnonzero(yr[i0:] == y)[-1]] / v[np.flatnonzero(yr[i0:] == y)[0] - 1] - 1) * 100, 1) for y in yl}
def res(on):
    on = on.astype(int).copy(); on[:i0] = 0; c, m = chip.curve(P, on, i0); h = hf - i0; return {"總報酬": round((c[-1] - 1) * 100), "前半": round((c[h] - 1) * 100), "後半": round((c[-1] / c[h] - 1) * 100), "最大跌幅": chip.fall(c), "平均持股": round(float((on[i0:] > 0).sum(1).mean()), 1), "每年": year(c), **trades(P, on, i0)}
with np.errstate(all="ignore"):
    hi = roll(P.A, 250, "max"); near = P.A / hi; ret = lambda k: P.A / lag(P.A, k) - 1; conf = (M["k"] > M["d"]) & (M["k0"] > M["d0"]); core = b(W["x"]) & elig & conf & P.up; md = b(M["dead"]); vol = roll(pd.DataFrame(P.A).pct_change().to_numpy(), 120, "std")
    mom = P.A / lag(P.A, 240) - 1; mom6 = lag(P.A, 20) / lag(P.A, 140) - 1; newhi = (P.A >= hi - 1e-9) & (lag(roll((P.A >= hi - 1e-9).astype(float), 60, "max")) < .5)
out = {"範圍": {"從": P.ds[i0], "到": P.ds[-1], "中間": P.ds[hf], "月數": len(R0), "沒抓到": bad[:8]}, "營收訊號": {}, "營收＋技術": {}, "月周KD＋營收": {}, "其他": {}, "組合": {}}
E = {k: spread(v) for k, v in C.items()}; HD = {k: spread(v, True) for k, v in C.items()}
for k, e in E.items(): out["營收訊號"][k] = J.all(e, HS) | {"每月": round(float((e & elig)[i0:].sum() / max(1, (sd >= i0).sum())), 1)}
good = {k: E[k] for k in ("營收年增 20% 以上", "創新高＋年增 20%", "近3月比近12月加速", "創24月新高＋年增20%＋加速", "連 3 月年增 20%")}
for k, e in good.items(): out["營收＋技術"][k] = {"60MA在240MA上": J.all(e & P.up, HS), "60MA在下": J.all(e & ~P.up, HS), "離一年高點10%內": J.all(e & (near >= .9), HS), "離一年高點20%以上": J.all(e & (near < .8), HS), "月KD多頭": J.all(e & conf, HS), "月KD空頭": J.all(e & ~(M["k"] > M["d"]), HS)}
for k in C: out["月周KD＋營收"][k] = {"有": J.all(core & HD[k], HS), "沒有": J.all(core & ~HD[k], HS)}
print("營收完成", flush=True)
me = np.r_[np.diff(P.d.month) != 0, True]; col = np.repeat(me[:, None], n, 1); rk = lambda v: pd.DataFrame(np.where(elig, v, np.nan)).rank(axis=1, pct=True).to_numpy()
with np.errstate(all="ignore"):
    O = {"第一次創一年新高": newhi, "創一年新高＋量增": newhi & (P.volx >= 1.5), "一年漲幅前10%": col & (rk(mom) >= .9), "半年動能前10%": col & (rk(mom6) >= .9), "低波動前20%": col & (rk(-vol) >= .8), "低波動＋一年漲幅前30%": col & (rk(-vol) >= .7) & (rk(mom) >= .7)}
for k, e in O.items(): out["其他"][k] = J.all(e, HS)
def hold(sel, when):
    o, cur = np.zeros((T, n), bool), np.zeros(n, bool)
    for i in range(T):
        if when[i]: cur = sel[i] & elig[i]
        o[i] = cur
    return o
wn = np.zeros(T, bool); wn[sd[sd >= 0]] = True
def top(score, cond, N):
    s = np.where(cond & elig, score, -np.inf); o = np.zeros((T, n), bool)
    for i in np.flatnonzero(wn): q = np.argsort(-s[i])[:N]; o[i, q[s[i, q] > -np.inf]] = True
    return hold(o, wn)
full = lambda v: np.nan_to_num(spread_v(v), nan=-np.inf)
def spread_v(v):
    o = np.full((T, n), np.nan)
    for q, s in enumerate(sd):
        if s > 0: o[s] = v[q]
    return o
Y = spread_v(np.clip(yoy, -1, 5)); ACC = spread_v(np.clip(y3 - y12, -1, 3)); A = E["創新高＋年增 20%"]; B2 = E["創24月新高＋年增20%＋加速"]
PF = {"營收年增20%，每月換": hold(E["營收年增 20% 以上"], wn), "創新高＋年增20%，每月換": hold(A, wn), "創新高＋年增20%＋60MA在上，每月換": hold(A & P.up, wn), "創新高＋年增20%＋離高點10%內，每月換": hold(A & (near >= .9), wn), "創24月新高＋年增20%＋加速，每月換": hold(B2, wn), "創24月新高＋年增20%＋加速＋60MA在上，每月換": hold(B2 & P.up, wn), "創24月新高…＋月KD多頭，每月換": hold(B2 & conf, wn),
      "創新高＋年增20%＋60MA在上，年增最高20檔": top(Y, A & P.up, 20), "創新高＋年增20%＋60MA在上，年增最高10檔": top(Y, A & P.up, 10), "創新高＋年增20%＋60MA在上，離高點最近20檔": top(near, A & P.up, 20), "月周KD": keep(core, md), "月周KD＋營收年增20%": keep(core & HD["營收年增 20% 以上"], md), "月周KD＋營收創新高年增20%": keep(core & HD["創新高＋年增 20%"], md), "月周KD＋近3月加速": keep(core & HD["近3月比近12月加速"], md), "月周KD＋營收沒成長": keep(core & HD["營收年減"], md),
      "一年漲幅前10%，每月換": hold(O["一年漲幅前10%"], me), "低波動前20%，每月換": hold(O["低波動前20%"], me), "低波動＋一年漲幅前30%，每月換": hold(O["低波動＋一年漲幅前30%"], me)}
for k, v in PF.items(): out["組合"][k] = res(v); print(k, out["組合"][k]["總報酬"], flush=True)
# 驗證：公布日往後延、只看成交大的、隨機挑幾檔、還有「和營收無關」的對照組
V = out["驗證"] = {}; key = "創新高＋年增 20%"; sd0 = sd.copy()
for dl in (0, 3, 5, 10):
    sd = np.where(sd0 >= 0, np.minimum(sd0 + dl, T - 1), -1); e, hd = spread(C[key]), spread(C[key], True); wn = np.zeros(T, bool); wn[sd[sd >= 0]] = True
    V[f"晚 {dl} 天才買"] = {"營收單獨": J.all(e, HS), "月周KD＋營收": J.all(core & hd, HS), "組合：營收＋離高點10%內": res(hold(e & (near >= .9), wn)), "組合：月周KD＋營收": res(keep(core & hd, md))}
sd = sd0; hd = HD[key]; big = P.amt20 >= 3
V["成交3億以上"] = {"營收單獨": J.all(E[key] & big, HS), "月周KD＋營收": J.all(core & hd & big, HS), "組合：月周KD＋營收": res(keep(core & hd & big, md))}
old = {k: spread(np.r_[np.zeros((6, n), bool), np.nan_to_num(C[k][:-6]).astype(bool)]) for k in (key,)}; V["對照：用半年前的營收"] = {"營收單獨": J.all(old[key], HS)}
g = np.random.default_rng(3); cc = core & hd; V["月周KD＋營收，隨機挑"] = {}
for N in (5, 10, 20):
    Q = []
    for z in range(3 if MINI else 100):
        on, s_ = np.zeros((T, n), int), np.zeros(n, bool)
        for i in range(i0, T):
            s_ &= ~md[i]; q = np.flatnonzero(cc[i] & ~s_ & ~md[i]); k = N - int(s_.sum())
            if k > 0 and len(q): s_[g.permutation(q)[:k]] = True
            on[i] = s_
        v, mk = chip.curve(P, on, i0); Q.append((v[-1] * 100 - 100, chip.fall(v), v[-1] > mk[-1]))
    Q = np.array(Q, float); V["月周KD＋營收，隨機挑"][f"{N}檔"] = {"總報酬": [round(float(v)) for v in np.percentile(Q[:, 0], (10, 50, 90))], "最大跌幅": [round(float(v)) for v in np.percentile(Q[:, 1], (10, 50, 90))], "贏大盤": round(float(Q[:, 2].mean()) * 100)}
V["現在符合"] = {"營收創新高＋年增20%（最新公布）": int((C[key][-1] & elig[-1]).sum()), "月周KD＋營收 最近8週": [int(x) for x in cc[b(W["x"]).any(1)].sum(1)[-8:]], "每週平均": round(float(cc[i0:].sum() / max(1, b(W["x"])[i0:].any(1).sum())), 1)}
m = chip.curve(P, np.zeros((T, n), int), i0)[1]; al = [1.]
for i in range(i0 + 1, T): al.append(al[-1] * (1 + np.nanmean(P.A[i][elig[i - 1]] / P.A[i - 1][elig[i - 1]] - 1)))
al = np.array(al); out["組合"]["大盤含息"] = {"總報酬": round((m[-1] - 1) * 100), "最大跌幅": chip.fall(m), "每年": year(m)}; out["組合"]["全部股票平均"] = {"總報酬": round((al[-1] - 1) * 100), "最大跌幅": chip.fall(al), "每年": year(al)}
json.dump(out, open("rev_bt.json", "w"), ensure_ascii=False, indent=1, default=float); print("完成", out["範圍"])
