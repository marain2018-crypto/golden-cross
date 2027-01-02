"""月KD、周KD 黃金交叉回測：買進後有沒有比較好、要不要加 MACD、什麼時候賣。只輸出統計（kd_bt.json），不含代號。"""
import inspect, json, sys, time, warnings
from collections import Counter
import numpy as np, pandas as pd
import chip, surge, update, warrant_bt as wb
warnings.filterwarnings("ignore"); wb.HS = HS = (5, 20, 60, 120); COST = chip.COST / 100; YEARS = 10


def bars(x, per):
    """每天看到的「當期還沒結束」的 KD 與 MACD。per＝每天屬於哪一週或哪一月（遞增整數）。回傳都對齊每一天。"""
    h, l, c = (x[k].to_numpy(float) for k in "hlc"); b = np.r_[0, np.cumsum(np.diff(per) != 0)]; n = b[-1] + 1; first = np.r_[True, np.diff(b) != 0]; last = np.r_[np.diff(b) != 0, True]
    s = pd.Series(h).groupby(b); H = s.max().to_numpy(); ch = s.cummax().to_numpy(); s = pd.Series(l).groupby(b); L = s.min().to_numpy(); cl = s.cummin().to_numpy(); C = c[last]
    K, D, E1, E2, S = (np.full(n, np.nan) for _ in range(5)); pk = pd_ = 50.
    for i in range(n):
        if i >= 8:
            a, z = L[i - 8:i + 1].min(), H[i - 8:i + 1].max(); r = (C[i] - a) / (z - a) * 100 if z > a else pk; pk = pk * 2 / 3 + r / 3; pd_ = pd_ * 2 / 3 + pk / 3; K[i], D[i] = pk, pd_
        E1[i] = C[i] if i == 0 else E1[i - 1] * 11 / 13 + C[i] * 2 / 13; E2[i] = C[i] if i == 0 else E2[i - 1] * 25 / 27 + C[i] * 2 / 27; S[i] = E1[i] - E2[i] if i == 0 else S[i - 1] * .8 + (E1[i] - E2[i]) * .2
    pH, pL = (getattr(pd.Series(v).rolling(8), f)().shift(1).to_numpy() for v, f in ((H, "max"), (L, "min"))); prev = lambda v: np.r_[np.nan, v[:-1]][b]
    hi, lo = np.maximum(pH[b], ch), np.minimum(pL[b], cl); k0, d0 = np.where(b == 8, 50., prev(K)), np.where(b == 8, 50., prev(D))
    with np.errstate(all="ignore"): r = np.where(hi > lo, (c - lo) / (hi - lo) * 100, k0)
    k = k0 * 2 / 3 + r / 3; d = d0 * 2 / 3 + k / 3; e1, e2 = prev(E1) * 11 / 13 + c * 2 / 13, prev(E2) * 25 / 27 + c * 2 / 27; dif = np.where(b == 0, 0, e1 - e2); dea = np.where(b == 0, 0, prev(S) * .8 + dif * .2); osc = dif - dea; posc = prev(E1 - E2 - S)
    warm = b < 34; osc, posc, dif = (np.where(warm, np.nan, v) for v in (osc, posc, dif))
    up = (k > d) & (k0 <= d0) & (b > 8)                                            # 當期看到黃金交叉
    cu, cd_ = (K > D) & (np.r_[np.nan, K[:-1]] <= np.r_[np.nan, D[:-1]]) & (np.arange(n) > 8), (K < D) & (np.r_[np.nan, K[:-1]] >= np.r_[np.nan, D[:-1]])
    ago = np.full(n, 999); q = 999
    for i in range(n): q = 0 if cu[i] else min(q + 1, 999); ago[i] = q if K[i] > D[i] else 999
    day1 = up & (pd.Series(up.astype(int)).groupby(b).cumsum().to_numpy() == 1)      # 當期第一天看到
    return dict(k=k, d=d, k0=k0, d0=d0, up=up, end=last, x=cu[b] & last, dead=cd_[b] & last, ago=np.where(k > d, np.where(k0 <= d0, 0, prev(ago.astype(float)) + 1), 999), day1=day1, kept=(K > D)[b], osc=osc, posc=posc, dif=dif, mx=(osc > 0) & (posc <= 0) & last)


