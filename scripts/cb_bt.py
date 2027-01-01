"""可轉債回測：股價站上轉換價之後，股票和可轉債後來怎麼走、多常漲一倍。只輸出統計數字（cb_bt.json），不含代號。"""
import gzip, json, sys, time, warnings
from collections import Counter
from pathlib import Path
import numpy as np, pandas as pd
import cb as live, chip
warnings.filterwarnings("ignore"); COST = chip.COST / 100; HS = (20, 60, 120, 250)
I = dict(name=0, cs=1, ce=2, conv=3, eff=4, ps=5, pe=6, pp=7, rs=8, re=9, rp=10, off=11, orig=12, bal=13, cb=14, stk=15, halt=16)

def read(folder):
    R = {}
    for f in sorted(Path(folder).glob("*.json.gz")): R.update({k: v for k, v in json.loads(gzip.decompress(f.read_bytes())).items() if v})
    return dict(sorted(R.items()))

def build(R, P, adj=None):
    """每檔可轉債 × 每天：轉換價值比（股價/轉換價）、可轉債價、餘額比、成交張數。日期對齊股票的交易日。"""
    ds = P.ds; at = {d: i for i, d in enumerate(ds)}; codes = sorted({c for v in R.values() for c in v["i"]}); K = {c: k for k, c in enumerate(codes)}; T, n = len(ds), len(codes)
    B = {k: np.full((T, n), np.nan) for k in ("par", "cb", "bal", "conv", "stk", "vol", "orig")}; end, start, put = [""] * n, [""] * n, {}
    f = lambda x: x if isinstance(x, (int, float)) else np.nan
    fix = [0, 0]
    for d, v in R.items():
        i = at.get(d)
        if i is None: continue
        for c, x in v["i"].items():
            k = K[c]; conv, stk = f(x[I["conv"]]), f(x[I["stk"]])
            if adj and adj.get(c) and conv > 0:
                true = live.price(adj[c], conv, live.iso(str(x[I["eff"]] or "")), d); fix[0] += abs(true / conv - 1) > .002; fix[1] += 1; conv = true
            if conv > 0 and stk > 0: B["par"][i, k] = stk / conv; B["conv"][i, k] = conv; B["stk"][i, k] = stk
            cb = f(x[I["cb"]]); B["cb"][i, k] = cb if cb > 0 else np.nan; o = f(x[I["orig"]]); B["orig"][i, k] = o / 1e8; b = f(x[I["bal"]]); B["bal"][i, k] = b / o if o > 0 and b == b else np.nan
            end[k], start[k] = x[I["ce"]] or "", x[I["cs"]] or ""
            if x[I["rs"]] : put.setdefault(k, d)
        for c, x in (v.get("t") or {}).items():
            if c in K: B["vol"][i, K[c]] = f(x[4]) if x[4] else 0
    col = {c: j for j, c in enumerate(P.code)}; own = np.array([col.get(c[:4], -1) for c in codes])
    # 交換債或代號對不到的：官方列的股價要跟股票收盤價對得上才算
    same = []
    for k, j in enumerate(own):
        if j >= 0:
            a, b = B["stk"][:, k], P.C[:, j]; m = ~np.isnan(a) & ~np.isnan(b); ra, rb = np.diff(a[m]) / a[m][:-1], np.diff(b[m]) / b[m][:-1]; q = float((np.abs(ra - rb) > .004).mean()) if m.sum() > 5 else 1; same.append(q)      # 股價來源會往回調整配股和減資，所以比每天漲跌幅
            if q > .1: own[k] = -1
    return B, codes, own, np.array(end), np.array(start), put, {"可轉債檔數": n, "對到股票": int((own >= 0).sum()), "股價對不上": int(sum(q > .1 for q in same)), "轉換價用公告修正的比例": round(fix[0] / max(1, fix[1]) * 100, 1)}

def fwd_max(A, h, fn="max"):
    x = pd.DataFrame(A[::-1]); r = getattr(x.rolling(h, min_periods=1), fn)().to_numpy()[::-1]; out = np.full(A.shape, np.nan); out[:-1] = r[1:]; out[len(A) - h:] = np.nan; return out

