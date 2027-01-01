"""策略五第二輪回測：族群輪動有沒有預測力、少進出、不追高、看大盤位置。只輸出統計數字到 bt2.json。"""
import json, time
from collections import Counter

import numpy as np
import pandas as pd

import chip, surge, update
from indicators import SLOW

t0 = time.time()
names = update.stock_list()
data = update.download(list(names))
day = Counter(x.index[-1] for x in data.values()).most_common(1)[0][0]
prof, idx, sig = chip.profile({}, names), chip.indexes(day), {}
for t, x in data.items():
    x = x[x.index <= day]
    data[t] = x = x[(x.c > 0) & (x.h > 0) & (x.l > 0)].dropna()
    if len(x) >= 30:
        sig[t] = surge.compute(x)["d"].to_numpy()
P = chip.Panel(names, data, idx, prof, day, sig, years=6, windows=(60,))
i0, late = SLOW + 1, np.zeros(P.T, bool)
late[-245:] = True
days = np.zeros(P.T, bool); days[i0:] = True
early = days & ~late
cost = chip.COST / 100
roll = chip.roll
liquid = P.traded & (P.amt20 >= .5)
ret1 = np.r_[np.full((1, P.n), np.nan), P.A[1:] / P.A[:-1] - 1]
FW = {h: P.forward(h) for h in (5, 10, 20, 40, 60)}
ma60 = roll(P.A, 60)
d60 = P.A / ma60 - 1
mup = (P.MC[:, 0] > roll(P.MC, 60)[:, 0])
ms20 = (P.MC[:, 0] > roll(P.MC, 20)[:, 0])


def st(x):
    """平均、勝率、次數，另外用每天平均再平均，避免同一天擠在一起。"""
    k = ~np.isnan(x)
    if k.sum() < 30:
        return [int(k.sum()), None, None, None]
    dm = np.array([np.nanmean(r[q]) for r, q in zip(x, k) if q.any()])
    return [int(k.sum()), round(float(x[k].mean()) * 100, 2), round(float((x[k] > 0).mean()) * 100, 1), round(float(dm.mean()) * 100, 2)]


mask = lambda f, m: np.where(m, f, np.nan)
res = {"day": str(day.date()), "base": {h: [st(mask(f, liquid & z[:, None])) for z in (early, late)] for h, f in FW.items()}}

# 一、族群：過去 N 天最強的族群，之後還強嗎（未扣成本，族群中位數比大盤，減所有族群平均）
G = len(P.groups)
gf = {h: np.column_stack([np.nanmedian(np.where(liquid, f, np.nan)[:, P.grp == g], 1) if (P.grp == g).any() else np.full(P.T, np.nan) for g in range(G)]) for h, f in FW.items()}
money = np.column_stack([P.amt[:, P.grp == g].sum(1) for g in range(G)])
share = money / money.sum(1, keepdims=True)
flow = roll(share, 5) / ((roll(share, 25) * 25 - roll(share, 5) * 5) / 20) - 1
res["group"], res["quad"] = {}, {}
step = np.arange(P.T) % 5 == 0
for N in (1, 3, 5, 10, 20, 60):
    gx = P.excess(N)[2]
    r = pd.DataFrame(gx).rank(axis=1, pct=True).to_numpy()
    for h in (5, 10, 20, 60):
        f = gf[h] - np.nanmean(gf[h], 1, keepdims=True)
        res["group"][f"{N}-{h}"] = [[round(float(np.nanmean(mask(f, (r > a) & (r <= b) & (z & step)[:, None]))) * 100, 2) for a, b in ((0, .2), (.2, .4), (.4, .6), (.6, .8), (.8, 1))] for z in (early, late)]
        res["quad"][f"{N}-{h}"] = {q: [st(mask(f, m & (z & step)[:, None])) for z in (early, late)] for q, m in (("領先", (gx >= 0) & (flow >= 0)), ("轉強", (gx < 0) & (flow >= 0)), ("轉弱", (gx >= 0) & (flow < 0)), ("落後", (gx < 0) & (flow < 0)))}

# 二、單一條件在不同期間的差別（亮 - 沒亮，未扣成本）
L = {"群5": P.lights(5, chip.base(5))[0], "群20": P.lights(20, chip.base(20))[0], "群60": P.lights(60, chip.base(60))[0]}
for N in (5, 20, 60):
    L[f"強{N}"] = P.lights(N, chip.base(N))[1]
    L[f"前20%強{N}"] = pd.DataFrame(mask(P.excess(N)[1], liquid)).rank(axis=1, pct=True).to_numpy() > .8
L |= {"量1.2": P.volx >= 1.2, "區60": P.pos[60] == 1, "均": P.up, "飆": roll(P.sig.astype(float), 5, "max") > 0, "站上20日線": P.dist > 0, "站上60日線": d60 > 0, "離20日線10%以上": P.dist > .1, "離20日線15%以上": P.dist > .15, "剛交叉": P.since < 20,
      "大盤在60日線上": np.repeat(mup[:, None], P.n, 1), "成交3億以上": P.amt20 >= 3}
