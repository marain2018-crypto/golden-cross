"""策略五：強勢族群。先找比大盤強的官方產業族群，再找裡面最強的股票，用七盞燈整合分價圖、60/240MA、飆股訊號與法人。
算報酬用還原股價；均線、分價圖、漲停用一般股價，和網站其他頁一致。上市股比加權指數、上櫃股比櫃買指數。
網頁會用同一套規則重算（使用者可以改條件），規則改這裡時，docs/index.html 的策略五也要一起改。"""
import base64, json, re, time, zlib

import numpy as np
import pandas as pd
import requests

import margin
from indicators import FAST, SLOW, VP_BINS, VP_WINDOWS

GROUPS = {"01": "水泥", "02": "食品", "03": "塑膠", "04": "紡織", "05": "電機機械", "06": "電器電纜", "08": "玻璃陶瓷", "09": "造紙", "10": "鋼鐵", "11": "橡膠",
          "12": "汽車", "14": "建材營造", "15": "航運", "16": "觀光餐旅", "17": "金融保險", "18": "貿易百貨", "19": "綜合", "20": "其他", "21": "化學", "22": "生技醫療",
          "23": "油電燃氣", "24": "半導體", "25": "電腦及週邊", "26": "光電", "27": "通信網路", "28": "電子零組件", "29": "電子通路", "30": "資訊服務", "31": "其他電子",
          "32": "文化創意", "33": "農業科技", "34": "電子商務", "35": "綠能環保", "36": "數位雲端", "37": "運動休閒", "38": "居家生活"}
H = 80                     # 網頁上可以回看的交易日數
NDAY = 20                  # 預設看幾天內
LOOK = 60                  # 「看幾天內」的上限
VIEW = H + LOOK + 1        # 送給網頁的天數
COST = .1425 * 2 + .3 + .1 * 2      # 手續費兩次＋交易稅＋滑價兩次，單位 %
HOLDS = (5, 10, 20)
HOT = .15                  # 高於 20 日均線多少算漲多
RECENT = 20                # 黃金交叉幾天內算剛發生
AMTS = [.1, .3, .5, 1, 3, 10]       # 每天平均成交金額門檻，單位億
FRESH = 5                  # 上榜幾天內算剛上榜
STREAK = 3                 # 外資或投信連買（賣）幾天
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
LIGHTS = ["族群強", "贏大盤", "量增", "站上大量區", "60MA 在上", "飆股訊號", "法人買"]


def base(n):
    """「看 n 天內」的建議條件。漲幅門檻大約和天數的平方根成正比。
    2020–2026 年回測後的選擇：限定強勢族群、量增都沒有幫助，所以預設不要求；60MA 在上、站上大量區、飆股訊號有幫助；跌破 60 日均線才離開，進出才不會太頻繁。"""
    f = lambda x: int(np.floor(x + .5))
    return dict(gr=False, g=max(1, f(.9 * n ** .5)), w=50, s=max(2, f(2.2 * n ** .5)), v=.5, a=2, up=True, ma=True, po=True, pw=60, mx="60MA 在上", su=True, out=60)


def preset(name, n):
    c, f = base(n), lambda x: int(np.floor(x + .5))
    if name == "寬鬆":
        c.update(s=max(1, f(c["s"] * .6)), a=1, su=False)
    if name == "嚴格":
        c.update(s=f(c["s"] * 1.5), v=1.2, a=3)
    return c


# ---------- 來源 ----------
def index_history(code, start):
    for i in range(3):
        try:
            q = requests.get("https://api.finmindtrade.com/api/v4/data", params=dict(dataset="TaiwanStockPrice", data_id=code, start_date=start), timeout=60)
            q.raise_for_status()
            d = pd.DataFrame(q.json()["data"])
            d = d[d.close > 0]
            if len(d) < 300:
                raise ValueError(f"{code} 指數資料不足 {len(d)}")
            x = pd.DataFrame({"o": d.open.to_numpy(float), "c": d.close.to_numpy(float)}, index=pd.DatetimeIndex(d.date))
            return x[~x.index.duplicated(keep="last")].sort_index()
        except Exception as e:
            err = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"指數 {code}: {type(err).__name__} {err}")


def total_return(code, start, idx):
    """含息報酬指數，併進 idx 的 t 欄。抓不到時不加，改用一般指數並留註記。"""
    try:
        q = requests.get("https://api.finmindtrade.com/api/v4/data", params=dict(dataset="TaiwanStockTotalReturnIndex", data_id=code, start_date=start), timeout=60)
        q.raise_for_status()
        d = pd.DataFrame(q.json()["data"])
        x = pd.Series(d.price.to_numpy(float), index=pd.DatetimeIndex(d.date))
        x = x[~x.index.duplicated(keep="last")].sort_index().reindex(idx.index).ffill(limit=3)
        lag = x / idx.c
        if x.isna().mean() > .02 or lag.iloc[-1] < lag.dropna().iloc[0] * .99 or (lag.pct_change().abs() > .03).any():
            raise ValueError(f"含息指數不合理 缺 {x.isna().mean():.1%}")
        return idx.assign(t=x.ffill().bfill())
    except Exception as e:
        note("warning", f"含息指數 {code}：{type(e).__name__} {e}，改用不含息指數")
        return idx


