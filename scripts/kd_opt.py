"""月周KD 策略的優化測試：同一週很多檔時先挑誰、大盤差時要不要停、怎麼賣、籌碼有沒有幫助。只輸出統計（kd_opt.json）。"""
import gzip, inspect, json, sys, warnings
from collections import Counter
import numpy as np, pandas as pd
import chip, chipsx, surge, update, warrant_bt as wb, kd_bt as kb
from kd_bt import keep, stop, trades, YEARS, COST
warnings.filterwarnings("ignore"); wb.HS = HS = (20, 60, 120); MINI = "mini" in sys.argv
exec(inspect.getsource(kb.bars).replace("return dict(", "return dict(sp=lo + (hi - lo) * (3 * d0 - 2 * k0) / 100, "), globals())
exec(inspect.getsource(update.download).replace('"7y"', f'"{YEARS + 4}y"'), update.__dict__)
names = update.stock_list(); data = update.download(list(names)); day = Counter(x.index[-1] for x in data.values()).most_common(1)[0][0]; prof, idx = chip.profile({}, names), chip.indexes(day, YEARS + 2.5)
for t, x in data.items():
    x = x[~x.index.duplicated(keep="last")]; x = x[x.index <= day]; data[t] = x[(x.c > 0) & (x.h > 0) & (x.l > 0)].dropna()
P = chip.Panel(names, data, idx, prof, day, {}, years=YEARS, windows=()); T, n = P.T, P.n; tick = {names[t][0]: t for t in names}; print("表格", T, n, flush=True)
KS = ("k", "d", "k0", "d0", "x", "end", "dead", "osc", "sp"); W, M = ({k: np.full((T, n), np.nan) for k in KS} for _ in range(2))
for j, c in enumerate(P.code):
    x = data[tick[c]]
    if len(x) < 60: continue
    i = P.d.get_indexer(x.index); g = i >= 0
    for Z, per in ((W, x.index.to_period("W-FRI").asi8), (M, x.index.to_period("M").asi8)):
        B = bars(x, per)
        for k in KS: Z[k][i[g], j] = B[k][g].astype(float)
b = lambda v: np.nan_to_num(v) > 0; i0 = 250; ok = np.zeros(T, bool); ok[i0:] = True; elig = P.traded & (P.amt20 >= .5) & ~np.isnan(M["k"]) & ~np.isnan(P.ma_s); J = wb.Judge(P, elig, ok); hf = J.mid
old = lambda a, k: np.r_[np.full((k, n), np.nan), a[:-k]]; yr = np.array([int(d[:4]) for d in P.ds]); yl = sorted(set(yr[i0:]))[1:]
year = lambda v: {str(y): round(float(v[np.flatnonzero(yr[i0:] == y)[-1]] / v[np.flatnonzero(yr[i0:] == y)[0] - 1] - 1) * 100, 1) for y in yl}
def res(on, more=True):
    on = on.copy(); on[:i0] = 0; c, m = chip.curve(P, on, i0); h = hf - i0; o = {"總報酬": round((c[-1] - 1) * 100), "前半": round((c[h] - 1) * 100), "後半": round((c[-1] / c[h] - 1) * 100), "最大跌幅": chip.fall(c), "平均持股": round(float((on[i0:] > 0).sum(1).mean()), 1)}
    if more: o |= {"每年": year(c), **trades(P, on, i0)}
    return o