class Out:
    """股票後來的表現：隔天開盤買。"""
    def __init__(s, P):
        s.P, s.T = P, P.T; buy = np.full(P.A.shape, np.nan); buy[:-1] = np.where(P.locked[1:], np.nan, P.OA[1:]); s.buy = buy; s.r, s.x, s.mx, s.mn = {}, {}, {}, {}
        A = np.where(np.isnan(P.A), np.nan, P.A)
        for h in HS:
            e = np.full(A.shape, np.nan); e[:-h] = A[h:]; s.r[h] = e / buy - 1 - COST; s.x[h] = P.forward(h) - COST; s.mx[h] = fwd_max(A, h) / buy - 1; s.mn[h] = fwd_max(A, h, "min") / buy - 1
        s.mx[500] = fwd_max(A, 500) / buy - 1

def nw(e, d, T, L):
    z = np.zeros(T); z[d] = e - e.mean(); g = (z * z).sum() + 2 * sum((1 - k / (L + 1)) * (z[k:] * z[:-k]).sum() for k in range(1, L + 1)); return e.mean() / max(1e-12, np.sqrt(max(g, 1e-18)) / len(e))

def score(O, sel, base, mid):
    """sel：訊號；base：同一天可比的股票（都有發可轉債）。"""
    res = {"次數": int(sel.sum())}; pc = lambda v: None if v != v else round(float(v) * 100, 1)
    for h in HS:
        ok = sel & ~np.isnan(O.r[h]) & ~np.isnan(O.x[h]); n = int(ok.sum())
        if n < 25: res[h] = {"n": n}; continue
        r, x = O.r[h][ok], O.x[h][ok]; bs = base & ~np.isnan(O.x[h]); d = np.flatnonzero(ok.any(1) & (bs.sum(1) >= 15)); e = np.array([O.x[h][i][ok[i]].mean() - O.x[h][i][bs[i]].mean() for i in d]); m = ok & ~np.isnan(O.mx[h])
        res[h] = {"n": n, "平均": pc(r.mean()), "中位": pc(np.median(r)), "賺錢": pc((r > 0).mean()), "對大盤": pc(x.mean()), "贏大盤": pc((x > 0).mean()), "贏同類": pc(e.mean()) if len(e) else None, "t": round(float(nw(e, d, O.T, h)), 2) if len(e) > 5 else None, "前半": pc(e[d < mid].mean()) if (d < mid).any() else None, "後半": pc(e[d >= mid].mean()) if (d >= mid).any() else None,
                  "漲3成": pc((O.mx[h][m] >= .3).mean()), "漲5成": pc((O.mx[h][m] >= .5).mean()), "漲一倍": pc((O.mx[h][m] >= 1).mean()), "跌2成": pc((O.mn[h][m] <= -.2).mean()), "跌3成": pc((O.mn[h][m] <= -.3).mean())}
    m = sel & ~np.isnan(O.mx[500]); res[500] = {"n": int(m.sum()), "漲一倍": pc((O.mx[500][m] >= 1).mean()) if m.sum() >= 25 else None}
    return res

def race(P, O, sel, up=1.0, dn=-.2, h=250):
    """先漲一倍還是先跌兩成。"""
    c = Counter(); t = []
    for i, j in zip(*np.nonzero(sel)):
        b = O.buy[i, j]
        if not b > 0 or i + h >= P.T: continue
        p = P.A[i + 1:i + 1 + h, j] / b - 1; a, z = np.flatnonzero(p >= up), np.flatnonzero(p <= dn); a, z = a[0] if len(a) else 9999, z[0] if len(z) else 9999
        c["先漲到" if a < z else "先跌到" if z < a else "都沒有"] += 1
        if a < z: t.append(int(a))
    n = sum(c.values()); return {"n": n, **{k: round(v / n * 100, 1) for k, v in c.items()}, "漲到花幾天_中位": int(np.median(t)) if t else None} if n else {"n": 0}

