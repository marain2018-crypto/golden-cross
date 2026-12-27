"""策略三的模擬資料，格式和正式來源相同。"""
from datetime import date, timedelta

import numpy as np
import pandas as pd

from opt import black, expiry


def make(end=date(2026, 12, 24), seed=5):
    g = np.random.default_rng(seed)
    days = [x.date() for x in pd.bdate_range(end=end, periods=2450)]
    c = 41000 * np.exp(np.cumsum(g.normal(.0002, .011, len(days))))
    c = c * 38300 / c[-1]
    o = np.r_[c[0], c[:-1]] * np.exp(g.normal(0, .004, len(c)))
    daily = pd.DataFrame(dict(o=o, h=np.maximum(o, c) * (1 + abs(g.normal(0, .004, len(c)))), l=np.minimum(o, c) * (1 - abs(g.normal(0, .004, len(c)))), c=c), index=pd.DatetimeIndex(days))
    idx, B = [], []
    for d, a, z in list(zip(days, o, c))[-60:]:
        p = np.linspace(a, z, 19) + np.r_[0, np.cumsum(g.normal(0, 60, 17)), 0] * np.linspace(1, 0, 19)
        for i in range(18):
            idx.append(pd.Timestamp(d) + pd.Timedelta(hours=9, minutes=15 * i))
            B.append((p[i], max(p[i], p[i + 1]) + 15, min(p[i], p[i + 1]) - 15, p[i + 1]))
    bars = pd.DataFrame(B, columns=list("ohlc"), index=pd.DatetimeIndex(idx))
    ym = lambda d, k: f"{d.year + (d.month + k - 1) // 12}{(d.month + k - 1) % 12 + 1:02d}"
    opts = {}
    for d, F in list(zip(days, c))[-62:]:
        codes = [ym(d, k) for k in (0, 1, 2)] + [f"{ym(d, k)}{w}{n}" for k in (0, 1) for w in "WF" for n in range(1, 6) if (w, n) != ("W", 3)]
        codes = [x for x in codes if x[6:] == "" or expiry(x).strftime("%Y%m") == x[:6]]
        live = sorted((x for x in codes if expiry(x) > d), key=expiry)
        live = [x for x in live if len(x) == 6 or (expiry(x) - d).days <= 14]
        rows = []
        for x in live:
            T, s = (expiry(x) - d).days / 365, .3
            for K in range(int(F * .84 // 100 * 100), int(F * 1.16), 100):
                for cp in ("call", "put"):
                    otm = (K - F) if cp == "call" else (F - K)
                    oi = int(4000 * np.exp(-((otm - 1200) / 1500) ** 2) * (3 if K % 1000 == 0 else 1.6 if K % 500 == 0 else .7) * g.uniform(.5, 1.5)) if otm > -1500 else int(g.uniform(0, 60))
                    px = max(round(black(F, K, T, s, cp[0].upper()), 1), .1)
                    base = dict(date=d.isoformat(), option_id="TXO", contract_date=x, strike_price=float(K), call_put=cp, open=px, max=px, min=px, close=px, volume=oi // 3)
                    rows.append({**base, "settlement_price": px, "open_interest": oi, "trading_session": "position"})
                    rows.append({**base, "settlement_price": 0., "open_interest": 0, "trading_session": "after_market"})
        opts[d.isoformat()] = rows
    fut, ins = [], []
    pos = {"外資": -60000, "投信": 70000, "自營商": -1000}
    for d, F in list(zip(days, c))[-260:]:
        m = next(ym(d, k) for k in (0, 1) if expiry(ym(d, k)) > d)
        fut.append(dict(date=d.isoformat(), futures_id="TX", contract_date=m, open=F, max=F, min=F, close=round(F), volume=50000, settlement_price=float(round(F)), open_interest=110000, trading_session="position"))
        for w in pos:
            v = {"外資": 45000, "投信": 1500, "自營商": 3000}[w]
            a, b = int(v * g.uniform(.7, 1.3)), int(v * g.uniform(.7, 1.3))
            pos[w] += a - b
            lo, so = max(pos[w], 0) + 4000, max(-pos[w], 0) + 4000
            ins.append(dict(futures_id="TX", date=d.isoformat(), institutional_investors=w, long_deal_volume=a, long_deal_amount=int(a * F * .999 / 5), short_deal_volume=b, short_deal_amount=int(b * F * 1.001 / 5),
                            long_open_interest_balance_volume=lo, long_open_interest_balance_amount=int(lo * F / 5), short_open_interest_balance_volume=so, short_open_interest_balance_amount=int(so * F / 5)))
    return opts, ins, fut, bars, daily