def selftest():
    import indicators as ind
    g = np.random.default_rng(1); t = pd.bdate_range("2018-01-01", periods=900); c = 50 * np.exp(np.cumsum(g.normal(0, .02, 900))); x = pd.DataFrame({"o": c, "h": c * 1.01, "l": c * .99, "c": c, "v": 1}, index=t)
    for rule, per in (("W-FRI", x.index.to_period("W-FRI").asi8), ("ME", x.index.to_period("M").asi8)):
        B = bars(x, per)
        for m in (900, 877, 640, 333):                                            # 每天的「未結束」KD 要和網站同一天算出來的一樣
            k, d = ind.kd(ind.resample(x.iloc[:m], rule)); assert abs(k[-1] - B["k"][m - 1]) < 1e-9 and abs(d[-1] - B["d"][m - 1]) < 1e-9, (rule, m)
        y = ind.resample(x.iloc[:640], rule); dif = y.c.ewm(span=12, adjust=False).mean() - y.c.ewm(span=26, adjust=False).mean(); o = (dif - dif.ewm(span=9, adjust=False).mean()).iloc[-1]; v = B["osc"][639]; assert np.isnan(v) or abs(o - v) < 1e-9, (o, v)
    print("KD、MACD 自我檢查通過")


def keep(ent, out):
    """進場後一直抱到出場訊號。"""
    on, s = np.zeros(ent.shape, int), np.zeros(ent.shape[1], bool)
    for i in range(len(ent)): s = (s | ent[i]) & ~out[i]; on[i] = s
    return on


def stop(ent, out, P, pct):
    """同上，另外跌破買進價 pct 就賣。"""
    on, s, buy = np.zeros(ent.shape, int), np.zeros(P.n, bool), np.full(P.n, np.nan)
    for i in range(len(ent)):
        if i: new = (on[i - 1] > 0) & np.isnan(buy); buy = np.where(new, np.where(np.isnan(P.OA[i]), P.A[i], P.OA[i]), buy)
        with np.errstate(all="ignore"): hit = P.A[i] < buy * (1 - pct)
        s = (s | ent[i]) & ~out[i] & ~hit; on[i] = s; buy = np.where(s, buy, np.nan)
    return on


def trades(P, on, i0):
    a = np.r_[np.zeros((1, P.n), int), (on > 0).astype(int), np.zeros((1, P.n), int)]; d = np.diff(a, axis=0); R, N = [], []; px = np.where(np.isnan(P.OA), P.A, P.OA)
    for j in range(P.n):
        for s, e in zip(np.flatnonzero(d[:, j] == 1), np.flatnonzero(d[:, j] == -1)):
            if s < i0 or s + 1 >= P.T or P.locked[s + 1, j]: continue
            e = min(e + 1, P.T - 1); R.append(px[e, j] / px[s + 1, j] - 1 - COST); N.append(e - s - 1)
    r = np.array(R); N = np.array(N)[~np.isnan(r)]; r = r[~np.isnan(r)]; w, l = r[r > 0], r[r <= 0]; q = lambda v: round(float(v) * 100, 1)
    return dict(次數=len(r), 勝率=q((r > 0).mean()), 平均=q(r.mean()), 中位=q(np.median(r)), 賺平均=q(w.mean()), 賠平均=q(l.mean()), 抱幾天=round(float(N.mean())), 漲50以上=q((r >= .5).mean()), 跌20以上=q((r <= -.2).mean())) if len(r) > 30 else dict(次數=len(r))