with np.errstate(all="ignore"):
    mb, conf = M["k"] > M["d"], (M["k"] > M["d"]) & (M["k0"] > M["d0"]); core = b(W["x"]) & elig & conf & P.up; md = b(M["dead"]); ret = lambda k: P.A / old(P.A, k) - 1; own, ex, gx, br = P.excess(20); g60 = P.excess(60)[2]
    vol = pd.DataFrame(P.A).pct_change().rolling(20).std().to_numpy(); hi = pd.DataFrame(P.A).rolling(250, min_periods=200).max().to_numpy()
    V = {"月K高低": M["k"], "月KD差距": M["k"] - M["d"], "周K高低": W["k"], "20天漲幅": ret(20), "60天漲幅": ret(60), "120天漲幅": ret(120), "離60MA": P.d60, "每天波動": vol, "成交金額": P.amt20, "量比平常": P.volx, "離賣出價": 1 - M["sp"] / P.C, "離一年高點": P.A / hi, "股價高低": P.C, "族群20天強弱": gx[:, P.grp], "族群60天強弱": g60[:, P.grp]}
    out = {"範圍": {"從": P.ds[i0], "到": P.ds[-1], "中間": P.ds[hf], "訊號數": int(core[i0:].sum())}, "挑股": {}, "大盤": {}, "賣法": {}, "檔數": {}, "籌碼": {}}
    R = {}
    for k, v in V.items():
        u = np.where(J.elig & ~np.isnan(v), v, np.nan); c = (~np.isnan(u)).sum(1, keepdims=True); R[k] = np.where(np.isnan(u), np.nan, np.argsort(np.argsort(np.where(np.isnan(u), np.inf, u), 1), 1) / np.maximum(c - 1, 1))
        out["挑股"][k] = {a: J.all(core & (R[k] >= lo) & (R[k] < up), HS) for a, lo, up in (("後段（0～50%）", 0, .5), ("中段（50～80%）", .5, .8), ("前段（80～100%）", .8, 1.01))}
    out["挑股"]["全部"] = {"全部": J.all(core, HS)}; print("挑股完成", flush=True)
base = keep(core, md); out["大盤"]["不看大盤"] = res(base)
def pick(score, N, seed=None):
    g = np.random.default_rng(seed); on, s = np.zeros((T, n), int), np.zeros(n, bool)
    for i in range(i0, T):
        s &= ~md[i]; q = np.flatnonzero(core[i] & ~s & ~md[i]); k = N - int(s.sum())
        if k > 0 and len(q): s[g.permutation(q)[:k] if score is None else q[np.argsort(-np.nan_to_num(score[i, q], nan=-9), kind="stable")][:k]] = True
        on[i] = s
    return on
for N in (10, 20):
    Q = [res(pick(None, N, z), False) for z in range(4 if MINI else 60)]; out["檔數"][f"{N}檔 隨機"] = {k: [round(float(v), 1) for v in np.percentile([q[k] for q in Q], (10, 50, 90))] for k in ("總報酬", "前半", "後半", "最大跌幅")}
    for k in list(R)[:3 if MINI else 99]: out["檔數"][f"{N}檔 {k}高的先"], out["檔數"][f"{N}檔 {k}低的先"] = res(pick(R[k], N), False), res(pick(-R[k], N), False)
    print(N, "檔完成", flush=True)
tw = pd.Series(P.MC[:, 0]); up240 = (tw > tw.rolling(240, min_periods=200).mean()).to_numpy(); up60 = (tw > tw.rolling(60).mean()).to_numpy(); i = idx["上市"]; zz = pd.DataFrame({k: i.c for k in "ohlc"}); zz = zz[~zz.index.duplicated()]; B = bars(zz, zz.index.to_period("M").asi8); at = P.d.get_indexer(zz.index); tk = np.zeros(T, bool); tk[at[at >= 0]] = (B["k"] > B["d"])[at >= 0]
with np.errstate(all="ignore"): bd = np.nan_to_num(np.nansum(np.where(elig, mb, 0), 1) / np.maximum(elig.sum(1), 1))
col = lambda v: np.repeat(v[:, None], n, 1)
for k, v in {"大盤在240MA上": up240, "大盤在60MA上": up60, "大盤月KD多頭": tk, "一半以上股票月KD多頭": bd >= .5}.items():
    out["大盤"][k + "才買"] = res(keep(core & col(v), md)); out["大盤"][k + "才抱，不是就全賣"] = res(base * col(v)); out["大盤"][k + " 比例"] = round(float(v[i0:].mean()) * 100); out["大盤"][k + " 訊號差別"] = {"是": J.all(core & col(v), HS), "不是": J.all(core & ~col(v), HS)}