def bond(B, ev, hs=(60, 120, 250)):
    """改買可轉債本身：當天參考價買；可轉債下市時，用轉換價值和最後價格較高者、沒有轉換價值就用最後價格。"""
    last0 = ~np.isnan(B["cb"]); cb, par = pd.DataFrame(B["cb"]).ffill().where(pd.DataFrame(last0)[::-1].cummax()[::-1]).to_numpy(), pd.DataFrame(B["par"]).ffill().to_numpy(); T = len(cb); last = {k: np.flatnonzero(~np.isnan(cb[:, k]))[-1] for k in range(cb.shape[1]) if (~np.isnan(cb[:, k])).any()}; res = {}; rows = {h: [] for h in hs}; vol = []
    for i, k in zip(*np.nonzero(ev)):
        b = cb[i, k]
        if not b > 0: continue
        vol.append(np.nan_to_num(B["vol"][i, k])); 
        for h in hs:
            if i + h >= T: continue
            e = min(i + h, last[k]); gone = last[k] < i + h; end = cb[e, k]; seg = cb[i + 1:e + 1, k]
            if gone and par[e, k] * 100 > end: end = par[e, k] * 100
            hi, lo = (np.nanmax(seg), np.nanmin(seg)) if len(seg) and (~np.isnan(seg)).any() else (end, end); rows[h].append((end / b - 1, max(hi, end) / b - 1, min(lo, end) / b - 1, b, gone))
    for h, x in rows.items():
        x = np.array(x, float)
        if len(x) < 20: res[h] = {"n": len(x)}; continue
        res[h] = {"n": len(x), "平均": round(x[:, 0].mean() * 100, 1), "中位": round(np.median(x[:, 0]) * 100, 1), "賺錢": round((x[:, 0] > 0).mean() * 100, 1), "漲3成": round((x[:, 1] >= .3).mean() * 100, 1), "漲5成": round((x[:, 1] >= .5).mean() * 100, 1), "漲一倍": round((x[:, 1] >= 1).mean() * 100, 1), "跌1成": round((x[:, 2] <= -.1).mean() * 100, 1), "跌2成": round((x[:, 2] <= -.2).mean() * 100, 1), "跌3成": round((x[:, 2] <= -.3).mean() * 100, 1), "買進價中位": round(float(np.median(x[:, 3])), 1), "期間下市": round(x[:, 4].mean() * 100, 1)}
    res["當天有成交"] = round(float(np.mean(np.array(vol) > 0)) * 100, 1) if vol else None; res["當天張數中位"] = float(np.median(vol)) if vol else None; return res

def crosses(par, wait=20, keep=1):
    """之前連續 wait 天都在轉換價下面，今天站上（keep>1：連續站穩幾天那天才算）。"""
    T, n = par.shape; ev = np.zeros((T, n), bool); below = np.zeros(n, int); up = np.zeros(n, int); arm = np.zeros(n, bool)
    for i in range(T):
        p = par[i]; ok = ~np.isnan(p); hi = ok & (p >= 1); lo = ok & (p < 1)
        arm = np.where(hi & (below >= wait), True, np.where(lo, False, arm)); up = np.where(hi, up + 1, np.where(lo, 0, up)); ev[i] = arm & (up == keep) & hi; arm = np.where(ev[i], False, arm); below = np.where(lo, below + 1, np.where(hi, 0, below))
    return ev

def port(P, ent, parS, rule, i0):
    """照規則抱：漲一倍賣、跌破轉換價一成賣、從最高點回落賣、最多抱幾天。"""
    on = np.zeros((P.T, P.n), int); cost, peak, age = np.full(P.n, np.nan), np.full(P.n, np.nan), np.zeros(P.n, int)
    for i in range(i0, P.T):
        a = P.A[i]; h = age > 0; peak = np.where(h, np.fmax(peak, a), peak); g = a / cost - 1
        out = h & ((g >= rule.get("up", 99)) | (g <= -rule.get("sl", 99)) | (parS[i] < rule.get("par", -1)) | (a / peak - 1 <= -rule.get("tr", 99)) | (age >= rule.get("days", 10 ** 6)))
        age = np.where(out, 0, np.where(h, age + 1, 0)); new = ent[i] & (age == 0) & ~out & (a > 0); age = np.where(new, 1, age); cost, peak = np.where(new, a, cost), np.where(new, a, peak); on[i] = age
    v, m = chip.curve(P, on, i0); return [round((v[-1] - 1) * 100, 1), chip.fall(v), round(float((on[i0:] > 0).sum(1).mean()), 1)], [round((m[-1] - 1) * 100, 1), chip.fall(m)]

