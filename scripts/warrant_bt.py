"""策略六回測：權證突然被淨買的股票，之後有沒有比較好。只輸出統計數字（bt6.json），不含股票代號。完整版（約 3 年）。"""
import gzip, json, sys, time, warnings
from collections import Counter
from pathlib import Path

import numpy as np

import chip, surge, update, warrant

warnings.filterwarnings("ignore")
COST = chip.COST / 100
HS = (1, 3, 5, 10, 20)


def load(folder, P, names):
    """讀每天每檔權證，加總成「日期 × 股票」：認購淨買、認購成交、認售淨買、認售成交（萬元）、被淨買的權證檔數、最大一檔占比。"""
    at, col = {d: i for i, d in enumerate(P.ds)}, {c: j for j, c in enumerate(P.code)}
    look, learn, files = warrant.lookup(names), {}, sorted(Path(folder).glob("*.json.gz"))
    read = lambda f: json.loads(gzip.decompress(f.read_bytes()))
    # 近期的上市權證有官方標的代號：先學會「權證簡稱→代號」，再用在沒有代號的舊資料
    for f in files:
        if f.name[:2] == "上市":
            for x in read(f):
                if len(x[2]) == 4 and x[2].isdigit():
                    learn.setdefault(x[1][:-7].strip(), Counter())[x[2]] += 1
    learn = {k: v.most_common(1)[0][0] for k, v in learn.items()}
    find = lambda n: learn.get(n[:-7].strip()) or look(n)
    W = np.zeros((6, P.T, P.n)); have = np.zeros((P.T, 2), bool)
    q = Counter()
    for f in files:
        m, d = f.name[:2], f.name[3:13]
        if d not in at:
            continue
        i = at[d]; have[i, 0 if m == "上市" else 1] = True
        top = {}
        for code, name, und, side, net, oth, vol, amt, cnt, close in read(f):
            by = find(name)
            if und[:1] not in ("?", "") and m == "上市" and len(und) == 4:
                q["核對"] += 1; q["核對錯"] += bool(by) and by != und; q["核對空白"] += not by
            else:
                und = by
            q["列"] += 1
            j = col.get(und)
            if j is None:
                q["不是這次的股票"] += 1; q["成交額外"] += amt; q["名稱找不到"] += not und or und[0] == "?"; q["名稱找不到成交額"] += amt * (not und or und[0] == "?")
                continue
            q["成交額內"] += amt
            v = net * (amt / vol if vol else close) / 1e4
            k = 0 if side > 0 else 2
            W[k, i, j] += v; W[k + 1, i, j] += amt / 1e4
            if side > 0 and v > 0:
                W[4, i, j] += 1; top[j] = max(top.get(j, 0), v)
        for j, v in top.items():
            W[5, i, j] = max(W[5, i, j], v)
    return W, have, q


def rsum(x, w):
    c = np.cumsum(np.r_[np.zeros((1, x.shape[1])), x], 0)
    r = np.full(x.shape, np.nan); r[w - 1:] = c[w:] - c[:-w]
    return r


def feats(W, w):
    net, amt, put = rsum(W[0], w), rsum(W[1], w), rsum(W[2], w)
    a = np.abs(net); b = np.full(net.shape, np.nan)
    c = np.cumsum(np.r_[np.zeros((1, a.shape[1])), np.nan_to_num(a)], 0)
    b[w + 19:] = (c[w + 19:-1] - c[w - 1:-21]) / 20
    b = np.maximum(50, b)
    return net, amt, put, net / b, np.where(amt > 0, net / np.maximum(amt, 1e-9), 0)