res["one"] = {k: {h: [[a[3], b[3]] for z in (early, late) for a, b in [(st(mask(FW[h], m & liquid & (z & step)[:, None])), st(mask(FW[h], ~m & liquid & (z & step)[:, None])))]] for h in (10, 20, 60)} for k, m in L.items()}


# 三、進出規則
def sim(ent, out, hold=None):
    on, r = np.zeros(P.n, int), np.zeros((P.T, P.n), int)
    for i in range(P.T):
        bye = out[i] if hold is None else (on >= hold) | np.isnan(P.A[i])
        on = np.where(on > 0, np.where(bye, 0, on + 1), ent[i].astype(int))
        r[i] = on
    return r


ew = np.cumprod(np.r_[1, [1 + np.nanmean(np.where(liquid[i - 1], ret1[i], np.nan)) for i in range(i0 + 1, P.T)]])
dd = lambda x: round(float((1 - x / np.maximum.accumulate(x)).max()) * 100, 1)
res["bench"] = {"ew": [round((ew[-246] - 1) * 100, 1), round((ew[-1] / ew[-246] - 1) * 100, 1), dd(ew)]}


def one(ent, out, hold=None):
    on = sim(ent & liquid, out, hold)
    new = (on == 1) & days[:, None]
    v, m = chip.curve(P, on, i0)
    k = len(v) - 246
    n = max(1, int(new.sum()))
    return {"n": int(new.sum()), "days": round(float((on[i0:] > 0).sum() / n), 1), "avg": round(float((on[i0:] > 0).sum(1).mean()), 1), "today": int((on[-1] > 0).sum()),
            "f": {h: [st(mask(FW[h] - cost, new & z[:, None])) for z in (early, late)] for h in (10, 20, 60)},
            "ret": [round((v[k] - 1) * 100, 1), round((v[-1] / v[k] - 1) * 100, 1)], "bench": [round((m[k] - 1) * 100, 1), round((m[-1] / m[k] - 1) * 100, 1)], "dd": dd(v), "bdd": dd(m)}


x1 = lambda N: ~(P.dist >= 0) | ~(P.excess(N)[1] > 0) | ~(P.excess(N)[2][:, P.grp] > 0) | (P.pos[60] < 0)
x20, x60 = ~(P.dist >= -.03), ~(d60 >= 0)
xm = ~(P.up) | ~(d60 >= -.05)
E = {}
for N in (5, 20, 60):
    l, c = P.lights(N, chip.base(N)), chip.base(N)
    full = l[0] & l[1] & l[2] & l[3] & l[4] & (P.dist > 0)
    E[f"建議{N}"] = full
    E[f"建議{N}+不追高10%"] = full & (P.dist <= .10)
    E[f"建議{N}+大盤60日線上"] = full & mup[:, None]
    E[f"不看族群{N}"] = l[1] & l[2] & l[3] & l[4] & (P.dist > 0)
    E[f"不看族群{N}+不追高10%"] = l[1] & l[3] & l[4] & (P.dist > 0) & (P.dist <= .10)
    top = pd.DataFrame(mask(P.excess(N)[1], liquid)).rank(axis=1, pct=True).to_numpy() > .9
    E[f"前10%強{N}+均區"] = top & l[3] & l[4]
    E[f"前10%強{N}+均區+飆"] = top & l[3] & l[4] & l[5]
    E[f"前10%強{N}+均區+不追高10%"] = top & l[3] & l[4] & (P.dist <= .10) & (P.dist > 0)
    E[f"強族群{N}裡拉回"] = l[0] & l[4] & l[3] & (P.dist > 0) & (P.dist <= .05) & (P.excess(60)[1] > 0)
E["均區飆"] = P.up & (P.pos[60] == 1) & (roll(P.sig.astype(float), 5, "max") > 0)
E["均區飆+不追高10%"] = E["均區飆"] & (P.dist > 0) & (P.dist <= .10)
E["剛交叉+區"] = (P.since < 20) & (P.pos[60] == 1) & (P.dist > 0)
X = {"原出場": None, "跌破20日線3%": x20, "跌破60日線": x60, "抱20天": 20, "抱60天": 60}
res["rule"] = {}
for k, e in E.items():
    N = int(next((z for z in ("60", "20", "5") if z in k.split("+")[0].replace("10%", "")), 20))
    for xk, xv in X.items():
        res["rule"][f"{k}|{xk}"] = one(e, x1(N)) if xv is None else one(e, None, xv) if isinstance(xv, int) else one(e, xv)
    print(k, round(time.time() - t0), "秒")
res["sec"] = round(time.time() - t0)
json.dump(res, open("bt2.json", "w"), ensure_ascii=False, indent=0, default=float)
chip.note("notice", f"第二輪回測完成 {res['sec']} 秒")