print("大盤完成", flush=True)
def trail(ent, out_, pct=None, slow=None):
    on, s, top, buy, age = np.zeros((T, n), int), np.zeros(n, bool), np.full(n, np.nan), np.full(n, np.nan), np.zeros(n, int)
    for i in range(T):
        new = (on[i - 1] > 0) & np.isnan(buy) if i else s; buy = np.where(new, np.where(np.isnan(P.OA[i]), P.A[i], P.OA[i]), buy); top = np.fmax(np.where(np.isnan(buy), np.nan, top), np.where(np.isnan(buy), np.nan, P.A[i])); age = np.where(s, age + 1, 0)
        with np.errstate(all="ignore"): hit = (P.A[i] < top * (1 - pct)) if pct else (age >= slow) & (P.A[i] < buy)
        s = (s | ent[i]) & ~out_[i] & ~hit; on[i] = s; buy, top = np.where(s, buy, np.nan), np.where(s, top, np.nan)
    return on
with np.errstate(all="ignore"): early = (M["k"] < M["d"]) & (M["k0"] >= M["d0"]); w2 = b(W["dead"]) & (W["k"] > 80); d240 = P.C < P.ma_s
for k, v in {"月底死亡交叉才賣": base, "月中一看到死亡交叉就賣": keep(core, early | md), "從最高點跌15%就賣": trail(core, md, .15), "從最高點跌20%就賣": trail(core, md, .2), "從最高點跌30%就賣": trail(core, md, .3), "抱60天還賠錢就賣": trail(core, md, None, 60), "抱20天還賠錢就賣": trail(core, md, None, 20), "停損10%": stop(core, md, P, .1), "停損15%": stop(core, md, P, .15), "或周K80以上死亡交叉": keep(core, md | w2), "或跌破240MA": keep(core, md | d240)}.items(): out["賣法"][k] = res(v)
print("賣法完成", flush=True)
# 籌碼：只有最近約兩年
at = {c: j for j, c in enumerate(P.code)}; X = {k: np.full((T, n), np.nan) for k in ("fi", "it", "sb")}; have = np.zeros(T, bool)
for i, d in enumerate(P.ds):
    try: A = [json.loads(gzip.decompress(open(f"cxh/{m}-{d}.json.gz", "rb").read())) for m in chipsx.MK]
    except FileNotFoundError: continue
    have[i] = True
    for m, r in enumerate(A):
        for k in ("fi", "it"): X[k][i, P.mk == m] = 0
        for c, v in r["in"].items():
            if c in at: X["fi"][i, at[c]], X["it"][i, at[c]] = v[0] / 1000, v[1] / 1000
        for c, v in r["sb"].items():
            if c in at: X["sb"][i, at[c]] = v
if have.sum() > 100:
    lots = np.maximum(pd.DataFrame(P.V / 1000).rolling(20, min_periods=15).mean().to_numpy(), 1); roll = lambda a, g: pd.DataFrame(a).rolling(g, min_periods=g).sum().to_numpy(); c = np.cumsum(np.r_[0, have]); full = np.zeros(T, bool); full[41:] = (c[42:] - c[:-42][:len(c) - 42]) >= 41; J2 = wb.Judge(P, elig, full); out["籌碼"]["天數"] = J2.days
    for g in (5, 20):
        fl, cr = chipsx.BIG[g][:2]; f, t_, s_ = np.nan_to_num(roll(X["fi"], g) / (lots * g) / fl), np.nan_to_num(roll(X["it"], g) / (lots * g) / fl), np.nan_to_num((X["sb"] - old(X["sb"], g)) / (lots * g) / cr); a = (f >= 1).astype(int) - (f <= -1) + (t_ >= 1) - (s_ >= 1)
        out["籌碼"][f"{g}天"] = {k: J2.all(core & v, (20, 60)) for k, v in {"全部買點": np.ones((T, n), bool), "分數1以上": a >= 1, "分數0": a == 0, "分數-1以下": a <= -1, "外資買": f >= 1, "外資賣": f <= -1, "投信買": t_ >= 1, "借券增": s_ >= 1}.items()}
