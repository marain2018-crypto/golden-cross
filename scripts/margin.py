"""策略四：融資融券與券資比（證交所 MI_MARGN、櫃買中心融資融券餘額）。單位：張。
券資比＝融券餘額÷融資餘額。官方約 20:30 初次公布、22:30 較完整，所以排在晚上更新。
歷史存在網站自己的加密檔 data/mgn.json，每次只補缺的日子。"""
import re, time

import numpy as np
import requests

DAYS = 80                 # 保留幾個交易日
BUDGET = 12 * 60
BASE = 20                 # 「平常值」＝前 20 個交易日的中位數
CALM = .75                # 這 20 天至少 75% 的日子要貼近平常值，才算原本平穩
MULT, DIFF = 2.0, 3.0     # 突然跳升：至少平常值 2 倍，而且多 3 個百分點
RMULT = 1.5               # 連續攀升：連 3 日上升、比 3 日前多 3 個百分點而且至少 1.5 倍
MIN_S, MIN_M = 50, 100    # 融券、融資張數太少時比率沒有意義
HOLD = 5
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
num = lambda s: int(str(s).replace(",", "").strip() or 0)


def rows(data, n, pick):
    """pick 回傳 (前資,資買,資賣,資償,今資, 前券,券賣,券買,券償,今券, 相抵)；用餘額恆等式檢查解析是否正確。"""
    out, bad = {}, 0
    for x in data:
        code = str(x[0]).strip()
        if len(x) != n or not re.fullmatch(r"[1-9]\d{3}", code):
            continue
        a = pick(x)
        bad += (a[0] + a[1] - a[2] - a[3] != a[4]) or (a[5] + a[6] - a[7] - a[8] != a[9])
        out[code] = [a[4], a[9], a[10]]
    if not out or bad > len(out) * .02:
        raise ValueError(f"融資融券餘額核對不符 {bad}/{len(out)}")
    return out


def parse_twse(j, day):
    if j.get("stat") != "OK" or j.get("date") != day.replace("-", ""):
        return None
    t = next((t for t in j.get("tables", []) if len(t.get("fields", [])) == 16), None)
    if not t or not t.get("data"):
        return None
    F = [f.replace(" ", "") for f in t["fields"]]
    if F[6] != "今日餘額" or F[12] != "今日餘額" or F[10] != "現券償還" or "互抵" not in F[14]:
        raise ValueError("證交所融資融券欄位格式改變")
    return rows(t["data"], 16, lambda x: [num(x[i]) for i in (5, 2, 3, 4, 6, 11, 9, 8, 10, 12, 14)])


def parse_tpex(j, day):
    t = (j.get("tables") or [{}])[0]
    y, m, d = day.split("-")
    if t.get("date") != f"{int(y) - 1911}/{m}/{d}" or not t.get("data"):
        return None
    F = [f.replace(" ", "") for f in t["fields"]]
    if len(F) != 20 or F[6] != "資餘額" or F[14] != "券餘額" or "相抵" not in F[18]:
        raise ValueError("櫃買中心融資融券欄位格式改變")
    return rows(t["data"], 20, lambda x: [num(x[i]) for i in (2, 3, 4, 5, 6, 10, 11, 12, 13, 14, 18)])


def get(market, day):
    if market == "上市":
        u = f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={day.replace('-', '')}&selectType=ALL&response=json"
    else:
        u = f"https://www.tpex.org.tw/www/zh-tw/margin/balance?date={day.replace('-', '%2F')}&response=json"
    q = requests.get(u, headers=UA, timeout=30)
    q.raise_for_status()
    return (parse_twse if market == "上市" else parse_tpex)(q.json(), day)


def update(cache, days):
    """最新一天一定重抓（官方會先公布初版、再公布完整版），其他只補缺的。"""
    days = days[-DAYS:]
    res = {m: {d: v for d, v in (cache.get(m) or {}).items() if d in days} for m in ("上市", "上櫃")}
    end, fails = time.time() + BUDGET, {"上市": 0, "上櫃": 0}
    for d in reversed(days):
        for m in res:
            if (d in res[m] and d != days[-1]) or fails[m] >= 4 or time.time() > end:
                continue
            for attempt in range(2):
                try:
                    v = get(m, d)
                    if v:
                        res[m][d] = v
                        fails[m] = 0
                    else:
                        print(f"融資融券 {m} {d}：官方尚無資料")
                    break
                except Exception as e:
                    print(f"融資融券 {m} {d} 第 {attempt + 1} 次失敗: {e}")
                    time.sleep(6)
            else:
                fails[m] += 1
            time.sleep(2)
    print("融資融券資料天數:", {m: len(v) for m, v in res.items()})
    return res