def note(kind, text):
    """寫進 GitHub 執行頁面的公開註記，方便查原因。只寫筆數和錯誤類型，不寫股票資料。"""
    print(f"::{kind} title=策略五::" + re.sub(r"\s+", " ", str(text))[:400])


def group_of(name):
    """把 FinMind 的產業名稱對到官方分類。"""
    t = re.sub(r"(工業|事業|業|類)$", "", name or "")
    if t in ("電子", "化學生技醫療", ""):
        return None
    fit = [v for v in GROUPS.values() if t == v or t.startswith(v) or (len(t) >= 2 and v.startswith(t))]
    return t if t in fit else max(fit, key=len) if fit else None


def profile(old, names):
    """{代號: [族群, 發行股數]}。官方上市、上櫃基本資料；某個市場抓不到時依序用上一份、FinMind 產業別。"""
    out, old = {}, old or {}
    want = {m: [c for c, _, k in names.values() if k == m] for m in ("上市", "上櫃")}
    for m, u in (("上市", "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"), ("上櫃", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O")):
        got = {}
        for i in range(3):
            try:
                q = requests.get(u, headers=UA, timeout=60)
                q.raise_for_status()
                for x in q.json():
                    find = lambda *p: next((str(v).replace(",", "").strip() for k, v in x.items() if any(re.search(a, k, re.I) for a in p)), "")
                    code, ind = find(r"^公司代號$", r"^SecuritiesCompanyCode$"), find(r"^產業別$", r"IndustryCode")
                    sh, cap = find(r"已發行普通股數", r"issue.*share"), find(r"^實收資本額", r"paid.?in.*capital")
                    num = lambda s: float(s) if re.fullmatch(r"\d+(\.\d+)?", s) else 0
                    if re.fullmatch(r"[1-9]\d{3}", code) and ind.zfill(2) in GROUPS:
                        got[code] = [GROUPS[ind.zfill(2)], num(sh) or num(cap) / 10]
                if len(got) >= 300:
                    break
                raise ValueError(f"只有 {len(got)} 檔")
            except Exception as e:
                err = f"{type(e).__name__} {e}"
                time.sleep(8 * (i + 1))
        else:
            note("warning", f"{m}族群資料官方來源失敗，改用備援：{err}")
        out.update(got)
    out = {**old, **out}
    if any(sum(c in out for c in cs) < len(cs) * .8 for cs in want.values() if cs):
        try:
            q = requests.get("https://api.finmindtrade.com/api/v4/data", params={"dataset": "TaiwanStockInfo"}, timeout=90)
            q.raise_for_status()
            for x in sorted(q.json()["data"], key=lambda x: str(x.get("date"))):
                g = group_of(x.get("industry_category"))
                if g and x["stock_id"] not in out | old:
                    out[x["stock_id"]] = [g, 0.]
        except Exception as e:
            note("warning", f"族群備援來源失敗：{type(e).__name__} {e}")
    note("notice", "族群資料 " + "、".join(f"{m} {sum(c in out for c in cs)}/{len(cs)}" for m, cs in want.items()))
    return out




pack = lambda v: base64.b64encode(zlib.compress(json.dumps({c: [a[0] - a[1], a[2] - a[3], a[0] - a[1] + a[2] - a[3] + a[4] - a[5]] for c, a in v.items()}, separators=(",", ":")).encode(), 9)).decode()
unpack = lambda s: json.loads(zlib.decompress(base64.b64decode(s))) if s and s != "-" else {}


def keep(hist, flows, limit=740):
    """法人歷史：把今天的加進去，只留最近 limit 天。格式 {市場: {日期: 壓縮後的 {代號: [外資, 投信, 合計] 淨買超股數}}}。"""
    res = {}
    for m in ("上市", "上櫃"):
        x = {d: v for d, v in (hist.get(m) or {}).items() if v != "-"}
        x.update({d: pack(v) for d, v in (flows.get(m) or {}).items() if v})
        res[m] = {d: x[d] for d in sorted(x)[-limit:]}
    return res


def disposal(day):
    """處置中、注意股。來源失敗時回傳空的並留註記，不影響名單。回傳 {代號: "處置中"/"注意股"}。"""
    res, err = {}, []
    roc = lambda t: [pd.Timestamp(int(y) + (1911 if int(y) < 1000 else 0), int(m), int(d)) for y, m, d in re.findall(r"(\d{3,4})[/.\-年]?(\d{2})[/.\-月]?(\d{2})", t)]
    for kind, url in (("注意股", "https://openapi.twse.com.tw/v1/announcement/notice"), ("注意股", "https://www.tpex.org.tw/openapi/v1/tpex_trading_warning_information"),
                      ("處置中", "https://openapi.twse.com.tw/v1/announcement/punish"), ("處置中", "https://www.tpex.org.tw/openapi/v1/tpex_disposal_information")):
        try:
            q = requests.get(url, headers=UA, timeout=40)
            q.raise_for_status()
            rows, hit = q.json(), 0
            for x in rows:
                code = next((str(v).strip() for k, v in x.items() if k in ("Code", "SecuritiesCompanyCode")), "")
                if not re.fullmatch(r"[1-9]\d{3}", code):
                    continue
                if kind == "處置中":
                    p = roc(next((str(v) for k, v in x.items() if "Period" in k), ""))
                    if len(p) < 2 or not p[0] <= day + pd.Timedelta(days=4) or p[1] < day:      # 明天起處置的也先提醒
                        continue
                else:
                    p = roc(next((str(v) for k, v in x.items() if k == "Date"), ""))
                    if not p or p[0] < day - pd.Timedelta(days=1):
                        continue
                res[code] = kind
                hit += 1
            print(f"{kind} {url.split('/')[2]} {hit}/{len(rows)}")
            if rows and kind == "處置中" and not any("Period" in k for k in rows[0]):
                err.append(f"{url.split('/')[2]} 欄位改變 {list(rows[0])[:8]}")
        except Exception as e:
            err.append(f"{kind} {url.split('/')[2]} {type(e).__name__}")
    if err:
        note("warning", "處置股資料：" + "；".join(err))
    return res


def limit_up(prev):
    """漲停價：前收 ×1.1 後，依升降單位無條件捨去。"""
    p = prev * 1.1
    tick = np.select([p < 10, p < 50, p < 100, p < 500, p < 1000], [.01, .05, .1, .5, 1.], 5.)
    return np.floor(p / tick + 1e-6) * tick


def roll(x, w, f="mean"):
    return getattr(pd.DataFrame(x).rolling(w), f)().to_numpy()


def volume_pos(lo, hi, c, v, w, want):
    """每個 want 成立的日子，用最近 w 天的分價圖（和 indicators.volume_profile 同一算法）判斷 1 站上、0 在區內、-1 在下面。
    lo, hi, c, v：同一檔股票的 1 維序列，不含缺漏日。"""
    from numpy.lib.stride_tricks import sliding_window_view as win
    res = np.zeros(len(c), np.int8)
    at = np.flatnonzero(want[w - 1:])
    if len(c) < w or not len(at):
        return res
    L, U, V = (win(x, w)[at] for x in (lo, hi, v))
    a, b = L.min(1), U.max(1)
    step = (b - a) / VP_BINS
    ok = step > 0
    step = np.where(ok, step, 1)
    acc = np.zeros((len(at), VP_BINS + 1))
    rng = U - L
    flat = rng <= 0
    inv = 1 / np.where(flat, 1, rng)
    tot = V.sum(1)
    for k in range(1, VP_BINS):                                   # 每個價格邊界以下累積了多少成交量
        e = (a + step * k)[:, None]
        part = np.clip((e - L) * inv, 0, 1)
        acc[:, k] = (np.where(flat, e > L, part) * V).sum(1)
    acc[:, VP_BINS] = tot
    p = np.diff(acc, axis=1).argmax(1)
    x = c[w - 1:][at]
    up, dn = a + step * (p + 1), a + step * p
    res[w - 1 + at] = np.where(ok & (tot > 0), np.where(x > up, 1, np.where(x < dn, -1, 0)), 0)
    return res


class Panel:
    """所有股票排成「日期 × 股票」的表格。names {t:(代號,名稱,市場)}；data {t: DataFrame o,h,l,c,v,a}；idx {市場: DataFrame o,c}。"""

    def __init__(self, names, data, idx, prof, day, sig=None, years=None, windows=VP_WINDOWS):
        ref = idx["上市"].index
        ref = ref[ref <= day]
        use = [t for t in names if t in data and names[t][0] in prof and day in data[t].index]
        cnt = pd.Series(np.concatenate([data[t].index.to_numpy() for t in use])).value_counts()
        ref = ref[[cnt.get(d, 0) > len(use) * .4 for d in ref]]
        ref = ref[-(VIEW + SLOW + 30):] if years is None else ref[-int(years * 245 + SLOW + 5):]
        self.d, self.ds = ref, [x.strftime("%Y-%m-%d") for x in ref]
        T, n = len(ref), len(use)
        self.T, self.n = T, n
        self.code = [names[t][0] for t in use]
        self.name = [names[t][1] for t in use]
        self.mk = np.array([0 if names[t][2] == "上市" else 1 for t in use])
        gs = sorted({prof[c][0] for c in self.code}, key=list(GROUPS.values()).index)
        self.groups, self.grp = gs, np.array([gs.index(prof[c][0]) for c in self.code])
        X = {k: np.full((T, n), np.nan) for k in "ohlcva"}
        self.ma_f, self.ma_s, self.sig = np.full((T, n), np.nan), np.full((T, n), np.nan), np.zeros((T, n), bool)
        self.pos = {w: np.zeros((T, n), np.int8) for w in windows}
        rows = []
        for j, t in enumerate(use):
            x = data[t]
            if not x.index.is_unique:
                x = x[~x.index.duplicated(keep="last")]
            x = x[(x.index <= day) & (x.c > 0) & (x.h > 0) & (x.l > 0)].dropna(subset=list("ohlcv"))
            i = ref.get_indexer(x.index)
            k = i >= 0
            for f in "ohlcva":
                X[f][i[k], j] = x[f].to_numpy(float)[k]
            self.ma_f[i[k], j], self.ma_s[i[k], j] = x.c.rolling(FAST).mean().to_numpy()[k], x.c.rolling(SLOW).mean().to_numpy()[k]
            if sig and sig.get(t) is not None and len(sig[t]) == len(x):
                self.sig[i[k], j] = sig[t][k]
            rows.append((x, i))
        self.O, self.H, self.L, self.C, self.V = (X[k] for k in "ohlcv")
        adj = np.where(X["a"] > 0, X["a"], X["c"])
        self.A = pd.DataFrame(adj).ffill(limit=5).to_numpy()                     # 還原收盤；暫停交易 5 天內沿用前值
        self.OA = X["o"] * adj / X["c"]
        self.amt = np.nan_to_num(X["c"] * X["v"]) / 1e8
        self.traded = np.nan_to_num(X["v"]) > 0
        self.MC, self.MO = (np.column_stack([idx[m][k][~idx[m].index.duplicated(keep="last")].reindex(ref).ffill().to_numpy(float) for m in ("上市", "上櫃")]) for k in "co")
        # 含息指數：股票報酬用還原股價（含息），大盤也要含息才公平；抓不到就用一般指數
        full = lambda m: idx[m]["t"][~idx[m].index.duplicated(keep="last")].reindex(ref).ffill().to_numpy(float) if "t" in idx[m] else np.full(T, np.nan)
        t = np.column_stack([full(m) for m in ("上市", "上櫃")])
        self.tr = not np.isnan(t).any()
        self.MT = t if self.tr else self.MC
        a20 = roll(self.amt, 20)
        self.amt20 = a20
        v25 = roll(self.amt, 25, "sum") - roll(self.amt, 5, "sum")
        with np.errstate(all="ignore"):
            self.volx = np.where(v25 > 1e-9, (roll(self.amt, 5, "sum") / 5) / (v25 / 20), np.nan)
            self.dist = self.A / roll(self.A, 20) - 1
            self.d60 = self.A / roll(self.A, FAST) - 1
        up = self.ma_f > self.ma_s
        known = ~np.isnan(self.ma_s)
        cross = up & np.r_[np.zeros((1, n), bool), (~up & known)[:-1]]
        since = np.full(n, 10 ** 6)
        self.since = np.zeros((T, n), int)
        for i in range(T):
            since = np.where(cross[i], 0, np.where(up[i], np.minimum(since + 1, 10 ** 6), 10 ** 6))
            self.since[i] = since
        self.up = up
        # 分價圖只算成交夠大的日子；最新一天每檔都算
        want = a20 >= AMTS[0]
        want[-1] = True
        if years is None:
            want[:-H] = False
        for j, (x, i) in enumerate(rows):
            k = np.flatnonzero(i >= 0)
            if len(k):
                w0 = np.zeros(len(x), bool)
                w0[k] = want[i[k], j]
                arr = [x[f].to_numpy(float) for f in "lhcv"]
                for w in windows:
                    self.pos[w][i[k], j] = volume_pos(*arr, w, w0)[k]
        # 買不到：隔天開盤到收盤都鎖在漲停
        lim = np.r_[np.full((1, n), np.nan), limit_up(X["c"][:-1])]
        self.locked = (X["l"] >= lim - 1e-6)
        self.ins = np.zeros((T, n), np.int8)
        self.has = np.zeros((T, 2), bool)
        self._x = {}

    def institutions(self, hist, flows):
        """外資或投信連買 STREAK 天記 1，連賣記 -1。官方還沒公布的日子沿用最近一次。"""
        at, tab = {d: i for i, d in enumerate(self.ds)}, np.full((2, self.T, self.n), np.nan)
        for mi, m in enumerate(("上市", "上櫃")):
            cols = np.flatnonzero(self.mk == mi)
            for src, conv in ((hist.get(m) or {}, unpack), (flows.get(m) or {}, lambda v: {c: [a[0] - a[1], a[2] - a[3]] for c, a in v.items()})):
                for d, raw in src.items():
                    if d in at and raw:
                        q = conv(raw)
                        if q:
                            a = np.array([q.get(self.code[j], (0, 0))[:2] for j in cols], float)
                            tab[:, at[d], cols] = a.T
                            self.has[at[d], mi] = True
        run = np.zeros((2, self.n), int)
        for i in range(self.T):
            sg = np.sign(tab[:, i])
            miss = np.isnan(sg)
            run = np.where(miss, run, np.where(sg == 0, 0, np.where(np.sign(run) == sg, run + np.nan_to_num(sg), np.nan_to_num(sg)))).astype(int)
            buy, sell = (run >= STREAK).any(0), (run <= -STREAK).any(0)
            self.ins[i] = np.where(buy, 1, np.where(sell, -1, 0))

    def excess(self, N):
        if N not in self._x:
            own, mk = np.full((self.T, self.n), np.nan), np.full((self.T, 2), np.nan)
            own[N:], mk[N:] = self.A[N:] / self.A[:-N] - 1, self.MC[N:] / self.MC[:-N] - 1
            ex = own - mk[:, self.mk]
            G = len(self.groups)
            gx, br = np.full((self.T, G), np.nan), np.full((self.T, G), np.nan)
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                for g in range(G):
                    z = ex[:, self.grp == g]
                    gx[:, g] = np.nanmedian(z, 1)
                    k = (~np.isnan(z)).sum(1)
                    br[:, g] = np.where(k > 0, (np.nan_to_num(z) > 0).sum(1) / np.maximum(k, 1), np.nan)
            self._x[N] = own, ex, gx, br
        return self._x[N]

    def lights(self, N, c):
        own, ex, gx, br = self.excess(N)
        e = 1e-9
        g = ((gx * 100 >= c["g"] - e) & (br * 100 >= c["w"] - e))[:, self.grp]
        s5 = roll(self.sig.astype(float), 5, "max") > 0
        return [g, (ex * 100 >= c["s"] - e) & (own > 0), self.volx >= max(c["v"], 1.2) - e, self.pos[c["pw"]] == 1, self.up, s5, self.ins == 1]

    def listing(self, N, c, start=0):
        """回傳每天在名單上第幾天（0 = 不在）。start：從哪一天開始算，之前都當作不在名單上。"""
        own, ex, gx, br = self.excess(N)
        e = 1e-9
        L = self.lights(N, c)
        ent = self.traded & (self.amt20 >= AMTS[c["a"]] - e) & (ex * 100 >= c["s"] - e)
        if c["gr"]: ent &= L[0]
        if c["v"] > .5: ent &= self.volx >= c["v"] - e
        if c["up"]: ent &= own > 0
        if c["ma"]: ent &= self.dist > 0
        if c["po"]: ent &= L[3]
        if c["mx"] == "60MA 在上": ent &= self.up
        if c["mx"] == "剛黃金交叉": ent &= self.since < RECENT
        if c["su"]: ent &= L[5]
        out = ~(self.d60 >= 0)
        if c["out"] == 20:                                                    # 快出場：稍微轉弱就離開
            out = ~(self.dist >= 0) | ~(ex > 0)
            if c["gr"]: out |= ~(gx[:, self.grp] > 0)
            if c["po"]: out |= self.pos[c["pw"]] < 0
        ent &= ~out
        on, res = np.zeros(self.n, int), np.zeros((self.T, self.n), int)
        for i in range(start, self.T):
            on = np.where(on > 0, np.where(out[i], 0, on + 1), ent[i].astype(int))
            res[i] = on
        return res

    def forward(self, h):
        """隔天開盤買、第 h 個交易日收盤賣，減同期所屬指數（未扣成本）。鎖漲停買不到、或還沒到期的是 NaN。"""
        r = np.full((self.T, self.n), np.nan)
        if self.T > h:
            buy, sell = self.OA[1:self.T - h + 1], self.A[h:]
            m = self.MT[h:] / self.MT[1:self.T - h + 1] * (self.MC[1:self.T - h + 1] / self.MO[1:self.T - h + 1]) - 1      # 開盤買進，所以第一天用開盤到收盤
            r[:self.T - h] = np.where(self.locked[1:self.T - h + 1], np.nan, sell / buy - 1) - m[:, self.mk]
        return r


# ---------- 多年回測 ----------
def stat(x):
    x = x[~np.isnan(x)]
    return {"n": int(len(x)), "avg": round(float(x.mean()) * 100, 2) if len(x) else None, "win": round(float((x > 0).mean()) * 100, 1) if len(x) else None}


def curve(P, on, i0):
    """名單等權持有：新上榜隔天開盤買、離開名單隔天開盤賣，扣成本。回傳每日淨值（名單、含息加權指數）。"""
    v, m, a, b = [1.], [1.], 1., 1.
    hold = np.zeros(P.n, bool)
    half = COST / 200
    for i in range(i0 + 1, P.T):
        want = on[i - 1] > 0
        new, sell, stay = want & ~hold & ~P.locked[i] & ~np.isnan(P.OA[i]), hold & ~want, hold & want
        k = max(1, int(hold.sum()), int((stay | new).sum()))
        with np.errstate(all="ignore"):
            r = np.nansum(np.where(stay, P.A[i] / P.A[i - 1] - 1, 0)) + np.nansum(np.where(new, P.A[i] / P.OA[i] - 1 - half, 0)) + np.nansum(np.where(sell, np.where(np.isnan(P.OA[i]), 0, P.OA[i] / P.A[i - 1] - 1) - half, 0))
        a *= 1 + r / k
        b *= P.MT[i, 0] / P.MT[i - 1, 0]
        v.append(a), m.append(b)
        hold = stay | new
    return np.array(v), np.array(m)


def crowd(P, c, i0):
    """所有成交夠大的股票每天等權持有的淨值（不扣成本），代表「隨便買」。"""
    v, liquid = [1.], P.traded & (P.amt20 >= AMTS[c["a"]])
    for i in range(i0 + 1, P.T):
        x = P.A[i][liquid[i - 1]] / P.A[i - 1][liquid[i - 1]] - 1
        v.append(v[-1] * (1 + np.nanmean(x)))
    return np.array(v)


fall = lambda x: round(float((1 - x / np.maximum.accumulate(x)).max()) * 100, 1)


def study(P, N, c, split=245):
    """一組條件的多年成績。split：最近幾天當作「近一年」另外看，挑規則時沒有用它。"""
    on, i0 = P.listing(N, c), SLOW + 1
    liquid = P.traded & (P.amt20 >= AMTS[c["a"]])
    days, late = np.zeros(P.T, bool), np.zeros(P.T, bool)
    days[i0:], late[-split:] = True, True
    new, res = (on == 1) & days[:, None], {"n": N, "from": P.ds[i0], "cut": P.ds[-split], "to": P.ds[-1], "tr": P.tr, "h": {}}
    for h in HOLDS + (60,):
        f = P.forward(h) - COST / 100
        res["h"][h] = {k: stat(f[new & z[:, None]]) for k, z in (("前段", days & ~late), ("近一年", days & late))}
        res["h"][h]["一般股票"] = {k: stat(f[liquid & z[:, None]]) for k, z in (("前段", days & ~late), ("近一年", days & late))}
    f = P.forward(20)
    step = days & (np.arange(P.T) % 5 == 0)
    L = P.lights(N, c)
    cnt = sum(x.astype(int) for x in L[:6])                                   # 法人歷史較短，亮燈數的比較先不算它
    pick = liquid & step[:, None]
    res["count"] = [[t, stat(f[pick & (cnt >= a) & (cnt <= b)])] for t, a, b in (("0 盞", 0, 0), ("1 盞", 1, 1), ("2 盞", 2, 2), ("3 盞", 3, 3), ("4 盞", 4, 4), ("5–6 盞", 5, 6))]
    res["light"] = []
    for t, x in zip(LIGHTS, L):
        zone = pick & P.has.all(1)[:, None] if t == "法人買" else pick
        two = []
        for z in (~late, late):
            p, q = stat(f[zone & x & z[:, None]]), stat(f[zone & ~x & z[:, None]])
            two.append(round(p["avg"] - q["avg"], 2) if min(p["n"], q["n"]) >= 100 else None)
        res["light"].append([t, *two, int((zone & x).sum())])
    st = [(on > 0) & (on <= FRESH) & (P.dist <= HOT), (on > FRESH) & (P.dist <= HOT), (on > 0) & (P.dist > HOT)]
    res["stage"] = [[t, stat(f[x & step[:, None]])] for t, x in zip(("剛上榜", "續強", "漲幅已大"), st)]
    v, m = curve(P, on, i0)
    w = crowd(P, c, i0)
    yr, cur = np.array([x.year for x in P.d[i0:]]), (v, m, w)
    gain = lambda x, k: round((x[k[-1]] / x[max(k[0] - 1, 0)] - 1) * 100, 1)
    res["years"] = [[int(y), *(gain(x, np.flatnonzero(yr == y)) for x in cur)] for y in sorted(set(yr))]
    k0 = np.arange(len(v) - split + 1, len(v))
    res["sum"] = [[round((x[-1] - 1) * 100, 1), gain(x, k0), fall(x)] for x in cur]
    res["avg"], res["hold"] = round(float((on[i0:] > 0).sum(1).mean()), 1), round(float((on[i0:] > 0).sum() / max(1, new.sum())), 1)
    k = np.unique(np.r_[np.arange(0, len(v), 5), len(v) - 1])
    res["t"], res["c"] = [P.ds[i0 + i] for i in k], [[round(float(x[i]), 3) for i in k] for x in cur]
    return res


def ways(P, N):
    """同樣的上榜條件，換不同做法的比較：每列 [做法, 總報酬, 近一年, 最大跌幅, 平均抱幾天]。"""
    c, i0, out = base(N), SLOW + 1, []
    for t, k in (("建議：跌破 60 日均線才離開", {}), ("稍微轉弱就離開", {"out": 20}), ("限定強勢族群", {"gr": True}), ("要求量增", {"v": 1.2}), ("不看飆股訊號", {"su": False}), ("不看大量區", {"po": False}), ("不看 60／240MA", {"mx": "不限"})):
        on = P.listing(N, {**c, **k})
        v, _ = curve(P, on, i0)
        out.append([t, round((v[-1] - 1) * 100, 1), round((v[-1] / v[-246] - 1) * 100, 1), fall(v), round(float((on[i0:] > 0).sum() / max(1, (on[i0:] == 1).sum())), 1)])
    return out


# ---------- 給網頁的資料 ----------
b64 = lambda a: base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()      # 都是小端序，網頁用 DataView 相容的方式讀


def payload(P, vps):
    """網頁要用來重算的原料。vps {代號: indicators 的分價圖 {"60":…}}。欄位說明見 docs/index.html 的 s5Open。"""
    n, a = P.n, P.A[-VIEW:] * (P.C[-1] / P.A[-1])                         # 最後一天等於現價
    top = np.nanmax(a, 0)
    close = np.where(np.isnan(a), 0, np.maximum(1, np.round(a / top * 65535))).astype("<u2")
    money = np.round(np.log1p(np.nan_to_num(P.amt[-(H + 26):]) * 1e4) * 4000).clip(0, 65535).astype("<u2")      # 萬元取對數
    f1 = sum((P.pos[w][-H:] + 1).astype(np.uint8) << (2 * k) for k, w in enumerate(VP_WINDOWS)) | (P.up[-H:].astype(np.uint8) << 6) | ((roll(P.sig.astype(float), 5, "max")[-H:] > 0).astype(np.uint8) << 7)
    known = ~np.isnan(P.ma_s[-H:])
    f2 = np.where(P.since[-H:] < RECENT, P.since[-H:] + 1, 0).astype(np.uint8) | ((P.ins[-H:] % 3).astype(np.uint8) << 5) | (known.astype(np.uint8) << 7)
    with np.errstate(all="ignore"):
        gap = P.OA[-H:] / P.A[-H - 1:-1] - 1
    gap = np.where(P.locked[-H:], 127, np.where(np.isnan(gap), -128, np.clip(np.round(np.nan_to_num(gap) * 1000), -120, 120))).astype(np.int8)
    bins, lo, step, poc = np.zeros((n, 3, VP_BINS), np.uint8), np.zeros((n, 3)), np.zeros((n, 3)), np.full((n, 3), 255, np.uint8)
    for j, c in enumerate(P.code):
        for k, w in enumerate(VP_WINDOWS):
            q = (vps.get(c) or {}).get(str(w))
            if q:
                v = np.array(q["vol"], float)
                bins[j, k], lo[j, k], step[j, k], poc[j, k] = np.ceil(v / v.max() * 15), q["lo"], q["step"], q["poc"]
    half = (bins[..., 0::2] | (bins[..., 1::2] << 4)).astype(np.uint8)
    T = lambda x: x.T.copy()                                            # 一檔股票的資料排在一起
    return {"H": H, "L": VIEW, "days": P.ds[-VIEW:], "code": P.code, "groups": P.groups, "grp": P.grp.tolist(), "mk": P.mk.tolist(),
            "top": [round(float(x), 3) for x in top], "ix": [[round(float(x), 2) for x in P.MC[-VIEW:, m]] for m in (0, 1)], "io": [[round(float(x), 2) for x in P.MO[-H:, m]] for m in (0, 1)],
            "it": [[round(float(x), 2) for x in P.MT[-H:, m]] for m in (0, 1)], "tr": P.tr, "c": b64(T(close)), "v": b64(T(money)), "f1": b64(T(f1)), "f2": b64(T(f2)), "gap": b64(T(gap)), "vb": b64(half), "vl": b64(lo.astype("<f4")), "vs": b64(step.astype("<f4")), "vm": b64(poc)}


def record(log, P, on):
    """真實紀錄：每天把「建議、20 天」的名單存下來，之後不再改。回傳 (紀錄, 成績)。"""
    real = {d: v for d, v in (log.get("real") or {}).items()}
    real[P.ds[-1]] = [P.code[j] for j in np.flatnonzero(on[-1])]
    real = {d: real[d] for d in sorted(real)[-500:]}
    at, col, ds = {d: i for i, d in enumerate(P.ds)}, {c: j for j, c in enumerate(P.code)}, list(real)
    out, f = {"from": ds[0], "days": len(ds), "new": 0, "h": {}}, {h: P.forward(h) - COST / 100 for h in HOLDS}
    ent = [(at[b], col[c]) for a, b in zip(ds, ds[1:]) if b in at for c in set(real[b]) - set(real[a]) if c in col]
    out["new"] = len(ent)
    for h in HOLDS:
        out["h"][h] = stat(np.array([f[h][i, j] for i, j in ent], float)) if ent else stat(np.array([]))
    return real, out


def indexes(day, years=7.2):
    start = (day - pd.Timedelta(days=int(365 * years))).strftime("%Y-%m-%d")
    idx = {"上市": total_return("TAIEX", start, index_history("TAIEX", start)), "上櫃": total_return("TPEx", start, index_history("TPEx", start))}
    if idx["上市"].index[-1] < day or idx["上櫃"].index[-1] < day:
        raise RuntimeError(f"指數尚未更新到 {day:%Y-%m-%d}")
    return idx


STUDY = [(n, p) for n in (5, 10, 20, 60) for p in ("寬鬆", "建議", "嚴格")]


def safe(name, f, *a):
    """回測這類附加功能出錯時，不影響當天名單。"""
    try:
        return f(*a)
    except Exception as e:
        note("warning", f"{name}失敗：{type(e).__name__} {e}")
        return None


def studies(names, data, idx, prof, day, sig, hist, flows):
    P = Panel(names, data, idx, prof, day, sig, years=6, windows=(60,))
    P.institutions(hist, flows)
    return {**{f"{p}-{n}": study(P, n, preset(p, n)) for n, p in STUDY}, "ways": ways(P, 20)}


def run(names, data, flows, day, cache, idx, hist, sig, vps, bad=None):
    """回傳 (網頁資料, 要存回的紀錄, 每檔摘要 {代號: {g 族群, l 七盞燈, d 名單上第幾天}})。"""
    prof = cache.get("prof") or {}
    for m in ("上市", "上櫃"):
        cs = [c for c, _, k in names.values() if k == m]
        if sum(c in prof for c in cs) < len(cs) * .5:
            raise RuntimeError(f"{m}沒有族群資料")
    P = Panel(names, data, idx, prof, day, sig)
    P.institutions(hist, flows)
    c = base(NDAY)
    on, L = P.listing(NDAY, c, P.T - H), P.lights(NDAY, c)      # 和網頁一樣只從近 H 天開始算
    real, score = record(cache, P, on)
    page = {"date": day.strftime("%Y-%m-%d"), **payload(P, vps), "bad": bad or {}, "cost": round(COST, 3), "real": score,
            "insday": next((P.ds[i] for i in range(P.T - 1, -1, -1) if P.has[i].all()), None), "study": safe("多年回測", studies, names, data, idx, prof, day, sig, hist, flows)}
    each = {code: {"g": P.groups[P.grp[j]], "l": [int(x[-1, j]) for x in L], "d": int(on[-1, j])} for j, code in enumerate(P.code)}
    note("notice", f"{page['date']} 股票 {P.n} 檔，名單 {int((on[-1] > 0).sum())} 檔，新上榜 {int((on[-1] == 1).sum())} 檔，處置與注意 {len(bad or {})} 檔")
    return page, {"prof": prof, "real": real}, each


def demo(names, data, flows, day, sig, vps):
    g = np.random.default_rng(3)
    gs = ["半導體", "通信網路", "電腦及週邊", "光電", "電子零組件", "資訊服務", "生技醫療", "航運", "鋼鐵", "金融保險", "電機機械", "食品"]
    # 把近期走勢接近的排在同一族群，版圖才會有強有弱
    last = pd.Series({names[t][0]: x.c.iloc[-1] / x.c.iloc[-21] + x.c.iloc[-1] / x.c.iloc[-61] + g.normal(0, .12) for t, x in data.items()}).sort_values().index
    size = np.sort(g.choice(np.arange(3, len(last) - 3), len(gs) - 1, replace=False))
    order = g.permutation(len(gs))
    prof = {c: [gs[order[int(np.searchsorted(size, i, side="right"))]], 0] for i, c in enumerate(last)}
    r = pd.DataFrame({t: x.c for t, x in data.items()}).pct_change().fillna(0)
    idx = {}
    for m, b in (("上市", 38000), ("上櫃", 300)):
        a = r[[t for t in r if names[t][2] == m]].median(axis=1)
        c = np.exp(np.log1p(a).cumsum())
        c = c / c.iloc[-1] * b
        idx[m] = pd.DataFrame({"o": c.shift().fillna(c) * 1.0005, "c": c})
    codes = [c for c, _, _ in names.values()]
    bad = {codes[i]: "處置中" if i % 2 else "注意股" for i in range(3, len(codes), 41)}
    return run(names, data, flows, day, {"prof": prof}, idx, {}, sig, vps, bad)