def run(P, R, adj=None):
    B, codes, own, end, start, put, info = build(R, P, adj); T, n = P.T, P.n; out = {"對應": info, "範圍": {"從": P.ds[0], "到": P.ds[-1], "可轉債資料天數": int((~np.isnan(B["par"])).any(1).sum())}}; O = Out(P); par = B["par"]; has = (~np.isnan(par)).any(1); first = int(np.flatnonzero(has)[0])
    onP = lambda M, how: np.stack([how(M[:, own == j]) if (own == j).any() else np.full(T, np.nan) for j in range(n)], 1)
    liquid = P.traded & (P.amt20 >= .1); alive = np.zeros((T, n), bool); parS = np.full((T, n), np.nan)
    for k, j in enumerate(own):
        if j >= 0: alive[:, j] |= ~np.isnan(par[:, k]); parS[:, j] = np.fmax(parS[:, j], par[:, k])
    # 可轉債下市後用還原股價接著算轉換價值比，賣出規則才不會中斷
    for j in range(n):
        f = np.flatnonzero(~np.isnan(parS[:, j]))
        if len(f) and f[-1] < T - 1: z = f[-1]; parS[z + 1:, j] = parS[z, j] * P.A[z + 1:, j] / P.A[z, j]
    base = alive & liquid; yrs = np.array([int(d[:4]) for d in P.ds]); mid = first + (T - first) // 2; out["範圍"]["中間"] = P.ds[mid]; out["範圍"]["每天有可轉債的股票"] = round(float(base[first:].sum(1).mean()), 1); out["範圍"]["從"] = P.ds[first]
    def lift(e, cond=None):
        r = np.zeros((T, n), bool)
        for i, k in zip(*np.nonzero(e if cond is None else e & cond)):
            if own[k] >= 0: r[i, own[k]] = True
        return r & liquid
    ev = crosses(par); S = lift(ev); out["事件"] = {"站上次數_可轉債": int(ev.sum()), "站上次數_股票": int(S.sum()), "幾檔可轉債": int(ev.any(0).sum()), "每年": {int(y): int(S[yrs == y].sum()) for y in np.unique(yrs[first:])}}
    full = ~np.isnan(par); got = full.any(0); old = np.array([full[:, k].sum() >= 250 for k in range(len(codes))]); mxp = np.nanmax(np.where(full, par, np.nan), 0); out["一生"] = {"看滿一年的檔數": int(old.sum()), **{f"轉換價值曾到{int(x * 100)}": round(float((mxp[old] >= x).mean()) * 100, 1) for x in (1, 1.2, 1.5, 2)}}
    allb = base.copy(); allb[:first] = False; everyone = liquid & (P.amt20 >= .1); everyone[:first] = False
    G = {"站上轉換價": S, "站穩3天": lift(crosses(par, keep=3)), "站穩10天": lift(crosses(par, keep=10)), "對照：所有有可轉債的股票": allb, "對照：全部股票": everyone}
    out["主要"] = {k: score(O, v, base, mid) for k, v in G.items()}; out["先到哪裡"] = {k: {"先漲一倍或先跌2成": race(P, O, v), "先漲5成或先跌2成": race(P, O, v, .5)} for k, v in list(G.items())[:3]}
    rs = np.random.RandomState(1); pick = allb & (rs.rand(T, n) < .02); out["先到哪裡"]["對照：隨便一天買有可轉債的股票"] = {"先漲一倍或先跌2成": race(P, O, pick), "先漲5成或先跌2成": race(P, O, pick, .5)}
    prem = B["cb"] / (par * 100) - 1; age = np.cumsum(full, 0); bel = pd.DataFrame(par).rolling(120, min_periods=20).min().to_numpy(); cnt = np.cumsum(ev, 0); ce = pd.to_datetime(pd.Series(end), errors="coerce"); left = np.array([[(c - d).days if c == c and c is not pd.NaT else np.nan for c in ce] for d in P.d]) if len(codes) else None
    st = lambda M: np.stack([M[:, j] if j >= 0 else np.zeros(T) for j in own], 1); up60 = st(np.nan_to_num(P.d60) > 0) > 0; ma = st(P.up) > 0; vx = st(np.nan_to_num(P.volx)); sig = st(pd.DataFrame(P.sig.astype(float)).rolling(5, min_periods=1).max().to_numpy()) > 0; r5 = st(P.A / np.r_[np.full((5, n), np.nan), P.A[:-5]] - 1); a20 = st(P.amt20); vp = st(P.pos[60] == 1) > 0; mk = P.MT[:, 0]; bull = (mk > pd.Series(mk).rolling(60).mean().to_numpy())[:, None] & np.ones_like(ev); cap = B["orig"]
    C = {"第一次站上": cnt == 1, "第二次以後": cnt >= 2, "溢價5%以下": prem < .05, "溢價5~15%": (prem >= .05) & (prem < .15), "溢價15%以上": prem >= .15, "可轉債價120以下": B["cb"] < 120, "可轉債價120以上": B["cb"] >= 120, "還沒轉換95%以上": B["bal"] >= .95, "剩50~95%": (B["bal"] >= .5) & (B["bal"] < .95), "剩不到50%": B["bal"] < .5, "掛牌半年內": age <= 120, "掛牌半年~1年半": (age > 120) & (age <= 370), "掛牌1年半以上": age > 370, "離到期1年內": left < 365, "離到期1~2年": (left >= 365) & (left < 730), "離到期2年以上": left >= 730, "60MA在上": ma, "60MA在下": ~ma, "股價在60MA上": up60, "爆量1.5倍": vx >= 1.5, "沒爆量": vx < 1.5, "近5天有飆股訊號": sig, "站上大量區": vp, "當週漲10%以上": r5 >= .1, "當週漲不到5%": r5 < .05, "半年內曾跌到8折以下": bel < .8, "半年內都在8折以上": bel >= .8, "大盤在60日線上": bull, "大盤在60日線下": ~bull, "發行5億以下": cap <= 5, "發行5~10億": (cap > 5) & (cap < 10), "發行10億以上": cap >= 10, "股票成交5億以上": a20 >= 5, "股票成交1~5億": (a20 >= 1) & (a20 < 5), "股票成交1億以下": a20 < 1}
    cv = B["conv"]; cut = np.zeros_like(ev); cut[1:] = cv[1:] < cv[:-1] * .97; C["因為轉換價調降才站上"] = cut; C["不是因為調降轉換價"] = ~cut
    big, calm, far, most = cap >= 10, vx < 1.5, left >= 365, B["bal"] >= .5
    C.update({"甲 發行10億以上＋沒爆量": big & calm, "乙 發行10億以上＋剩一半以上＋離到期1年以上": big & most & far, "丙 沒爆量＋剩一半以上＋離到期1年以上": calm & most & far, "丁 剩一半以上＋離到期1年以上": most & far, "戊 發行10億以上＋60MA在上": big & ma, "己 丁＋60MA在上": most & far & ma, "爆量3倍": vx >= 3, "量縮": vx < 1, "發行5~10億以上": cap > 5, "發行20億以上": cap > 20})
    out["條件"] = {k: score(O, lift(ev, v), base, mid) for k, v in C.items()}
    Z = ((0, .5), (.5, .7), (.7, .85), (.85, .95), (.95, 1), (1, 1.05), (1.05, 1.15), (1.15, 1.3), (1.3, 1.6), (1.6, 9)); zone = {}
    for a, b in Z: m = (parS >= a) & (parS < b) & base; m[:first] = False; zone[f"{int(a * 100)}~{int(b * 100)}"] = {"每天幾檔": round(float(m[first:].sum(1).mean()), 1), **{h: {q: (s := score(O, m, base, mid))[h].get(q) for q in ("n", "平均", "對大盤", "贏同類", "t", "前半", "後半", "漲一倍", "跌2成")} for h in HS}}
    out["位置"] = zone
    call = []
    at = {d: i for i, d in enumerate(P.ds)}
    for k, d in put.items():
        if d in at and at[d] > first + 5:
            i = at[d]; w = par[max(0, i - 60):i + 1, k]; w = w[~np.isnan(w)]; e = np.flatnonzero(ev[:i, k])
            if len(w) > 20: call.append([w[-1], np.median(w[-30:]), (w[-45:] > 1.3).mean(), (w[-45:] > 1.5).mean(), i - e[-1] if len(e) else np.nan, par[:i + 1, k][~np.isnan(par[:i + 1, k])].max()])
    if call: call = np.array(call, float); out["強制贖回"] = {"檔數": len(call), "公告時轉換價值中位": round(np.median(call[:, 0]) * 100, 1), "公告前30天中位": round(np.median(call[:, 1]) * 100, 1), "多數日子高於130的比例": round(float((call[:, 2] > .6).mean()) * 100, 1), "多數日子高於150的比例": round(float((call[:, 3] > .6).mean()) * 100, 1), "公告前不曾到200的比例": round(float((call[:, 5] < 2).mean()) * 100, 1), "站上到公告天數中位": float(np.nanmedian(call[:, 4]))}
    Tz = ((1, 1.05), (1.05, 1.1), (1.1, 1.2), (1.2, 1.35), (1.35, 1.5), (1.5, 1.75), (1.75, 2)); Y = parS; out["目標"] = {}
    def goal(M, step=10, h=250):
        c = Counter(); days_, who = [], set()
        for j in range(n):
            last_ = -99
            for i in np.flatnonzero(M[:, j]):
                if i - last_ < step or i + h >= T: continue
                last_ = i; z = Y[i + 1:i + 1 + h, j]; a, b = np.flatnonzero(z >= 2), np.flatnonzero(z < .9); a, b = a[0] if len(a) else 9999, b[0] if len(b) else 9999
                c["到"] += a < 9999; c["先到目標"] += a < b; c["先跌破"] += b < a; c["n"] += 1; who.add(j)
                if a < 9999: days_.append(int(a) + 1)
        k = c["n"]; return {"n": k, "幾檔股票": len(who), **({q: round(c[q] / k * 100, 1) for q in ("到", "先到目標", "先跌破")} if k >= 30 else {}), "花幾天": int(np.median(days_)) if len(days_) > 9 else None}
    half = np.arange(T)[:, None] < mid
    for a, b in Tz: m = (Y >= a) & (Y < b) & base; m[:first] = False; out["目標"][f"{int(a * 100)}~{int(b * 100)}"] = {**goal(m), "前半": goal(m & half).get("先到目標"), "後半": goal(m & ~half).get("先到目標")}
    m = (Y > 1) & (Y < 2) & base; m[:first] = False; out["目標"]["全部站上的"] = goal(m); out["目標"]["剛站上"] = goal(S, 1); out["目標"]["剛站上＋沒爆量"] = goal(lift(ev, calm), 1); out["目標"]["剛站上＋發行10億以上"] = goal(lift(ev, big), 1); bm = lift(full & big); out["目標"]["全部站上的＋發行10億以上"] = goal(m & bm)
    out["買可轉債"] = {"全部站上": bond(B, ev), "可轉債價115以下": bond(B, ev & (B["cb"] <= 115)), "115~130": bond(B, ev & (B["cb"] > 115) & (B["cb"] <= 130)), "130以上": bond(B, ev & (B["cb"] > 130)), "溢價10%以下": bond(B, ev & (prem < .1)), "溢價10%以上": bond(B, ev & (prem >= .1)), "60MA在上": bond(B, ev & ma), "發行10億以上": bond(B, ev & (B["orig"] >= 10)), "沒爆量": bond(B, ev & (vx < 1.5))}
    near = full & (par >= .85) & (par < 1) & (B["cb"] <= 110); e2 = near & ~np.r_[np.zeros((20, len(codes)), bool), pd.DataFrame(near.astype(float)).rolling(20, min_periods=1).max().to_numpy()[:-20] > 0] & ~np.r_[np.zeros((1, len(codes)), bool), near[:-1]]; out["買可轉債"]["還沒站上：轉換價值85~100而且110以下"] = bond(B, e2)
    lo = full & (B["cb"] <= 100) & (par < .85); e3 = lo & ~np.r_[np.zeros((1, len(codes)), bool), lo[:-1]]; out["買可轉債"]["跌破面額100"] = bond(B, e3)
    R0 = {"抱半年": dict(days=120), "抱1年": dict(days=250), "漲一倍賣，不然抱1年": dict(up=1, days=250), "漲一倍賣／跌破轉換價1成賣／最多2年": dict(up=1, par=.9, days=500), "漲5成賣／跌破轉換價1成賣／最多1年": dict(up=.5, par=.9, days=250), "跌破轉換價1成賣，不設目標": dict(par=.9), "跌破轉換價就賣，不設目標": dict(par=1.0), "最高點回落2成半賣": dict(tr=.25), "漲一倍賣／賠2成賣／最多2年": dict(up=1, sl=.2, days=500)}
    i0 = max(first + 21, 1); out["組合"] = {}; E = {"站上": S, "站上＋60MA在上": lift(ev, ma), "站上＋60MA在上＋溢價15%以下": lift(ev, ma & (prem < .15)), "站穩3天": G["站穩3天"], "站上＋發行10億以上": lift(ev, big), "站上＋沒爆量": lift(ev, calm), "站上＋剩一半以上＋離到期1年以上": lift(ev, most & far), "站上＋發行10億以上＋剩一半以上＋離到期1年以上": lift(ev, big & most & far)}
    for a, e in E.items():
        for b, r in R0.items(): out["組合"][f"{a}｜{b}"], mkt = port(P, e, parS, r, i0)
    out["組合"]["大盤含息"] = mkt + [0]; v = [1.]
    for i in range(i0 + 1, T):
        a = base[i - 1] & ~np.isnan(P.A[i]) & ~np.isnan(P.A[i - 1]); v.append(v[-1] * (1 + (np.nanmean(P.A[i][a] / P.A[i - 1][a] - 1) if a.any() else 0)))
    out["組合"]["所有有可轉債的股票平均"] = [round((v[-1] - 1) * 100, 1), chip.fall(np.array(v)), 0]
    last = lift(ev); k = np.flatnonzero((T - 1 - np.arange(T)) >= 250); out["每年成績"] = {int(y): {q: score(O, S & (yrs == y)[:, None], base, mid)[250].get(q) for q in ("n", "平均", "對大盤", "漲一倍", "跌2成")} for y in np.unique(yrs[first:])}
    return out

if __name__ == "__main__":
    import surge, update
    t0 = time.time(); R = read("cball"); names = update.stock_list(); data = update.download(list(names)); day = Counter(x.index[-1] for x in data.values()).most_common(1)[0][0]; prof, idx, sig = chip.profile({}, names), chip.indexes(day), {}
    for t, x in data.items():
        x = x[x.index <= day]; data[t] = x = x[(x.c > 0) & (x.h > 0) & (x.l > 0)].dropna()
        if len(x) >= 30: sig[t] = surge.compute(x)["d"].to_numpy()
    P = chip.Panel(names, data, idx, prof, day, sig, years=6, windows=(60,))
    adj = live.adjust(range(2018, 2028))
    try: res = run(P, R, adj)
    except Exception: import traceback; res = {"錯誤": traceback.format_exc()[-1500:]}
    res["資料天數"] = [len(R), min(R), max(R)]; res["秒"] = round(time.time() - t0); json.dump(res, open("cb_bt.json", "w"), ensure_ascii=False, indent=1, default=float); print(json.dumps({k: res.get(k) for k in ("對應", "範圍", "事件", "錯誤", "秒")}, ensure_ascii=False))