if __name__ == "__main__":
    selftest()
    if "test" in sys.argv: sys.exit()
    exec(inspect.getsource(update.download).replace('"7y"', f'"{YEARS + 4}y"'), update.__dict__)
    names = update.stock_list(); data = update.download(list(names)); day = Counter(x.index[-1] for x in data.values()).most_common(1)[0][0]; prof, idx, sig = chip.profile({}, names), chip.indexes(day, YEARS + 2.5), {}
    for t, x in data.items():
        x = x[~x.index.duplicated(keep="last")]; x = x[x.index <= day]; data[t] = x = x[(x.c > 0) & (x.h > 0) & (x.l > 0)].dropna()
        if len(x) >= 30: sig[t] = surge.compute(x)["d"].to_numpy()
    P = chip.Panel(names, data, idx, prof, day, sig, years=YEARS, windows=()); T, n = P.T, P.n; tick = {names[t][0]: t for t in names}; print("表格", T, n, P.ds[0], P.ds[-1], flush=True)
    KS = ("k", "d", "k0", "d0", "up", "end", "x", "dead", "ago", "day1", "kept", "osc", "posc", "dif", "mx"); W, M = ({k: np.full((T, n), np.nan) for k in KS} for _ in range(2)); DO = np.full((T, n), np.nan); DD = DO.copy()
    for j, c in enumerate(P.code):
        x = data[tick[c]]
        if len(x) < 60: continue
        i = P.d.get_indexer(x.index); g = i >= 0
        for Z, per in ((W, x.index.to_period("W-FRI").asi8), (M, x.index.to_period("M").asi8)):
            B = bars(x, per)
            for k in KS: Z[k][i[g], j] = B[k][g].astype(float)
        dif = x.c.ewm(span=12, adjust=False).mean() - x.c.ewm(span=26, adjust=False).mean(); DD[i[g], j] = dif.to_numpy()[g]; DO[i[g], j] = (dif - dif.ewm(span=9, adjust=False).mean()).to_numpy()[g]
    b = lambda v: np.nan_to_num(v) > 0; ok = np.zeros(T, bool); ok[250:] = True; i0 = 250
    elig = P.traded & (P.amt20 >= .5) & ~np.isnan(M["k"]) & ~np.isnan(P.ma_s); J = wb.Judge(P, elig, ok)
    with np.errstate(all="ignore"):
        wx, mx, wl, ml = b(W["x"]) & elig, b(M["x"]) & elig, b(W["day1"]) & elig, b(M["day1"]) & elig; mb = M["k"] > M["d"]; wbull = W["k"] > W["d"]; fresh = (M["ago"] <= 2) | b(M["up"]); mup = M["k"] > M["k0"]
        twii = pd.Series(P.MC[:, 0]); bull = (twii > twii.rolling(240, min_periods=200).mean()).to_numpy()[:, None] & np.ones((1, n), bool)
        out = {"範圍": {"從": P.ds[i0], "到": P.ds[-1], "中間": P.ds[J.mid], "天": J.days, "股票": n, "每天可比": round(float(J.elig[ok].sum(1).mean()))}}
        v = lambda a, q: round(float(a[q].mean()) * 100, 1)
        out["提早看到會不會消失"] = {"周KD": {"次數": int(wl[ok].sum()), "到週末還在": v(b(W["kept"]), wl & ok[:, None])}, "月KD": {"次數": int(ml[ok].sum()), "到月底還在": v(b(M["kept"]), ml & ok[:, None])}}
        base = wx & mb
        S = {"周交叉": wx, "月交叉（月底確認）": mx, "月交叉（月中一看到就買）": ml, "周交叉（週中一看到就買）": wl, "月多頭＋周交叉": base, "月空頭＋周交叉": wx & ~mb, "月剛交叉3個月內＋周交叉": wx & fresh, "月多頭但交叉超過3個月＋周交叉": base & ~fresh, "同一個月兩個都交叉": wx & b(M["up"]), "月交叉＋周也多頭": mx & wbull, "月交叉但周空頭": mx & ~wbull,
             "月多頭＋周交叉在30以下": base & (W["k"] < 30), "月多頭＋周交叉在30～50": base & (W["k"] >= 30) & (W["k"] < 50), "月多頭＋周交叉在50～80": base & (W["k"] >= 50) & (W["k"] < 80), "月多頭＋周交叉在80以上": base & (W["k"] >= 80),
             "月K在30以下": base & (M["k"] < 30), "月K在30～50": base & (M["k"] >= 30) & (M["k"] < 50), "月K在50～80": base & (M["k"] >= 50) & (M["k"] < 80), "月K在80以上": base & (M["k"] >= 80), "月交叉在30以下": mx & (M["k"] < 30), "月交叉在30～50": mx & (M["k"] >= 30) & (M["k"] < 50), "月交叉在50以上": mx & (M["k"] >= 50)}
        px60 = P.A > pd.DataFrame(P.A).rolling(60).mean().to_numpy(); s5 = chip.roll(P.sig.astype(float), 5, "max") > 0
        F = {"日MACD柱>0": DO > 0, "日MACD線>0": DD > 0, "周MACD柱>0": W["osc"] > 0, "周MACD線>0": W["dif"] > 0, "周MACD柱變大": W["osc"] > W["posc"], "月MACD柱>0": M["osc"] > 0, "60MA在240MA上": P.up, "股價在60MA上": px60, "量放大1.5倍": P.volx >= 1.5, "近5天策略二": s5, "大盤在240MA上": bull, "成交3億以上": P.amt20 >= 3}
        out["訊號"] = {k: J.all(s, HS) for k, s in S.items()}; print("訊號完成", flush=True)
        out["月多頭＋周交叉，再加"] = {k: {"有": J.all(base & f, HS), "沒有": J.all(base & ~f, HS)} for k, f in F.items()}
        out["月交叉，再加"] = {k: {"有": J.all(mx & f, HS), "沒有": J.all(mx & ~f, HS)} for k, f in F.items()}
        out["只看MACD"] = {"周MACD黃金交叉": J.all(b(W["mx"]), HS), "月MACD黃金交叉": J.all(b(M["mx"]), HS), "月多頭＋周MACD交叉": J.all(b(W["mx"]) & mb, HS)}
        wd, md = b(W["dead"]), b(M["dead"]); both = base & P.up; rs = {"周交叉": wx, "月交叉": mx, "月多頭＋周交叉": base, "月剛交叉＋周交叉": wx & fresh, "月多頭＋周交叉＋周MACD柱>0": base & F["周MACD柱>0"], "月多頭＋周交叉＋日MACD柱>0": base & F["日MACD柱>0"], "月多頭＋周交叉＋周MACD線>0": base & F["周MACD線>0"], "月多頭＋周交叉＋60MA在上": both, "月多頭＋周交叉＋60MA在上＋周MACD柱>0": both & F["周MACD柱>0"], "月多頭＋周交叉＋大盤多頭": base & bull, "月多頭＋周交叉＋近5天策略二": base & s5}
    out["組合"], yr = {}, np.array([int(d[:4]) for d in P.ds]); yl = sorted(set(yr[i0:])); year = lambda v: {str(y): round(float(v[np.flatnonzero(yr[i0:] == y)[-1]] / v[max(0, np.flatnonzero(yr[i0:] == y)[0] - 1)] - 1) * 100, 1) for y in yl}
    for a, e in rs.items():
        for z, on in (("周死亡交叉賣", keep(e, wd)), ("月死亡交叉賣", keep(e, md)), ("抱20天", wb.hold(e, 20)), ("抱60天", wb.hold(e, 60))):
            on[:i0] = 0; c, m = chip.curve(P, on, i0); out["組合"][f"{a}｜{z}"] = {"總報酬": round((c[-1] - 1) * 100), "最大跌幅": chip.fall(c), "平均持股": round(float((on[i0:] > 0).sum(1).mean())), "每年": year(c), **trades(P, on, i0)}
        print(a, out["組合"][f"{a}｜月死亡交叉賣"], flush=True)
    for p in (.1, .15, .2): on = stop(base, md, P, p); on[:i0] = 0; c, m = chip.curve(P, on, i0); out["組合"][f"月多頭＋周交叉｜月死亡交叉賣，停損{int(p * 100)}%"] = {"總報酬": round((c[-1] - 1) * 100), "最大跌幅": chip.fall(c), **trades(P, on, i0)}
    al = [1.]; lq = P.traded & (P.amt20 >= .5)
    for i in range(i0 + 1, T):
        r = P.A[i][lq[i - 1]] / P.A[i - 1][lq[i - 1]] - 1; al.append(al[-1] * (1 + np.nanmean(r)))
    al = np.array(al); out["組合"]["大盤含息"] = {"總報酬": round((m[-1] - 1) * 100), "最大跌幅": chip.fall(m), "每年": year(m)}; out["組合"]["全部股票平均"] = {"總報酬": round((al[-1] - 1) * 100), "最大跌幅": chip.fall(al), "每年": year(al)}
    # 一般人只能買 10 檔：同一套規則隨機挑，看運氣差多少
    g = np.random.default_rng(7); out["最多10檔，隨機挑"] = {}
    for a, e, x in (("月多頭＋周交叉｜月死亡交叉賣", base, md), ("月多頭＋周交叉｜周死亡交叉賣", base, wd), ("月多頭＋周交叉＋60MA在上｜月死亡交叉賣", both, md)):
        R = []
        for _ in range(60):
            on, s = np.zeros((T, n), int), np.zeros(n, bool)
            for i in range(i0, T):
                s &= ~x[i]; q = np.flatnonzero(e[i] & ~s & ~x[i]); k = 10 - int(s.sum())
                if k > 0 and len(q): s[g.permutation(q)[:k]] = True
                on[i] = s
            R.append(chip.curve(P, on, i0)[0][-1] - 1)
        out["最多10檔，隨機挑"][a] = [round(float(z) * 100) for z in np.percentile(R, (10, 50, 90))] + [round(float((np.array(R) > m[-1] - 1).mean()) * 100)]
    # ---------- 第二輪：月KD 要確認多久、每個條件各自有沒有貢獻、怎麼賣 ----------
    Z = out["第二輪"] = {}
    with np.errstate(all="ignore"):
        we = b(W["end"]) & elig; age = np.where(mb, np.nan_to_num(M["ago"], nan=999), 999); conf = mb & (M["k0"] > M["d0"]); U = P.up; z = W["dif"] > 0; hz = M["osc"] > 0
        Z["月多頭多久了"] = {k: J.all(wx & v, HS) for k, v in {"這個月才交叉（還沒確認）": mb & ~conf, "上個月底已確認": conf, "確認滿1個月": conf & (age == 1), "2～3個月": conf & (age >= 2) & (age <= 3), "4～6個月": conf & (age >= 4) & (age <= 6), "7～12個月": conf & (age >= 7) & (age <= 12), "超過12個月": conf & (age > 12) & (age < 999)}.items()}
        Z["每個條件的貢獻（每週最後一天）"] = {k: J.all(we & v, HS) for k, v in {"什麼都不看，只要60MA在上": U, "只要月KD確認多頭": conf, "60MA在上＋月KD多頭": U & conf, "60MA在上＋月KD空頭": U & ~mb, "60MA在上＋月KD多頭＋本週周KD交叉": U & conf & b(W["x"]), "60MA在上＋月KD多頭＋周KD多頭但沒交叉": U & conf & wbull & ~b(W["x"]), "60MA在上＋月KD多頭＋周KD空頭": U & conf & ~wbull, "60MA在上＋月KD空頭＋本週周KD交叉": U & ~mb & b(W["x"]), "60MA在下＋月KD多頭＋本週周KD交叉": ~U & conf & b(W["x"])}.items()}
        core = wx & conf & U
        Z["核心再加"] = {k: {"有": J.all(core & f, HS), "沒有": J.all(core & ~f, HS)} for k, f in {**{k: F[k] for k in ("日MACD柱>0", "日MACD線>0", "周MACD柱>0", "周MACD線>0", "周MACD柱變大", "月MACD柱>0", "股價在60MA上", "量放大1.5倍", "近5天策略二", "大盤在240MA上", "成交3億以上")}, "月K50以上": M["k"] >= 50, "月K80以上": M["k"] >= 80, "周K80以上": W["k"] >= 80, "周K50以下": W["k"] < 50, "離60MA超過20%": P.d60 > .2}.items()}
        sets = {"核心": core, "核心＋周MACD線>0": core & z, "核心＋月MACD柱>0": core & hz, "核心＋月K50以上": core & (M["k"] >= 50), "核心（不看60MA）": wx & conf, "核心（不看60MA）＋周MACD線>0": wx & conf & z}
        ma60 = pd.DataFrame(P.A).rolling(60).mean().to_numpy(); under = P.A < ma60; gone = ~U & ~np.isnan(P.ma_s)
    Z["組合"] = {}
    for a, e in sets.items():
        for q, on in (("周死亡交叉賣", keep(e, wd)), ("月死亡交叉賣", keep(e, md)), ("抱60天", wb.hold(e, 60)), ("抱120天", wb.hold(e, 120)), ("跌破60MA賣", keep(e, under)), ("60MA跌破240MA賣", keep(e, gone)), ("月死亡交叉賣，停損10%", stop(e, md, P, .1)), ("月死亡交叉賣，停損20%", stop(e, md, P, .2))):
            on[:i0] = 0; c, m = chip.curve(P, on, i0); Z["組合"][f"{a}｜{q}"] = {"總報酬": round((c[-1] - 1) * 100), "最大跌幅": chip.fall(c), "平均持股": round(float((on[i0:] > 0).sum(1).mean())), "最後持股": int((on[-1] > 0).sum()), "每年": year(c), **trades(P, on, i0)}
    fri = b(W["end"]).any(1); Z["每週新訊號"] = {k: {"平均": round(float(e[i0:][fri[i0:]].sum(1).mean()), 1), "中位": float(np.median(e[i0:][fri[i0:]].sum(1))), "最近8週": [int(x) for x in e[fri].sum(1)[-8:]]} for k, e in sets.items()}
    Z["最多10檔，隨機挑"] = {}
    for a, e, x in (("核心｜月死亡交叉賣", core, md), ("核心｜周死亡交叉賣", core, wd), ("核心（不看60MA）｜月死亡交叉賣", wx & conf, md), ("隨便買（60MA在上）｜月死亡交叉賣", we & U, md), ("隨便買（全部）｜月死亡交叉賣", we, md)):
        R, D_ = [], []
        for _ in range(60):
            on, s = np.zeros((T, n), int), np.zeros(n, bool)
            for i in range(i0, T):
                s &= ~x[i]; q = np.flatnonzero(e[i] & ~s & ~x[i]); k = 10 - int(s.sum())
                if k > 0 and len(q): s[g.permutation(q)[:k]] = True
                on[i] = s
            c = chip.curve(P, on, i0)[0]; R.append(c[-1] - 1); D_.append(chip.fall(c))
        Z["最多10檔，隨機挑"][a] = {"總報酬（差10%、中間、好10%）": [round(float(v) * 100) for v in np.percentile(R, (10, 50, 90))], "贏大盤的比例": round(float((np.array(R) > m[-1] - 1).mean()) * 100), "最大跌幅中位": round(float(np.median(D_)), 1)}
    # ---------- 第三輪：網頁上每一種選項組合各自的成績 ----------
    Q = out["選項"] = {}; RL = {"建議": core, "同時交叉": wx & b(M["up"]), "只看周KD": wx}
    def ret(on):
        a = np.r_[np.zeros((1, n), int), (on > 0).astype(int), np.zeros((1, n), int)]; d = np.diff(a, axis=0); px = np.where(np.isnan(P.OA), P.A, P.OA); R = []
        for j in range(n):
            for s_, e_ in zip(np.flatnonzero(d[:, j] == 1), np.flatnonzero(d[:, j] == -1)):
                if s_ >= i0 and s_ + 1 < T and not P.locked[s_ + 1, j]: R.append(px[min(e_ + 1, T - 1), j] / px[s_ + 1, j] - 1 - COST)
        r = np.array(R); return r[~np.isnan(r)]
    for a, e in RL.items():
        for mm in (0, 1):
            for st in (0, 1):
                ent = e & hz if mm else e; on = stop(ent, md, P, .1) if st else keep(ent, md); on[:i0] = 0; c, m = chip.curve(P, on, i0); r = ret(on)
                Q[f"{a}|{mm}|{st}"] = {"總報酬": round((c[-1] - 1) * 100), "最大跌幅": chip.fall(c), "平均持股": round(float((on[i0:] > 0).sum(1).mean())), "每年": year(c), **trades(P, on, i0), "分布": [int(x) for x in np.histogram(r, [-9, -.3, -.2, -.1, 0, .1, .2, .5, 1, 99])[0]], "二十天": J.one(ent, 20).get("贏同類"), "六十天": J.one(ent, 60).get("贏同類"), "每週": round(float(ent[i0:][fri[i0:]].sum(1).mean()), 1), "曲線": [round(float(v), 3) for v in c[::21]]}
    out["選項"]["大盤曲線"] = [round(float(v), 3) for v in m[::21]]; out["選項"]["日期"] = P.ds[i0:][::21]
    json.dump(out, open("kd_bt.json", "w"), ensure_ascii=False, indent=1, default=float); print("完成", out["範圍"])