def signals(r, s, m):
    """r 券資比、s 融券、m 融資（同長度、皆有值）。回傳 (平常值, 訊號位元 1=突然跳升 2=連續攀升)。只用到當天為止的資料。"""
    base, bits = [], []
    for j in range(len(r)):
        w = r[max(0, j - BASE):j]
        b = float(np.median(w)) if len(w) >= BASE // 2 else None
        f = 0
        if b is not None and s[j] >= MIN_S and m[j] >= MIN_M:
            near = sum(abs(x - b) <= max(1.0, b * .5) for x in w) >= len(w) * CALM
            if near and r[j] - b >= DIFF and r[j] >= MULT * b:
                f |= 1
            if r[j] > r[j - 1] > r[j - 2] > r[j - 3] and r[j] - r[j - 3] >= DIFF and r[j] >= RMULT * r[j - 3]:
                f |= 2
        base.append(b)
        bits.append(f)
    return base, bits


def for_stock(table, days, code):
    """回傳 (清單摘要, 圖表明細)。融資餘額 0 時券資比沒有定義，該日留空。"""
    days = [d for d in days[-DAYS:] if d in table]
    v = [(d, table[d][code]) for d in days if code in table[d]]
    k = [(d, a[1] / a[0] * 100, a[1], a[0], a[2]) for d, a in v if a[0] > 0]
    if not k:
        return None, None
    d, r, s, m, o = map(list, zip(*k))
    base, bits = signals(r, s, m)
    out = {"t": d, "r": [round(x, 2) for x in r], "s": s, "m": m, "o": o, "b": [None if x is None else round(x, 2) for x in base], "f": bits}
    if d[-1] != days[-1]:       # 最新一天沒有資料（停止信用交易等），只留歷史圖
        return None, out

    def streak(mask):
        n = 0
        while n < len(bits) and bits[-1 - n] & mask:
            n += 1
        return n
    # 訊號成立時，倍數以「這波開始前」的平常值計算，避免持續多日後平常值被墊高
    n = streak(3)
    b = base[-n] if n else base[-1]
    i = max(0, len(r) - 6)
    return {"d": d[-1], "r": round(r[-1], 2), "p": round(r[-2], 2) if len(r) > 1 else None, "b": None if b is None else round(b, 2),
            "x": None if b is None else round(r[-1] / max(b, .5), 1), "n": [n, streak(1), streak(2)], "s": s[-1], "m": m[-1],
            "ds": s[-1] - s[i], "dm": m[-1] - m[i], "h": [round(x, 1) for x in r[-15:]]}, out


class Study:
    """訊號新出現後，隔日開盤買進、抱 HOLD 日收盤的報酬，和同期所有股票比較。"""
    def __init__(self):
        self.sig, self.all = {1: [], 2: []}, []

    def add(self, df, det):
        if not det:
            return
        pos = {t.strftime("%Y-%m-%d"): i for i, t in enumerate(df.index[-DAYS - 30:], max(0, len(df) - DAYS - 30))}
        o, c = df.o.to_numpy(), df.c.to_numpy()
        for j in range(BASE, len(det["t"])):
            i = pos.get(det["t"][j])
            if i is None or i + HOLD >= len(c) or not o[i + 1] > 0:
                continue
            x = c[i + HOLD] / o[i + 1] - 1
            self.all.append(x)
            for b in (1, 2):
                if det["f"][j] & b and not det["f"][j - 1] & b:
                    self.sig[b].append(x)

    def result(self):
        g = lambda x: {"n": len(x), "up": round(float(np.mean(np.array(x) > 0)), 3) if x else None, "avg": round(float(np.mean(x)) * 100, 2) if x else None}
        return {"hold": HOLD, "j": g(self.sig[1]), "r": g(self.sig[2]), "all": g(self.all)}


def demo(names, days):
    g = np.random.default_rng(11)
    res = {"上市": {}, "上櫃": {}}
    days = days[-DAYS:]
    for q, (c, _, k) in enumerate(names.values()):
        n = len(days)
        m = (g.uniform(500, 9000) * np.exp(np.cumsum(g.normal(0, .02, n)))).astype(int) + 100
        r = np.abs(g.choice([.3, 2, 5, 12]) * np.exp(g.normal(0, .12, n)))
        if q % 9 == 0:                         # 模擬「平常 2，突然 5、8、10」
            a = int(g.integers(1, 5))
            r = 2 * np.exp(g.normal(0, .08, n))
            r[-a:] = [5, 8, 10, 11][:a]
        elif q % 9 == 1:                       # 過去曾經跳升又回落
            a = int(g.integers(25, n - 8))
            r[a:a + 4] = r[a - 20:a].mean() + np.array([4, 7, 9, 5])
        for i, d in enumerate(days):
            if q % 40 != 7:                    # 少數股票不能信用交易
                res[k].setdefault(d, {})[c] = [int(m[i]), int(m[i] * r[i] / 100), int(g.integers(0, 60))]
    return res