class Judge:
    """每天扣掉「同一天所有有權證的股票」平均，再把每天平均起來算，避免同一天很多檔一起漲被重複計算。"""

    def __init__(self, P, elig, ok):
        self.P, self.elig, self.ok = P, elig & ok[:, None], ok
        self.F = {h: P.forward(h) for h in HS}
        self.B = {h: np.array([np.nanmean(f[i][self.elig[i]]) if self.elig[i].any() else np.nan for i in range(P.T)]) for h, f in self.F.items()}
        idx = np.flatnonzero(ok)
        self.mid = idx[len(idx) // 2] if len(idx) else 0
        self.days = len(idx)

    def one(self, sel, h):
        f = self.F[h]; s = sel & self.elig & ~np.isnan(f)
        n = int(s.sum())
        if n < 30:
            return {"n": n}
        d = np.flatnonzero(s.any(1)); e = np.array([f[i][s[i]].mean() - self.B[h][i] for i in d])
        late = d >= self.mid
        x = f[s]
        # 重疊天數用 Newey-West 修正
        L = h; z = np.zeros(self.P.T); z[d] = e - e.mean(); g = (z * z).sum() + 2 * sum((1 - k / (L + 1)) * (z[k:] * z[:-k]).sum() for k in range(1, L + 1))
        t = e.mean() / max(1e-12, np.sqrt(max(g, 1e-18)) / len(e))
        r = lambda v: round(float(v) * 100, 2) if len(d) else None
        return {"n": n, "天": len(d), "對大盤": r(x.mean() - COST), "勝率": round(float((x > COST).mean()) * 100, 1), "中位": r(np.median(x) - COST), "贏同類": r(e.mean()), "t": round(float(t), 2),
                "前半": r(e[~late].mean()) if (~late).any() else None, "後半": r(e[late].mean()) if late.any() else None}

    def all(self, sel, hs=HS):
        return {h: self.one(sel, h) for h in hs}


def hold(ent, h):
    """進榜後抱 h 天；抱的期間又進榜就重算。"""
    on, left = np.zeros(ent.shape, int), np.zeros(ent.shape[1], int)
    for i in range(len(ent)):
        left = np.where(ent[i], h, np.maximum(left - 1, 0)); on[i] = np.where(left > 0, h + 1 - left, 0)
    return on


def run(P, W, have):
    ok = have.all(1)
    span = np.flatnonzero(ok)
    full = ok.copy()
    c = np.cumsum(np.r_[0, ok]); full[:] = False; full[25:] = (c[26:] - c[:-26][:len(c) - 26]) >= 26
    amt20 = rsum(W[1], 20) / 20
    liquid = P.traded & (P.amt20 >= .5)
    elig = liquid & (amt20 > 20)                     # 有權證而且平常有在成交
    J, res = Judge(P, elig, full), {}
    res["範圍"] = {"有資料天數": int(ok.sum()), "可用天數": J.days, "從": P.ds[np.flatnonzero(full)[0]], "到": P.ds[span[-1]], "中間": P.ds[J.mid], "每天可比股票": round(float(elig[full].sum(1).mean()), 1)}
    res["同類平均"] = {h: round(float(np.nanmean(J.B[h][full]) * 100), 2) for h in HS}
    own5 = np.full((P.T, P.n), np.nan); own5[5:] = P.A[5:] / P.A[:-5] - 1
    own1 = np.full((P.T, P.n), np.nan); own1[1:] = P.A[1:] / P.A[:-1] - 1
    fe = {w: feats(W, w) for w in (1, 3, 5)}
    res["門檻"] = {}
    for w in (1, 3, 5):
        net, amt, put, x, r = fe[w]
        for n in (300, 500, 1000, 3000):
            for k in (0, 3, 5, 10):
                res["門檻"][f"{w}天 {n}萬 {k}倍"] = J.all((net >= n) & (x >= k), (1, 5, 10, 20))
    net, amt, put, x, r = fe[1]
    hot = (net >= 500) & (x >= 3)
    res["當天表現"] = {k: round(float(np.nanmean(v[hot & J.elig]) * 100), 2) for k, v in (("爆買那天漲跌", own1), ("爆買前含當天5天漲跌", own5))}
    res["當天表現"]["全部股票那天"] = round(float(np.nanmean(own1[J.elig]) * 100), 2)
    res["每天檔數"] = {f"{n}萬3倍": round(float(((net >= n) & (x >= 3) & J.elig)[full].sum(1).mean()), 1) for n in (300, 500, 1000)}
    G = {"股價5天漲不到3%": own5 < .03, "股價5天漲3~10%": (own5 >= .03) & (own5 < .10), "股價5天漲10%以上": own5 >= .10, "股價5天是跌的": own5 < 0,
         "淨買占成交30%以上": r >= .3, "淨買占成交不到30%": r < .3, "60MA在上": P.up, "60MA在下": ~P.up, "站上大量區": P.pos[60] == 1, "沒站上大量區": P.pos[60] < 1,
         "認售也大買": put >= net * .3, "認售沒有": put < net * .3, "集中在一檔權證": W[5] >= net * .7, "分散買很多檔": W[4] >= 8, "近5天有飆股訊號": chip.roll(P.sig.astype(float), 5, "max") > 0,
         "成交5億以下": P.amt20 < 5, "成交5億以上": P.amt20 >= 5, "上市": np.broadcast_to(P.mk == 0, hot.shape), "上櫃": np.broadcast_to(P.mk == 1, hot.shape)}
    res["分組"] = {k: J.all(hot & g, (1, 5, 10, 20)) for k, g in G.items()}
    res["不看權證只看同條件"] = {k: J.all(g, (5, 10, 20)) for k, g in G.items() if k in ("60MA在上", "站上大量區", "股價5天漲3~10%", "股價5天漲10%以上", "股價5天漲不到3%", "近5天有飆股訊號")}
    # 狀態：和網頁同一規則
    T = P.T; st = np.zeros((T, P.n), int); H = (net >= 300) & (x >= 3)
    for i in range(30, T):
        last = np.full(P.n, -1)
        for j in range(9, -1, -1): last = np.where(H[i - j], j, last)
        B = np.zeros(P.n); c = np.zeros(P.n, int); S = np.zeros(P.n)
        for j in range(0, 14):
            a = (last >= 0) & (j >= last) & (j < last + 5) & H[i - j]; B += np.where(a, W[0][i - j], 0); c += a
            S += np.where((last > 0) & (j < last), W[0][i - j], 0)
        st[i] = np.where(last < 0, 0, np.where((S <= -.3 * B) | (x[i] <= -3), 3, np.where(last > 4, 0, np.where(c > 1, 2, 1))))
    res["狀態"] = {t: J.all(st == k, (1, 5, 10, 20)) for k, t in ((1, "剛爆買"), (2, "連續買"), (3, "退潮"))}
    res["大量淨賣"] = J.all((net <= -500) & (x <= -3), (1, 5, 10, 20))
    # 每天依淨買倍數、淨買占股票成交金額 分十組
    sh = net / np.maximum(P.amt20 * 1e4, 1)
    for nm, v in (("依倍數分十組", x), ("依占股票成交分十組", sh)):
        u = np.where(J.elig, v, np.nan); rk = np.argsort(np.argsort(np.where(np.isnan(u), np.inf, u), 1), 1); cnt = (~np.isnan(u)).sum(1, keepdims=True)
        g = np.where(np.isnan(u), -1, np.minimum(9, rk * 10 // np.maximum(cnt, 1)))
        res[nm] = [[J.one(g == k, h).get("贏同類") for h in (1, 5, 10, 20)] for k in range(10)]
    # 組合淨值
    i0 = int(np.flatnonzero(full)[0]); res["組合"] = {}
    P2 = P
    rules = {"500萬3倍": hot, "500萬3倍＋漲不到10%": hot & (own5 < .1), "1000萬3倍": (net >= 1000) & (x >= 3), "500萬3倍＋60MA在上": hot & P.up, "500萬3倍＋60MA＋大量區": hot & P.up & (P.pos[60] == 1), "連續買": st == 2,
             "500萬3倍＋飆股訊號": hot & G["近5天有飆股訊號"], "500萬3倍＋5億以上": hot & (P.amt20 >= 5), "500萬3倍＋飆股訊號＋5億以上": hot & G["近5天有飆股訊號"] & (P.amt20 >= 5), "只有飆股訊號（沒爆買）": (P.sig > 0) & ~hot, "只有飆股訊號＋5億以上": (P.sig > 0) & ~hot & (P.amt20 >= 5)}
    res["加條件"] = {k: J.all(rules[k], (1, 5, 10, 20)) for k in list(rules)[-5:]}
    for t, e in rules.items():
        for h in (5, 10, 20):
            v, m = chip.curve(P2, np.where(ok[:, None], hold(e & J.elig, h), 0), i0)
            res["組合"][f"{t}，抱{h}天"] = [round((v[-1] - 1) * 100, 1), chip.fall(v), round(float((hold(e & J.elig, h)[i0:] > 0).sum(1).mean()), 1)]
    v = [1.]
    for i in range(i0 + 1, P.T):
        a = J.elig[i - 1] & ~np.isnan(P.A[i]) & ~np.isnan(P.A[i - 1]); v.append(v[-1] * (1 + np.nanmean(P.A[i][a] / P.A[i - 1][a] - 1) if a.any() else 1))
    res["組合"]["大盤含息"] = [round((m[-1] - 1) * 100, 1), chip.fall(m), 0]; res["組合"]["所有有權證的股票平均"] = [round((v[-1] - 1) * 100, 1), chip.fall(np.array(v)), 0]
    return res


if __name__ == "__main__":
    t0 = time.time(); names = update.stock_list(); data = update.download(list(names))
    day = Counter(x.index[-1] for x in data.values()).most_common(1)[0][0]
    prof, idx, sig = chip.profile({}, names), chip.indexes(day), {}
    for t, x in data.items():
        x = x[x.index <= day]; data[t] = x = x[(x.c > 0) & (x.h > 0) & (x.l > 0)].dropna()
        if len(x) >= 30: sig[t] = surge.compute(x)["d"].to_numpy()
    P = chip.Panel(names, data, idx, prof, day, sig, years=3.1, windows=(60,))
    W, have, q = load("hist", P, {v[0]: v[1] for v in names.values()})
    res = {"對應": {k: round(v) for k, v in q.items()}, "天數": {"上市": int(have[:, 0].sum()), "上櫃": int(have[:, 1].sum())}, "含息": P.tr}
    try:
        res.update(run(P, W, have))
    except Exception as e:
        import traceback; res["錯誤"] = traceback.format_exc()[-600:]
    res["秒"] = round(time.time() - t0)
    json.dump(res, open("bt6.json", "w"), ensure_ascii=False, indent=1, default=float)
    print(json.dumps({k: res[k] for k in ("對應", "天數", "秒") if k in res}, ensure_ascii=False), res.get("錯誤", ""))