# 第二輪：三種偏弱的買點合起來避開，以及只買幾檔的差別
Y = out["偏弱"] = {}; w1, w2_, w3 = R["月K高低"] < .5, R["離賣出價"] < .5, R["離一年高點"] < .5; cnt = w1.astype(int) + w2_ + w3; good = core & (cnt == 0)
Y["買點"] = {k: {**J.all(core & v, HS), "檔數": int((core & v)[i0:].sum())} for k, v in {"月K 在後半段": w1, "離賣出價太近": w2_, "離一年高點太遠": w3, "有任何一種": cnt > 0, "有兩種以上": cnt > 1, "都沒有": cnt == 0}.items()}
cut = pd.Series(P.C[:, 0]).index; buf = 1 - M["sp"] / P.C; h2 = P.A / hi; L = lambda v: {k: J.all(core & q, HS) for k, q in v.items()}
with np.errstate(all="ignore"):
    Y["固定門檻"] = {"月K": L({"50以下": M["k"] < 50, "50～70": (M["k"] >= 50) & (M["k"] < 70), "70～80": (M["k"] >= 70) & (M["k"] < 80), "80以上": M["k"] >= 80}), "離賣出價": L({"5%以內": buf < .05, "5～10%": (buf >= .05) & (buf < .1), "10～20%": (buf >= .1) & (buf < .2), "20%以上": buf >= .2}), "離一年高點": L({"20%以上": h2 < .8, "10～20%": (h2 >= .8) & (h2 < .9), "10%以內": h2 >= .9})}
    weakf = (M["k"] < 60) | (buf < .05) | (h2 < .8); Y["固定門檻合起來"] = {"偏弱（月K60以下、離賣出價5%內、或離高點20%以上）": {**J.all(core & weakf, HS), "檔數": int((core & weakf)[i0:].sum())}, "其他": {**J.all(core & ~weakf, HS), "檔數": int((core & ~weakf)[i0:].sum())}}
Y["組合"] = {"全部": res(base), "避開偏弱（名次）": res(keep(good, md)), "避開偏弱（固定門檻）": res(keep(core & ~weakf, md)), "只買偏弱（固定門檻）": res(keep(core & weakf, md)), "全部，月中看到就賣": res(keep(core, early | md)), "避開偏弱（固定門檻），月中看到就賣": res(keep(core & ~weakf, early | md))}
mon = np.array([d[:7] for d in P.ds]); dm = np.array([(mon[:i] == mon[i]).sum() for i in range(T)]); Y["月份中的時間"] = {k: J.all(core & col(v), HS) for k, v in {"月初第一週": dm < 5, "第二週": (dm >= 5) & (dm < 10), "第三週": (dm >= 10) & (dm < 15), "第四週以後": dm >= 15}.items()}
core0 = core; Y["只買幾檔"] = {}
for nm, e in (("全部買點", core0), ("避開偏弱", core0 & ~weakf)):
    core = e
    for N in (5, 10, 20):
        Q = [res(pick(None, N, z), False) for z in range(3 if MINI else 100)]; Y["只買幾檔"][f"{nm} {N}檔"] = {k: [round(float(v)) for v in np.percentile([q[k] for q in Q], (10, 50, 90))] for k in ("總報酬", "前半", "後半", "最大跌幅")} | {"贏大盤": round(float(np.mean([q["總報酬"] > (chip.curve(P, base * 0, i0)[1][-1] - 1) * 100 for q in Q])) * 100)}
core = core0
json.dump(out, open("kd_opt.json", "w"), ensure_ascii=False, indent=1, default=float); print("完成", out["範圍"])
