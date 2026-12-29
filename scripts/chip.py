"""策略五：籌碼選股。大盤 → 族群 → 個股 → 籌碼 四關，加上評分、四種策略、失效追蹤與驗證。
門檻照使用者的策略文件；文件沒寫死的細節在程式裡註明「自訂」。
所有報酬用還原股價；上市股比加權指數、上櫃股比櫃買指數。"""
import base64, json, re, time, zlib

import numpy as np
import pandas as pd
import requests

import inst

GROUPS = {"01": "水泥", "02": "食品", "03": "塑膠", "04": "紡織", "05": "電機機械", "06": "電器電纜", "08": "玻璃陶瓷", "09": "造紙", "10": "鋼鐵", "11": "橡膠",
          "12": "汽車", "14": "建材營造", "15": "航運", "16": "觀光餐旅", "17": "金融保險", "18": "貿易百貨", "19": "綜合", "20": "其他", "21": "化學", "22": "生技醫療",
          "23": "油電燃氣", "24": "半導體", "25": "電腦及週邊", "26": "光電", "27": "通信網路", "28": "電子零組件", "29": "電子通路", "30": "資訊服務", "31": "其他電子",
          "32": "文化創意", "33": "農業科技", "34": "電子商務", "35": "綠能環保", "36": "數位雲端", "37": "運動休閒", "38": "居家生活"}
W = {5: .30, 20: .45, 60: .25}
RS_MIN, WIN_MIN, AMT_MIN = 80, .60, 5e7
LIMIT = {"偏多": 6, "中性": 6, "保守": 3}
PLAN = {"突破": 10, "拉回": 20, "認養": 40, "補漲": 8}      # 觀察期上限（交易日）
COST = .1425 * 2 + .3 + .1 * 2                              # 手續費兩次＋交易稅＋滑價兩次，單位 %
HOLDS = (5, 10, 20)
PAST = 740                 # 回測要用的法人歷史交易日數，約 3 年
GAP = 5                    # 往前補歷史時，同一來源每次請求的最短間隔秒數
BACKFILL = 12 * 60         # 每次更新最多花幾秒往前補
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}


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


def backfill(hist, flows, days):
    """hist：{市場: {日期: 壓縮後的 {代號: [外資, 投信, 三大法人合計] 淨買超股數}}}。每次由近到遠多補一段，"-" 代表官方查無資料。"""
    days = days[-PAST:]
    res = {m: {d: v for d, v in (hist.get(m) or {}).items() if d in set(days)} for m in ("上市", "上櫃")}
    for m in res:
        for d, v in (flows.get(m) or {}).items():
            if v:
                res[m][d] = pack(v)
    end, fails = time.time() + BACKFILL, {"上市": 0, "上櫃": 0}
    err, last = {}, {"上市": 0., "上櫃": 0.}
    for d in reversed(days[:-5]):
        for m in res:
            if d in res[m] or fails[m] >= 4 or time.time() > end:
                continue
            time.sleep(max(0, last[m] + GAP - time.time()))      # 同一個來源至少間隔 GAP 秒，避免被當成濫用
            last[m] = time.time()
            try:
                v = inst.get(m, d)
                res[m][d] = pack(v) if v else "-"
                fails[m] = 0
            except Exception as e:
                fails[m] += 1
                err[m] = f"{type(e).__name__} {e}"
                time.sleep(10)
    note("warning" if err else "notice", "回測用法人天數 " + "、".join(f"{m} {len(v)}/{len(days)}" for m, v in res.items()) + ("；" + "；".join(f"{m} {e}" for m, e in err.items()) if err else ""))
    return res


def limit_up(prev):
    """漲停價：前收 ×1.1 後，依升降單位無條件捨去。"""
    p = prev * 1.1
    tick = np.select([p < 10, p < 50, p < 100, p < 500, p < 1000], [.01, .05, .1, .5, 1.], 5.)
    return np.floor(p / tick + 1e-6) * tick


class Panel:
    def __init__(self, names, data, idx, prof, flows, credit, day, hist=None):
        """names {t:(code,name,market)}；data {t:DataFrame o,h,l,c,v,a}；idx {市場: DataFrame o,c}；day 最新交易日。"""
        use = [t for t in names if t in data and names[t][0] in prof]
        one = lambda s: s if s.index.is_unique else s[~s.index.duplicated(keep="last")]
        keep = lambda k: pd.DataFrame({names[t][0]: one(data[t][k]) for t in use}).sort_index()
        C = keep("c")
        ref = idx["上市"].index
        C = C[(C.index <= day) & C.index.isin(ref) & (C.notna().sum(axis=1) > len(use) * .4)]
        self.d = C.index
        self.C, self.cols = C, C.columns
        g = lambda k: keep(k).reindex(self.d)
        A = g("a").where(lambda x: x > 0).fillna(C)
        self.O, self.V = g("o") * (A / C), g("v").fillna(0)
        self.traded = C.notna() & (self.V > 0)
        self.A = A.ffill(limit=5)
        self.name = {names[t][0]: names[t][1] for t in use}
        self.mk = pd.Series({names[t][0]: names[t][2] for t in use})[self.cols]
        self.grp = pd.Series({c: prof[c][0] for c in self.cols})
        self.shares = pd.Series({c: prof[c][1] for c in self.cols})
        I = {m: one(x).reindex(self.d).ffill() for m, x in idx.items()}
        self.ix = I["上市"]
        pick = lambda k: pd.DataFrame(np.where((self.mk == "上市").to_numpy()[None, :], I["上市"][k].to_numpy()[:, None], I["上櫃"][k].to_numpy()[:, None]), self.d, self.cols)
        self.IC, self.IO = pick("c"), pick("o")
        A, IC = self.A, self.IC
        self.r1, self.x1 = A / A.shift() - 1, A / A.shift() - IC / IC.shift()
        self.ex = {n: A / A.shift(n) - IC / IC.shift(n) for n in W}
        self.rank = {n: self._rank(self.ex[n]) for n in W}
        self.rs = sum(self.rank[n] * w for n, w in W.items()).round(6)
        self.win = (self.x1 > 0).where(self.x1.notna()).rolling(20).mean().round(6)
        self.amt = (C * self.V).fillna(0)
        self.amt20 = self.amt.rolling(20).mean()
        self.ma20 = A.rolling(20).mean()
        self.v20 = self.V.rolling(20).mean()
        self.hi60 = A.shift().rolling(59).max()                  # 突破價：前 59 日最高收盤
        line = A / IC
        self.linehi = line >= line.rolling(60).max() - 1e-12
        self.newhi = A > self.hi60
        self.up = self.r1 > 0
        self.lim = C >= limit_up(C.shift()) - 1e-6
        # 大盤
        n = self.traded.sum(axis=1)
        self.adv = (self.up & self.traded).sum(axis=1) / n
        self.above = self.ix.c > self.ix.c.rolling(20).mean()
        s = self.above.astype(int) + (self.adv > .5).astype(int)
        self.state = s.map({2: "偏多", 1: "中性", 0: "保守"})
        # 族群
        by = lambda x: x.T.groupby(self.grp).sum().T
        self.gamt = by(self.amt)
        self.share = self.gamt.div(self.gamt.sum(axis=1), axis=0)
        self.share20 = self.share.rolling(20).mean()
        self.gn = by(self.traded.astype(int))
        self.gup = by((self.up & self.traded).astype(int)) / self.gn.replace(0, np.nan)
        self.gtop = self.amt.T.groupby(self.grp).max().T / self.gamt.replace(0, np.nan)
        # 法人（股）
        ds = [x.strftime("%Y-%m-%d") for x in self.d]
        self.key = dict(zip(ds, range(len(ds))))
        self.ds = ds
        F = [np.full((len(ds), len(self.cols)), np.nan) for _ in range(3)]
        for m in ("上市", "上櫃"):
            col = np.flatnonzero((self.mk == m).to_numpy())
            cs = [self.cols[j] for j in col]
            if not cs:
                continue
            for src, conv in (((hist or {}).get(m) or {}, unpack), (flows.get(m) or {}, lambda v: {c: [a[0] - a[1], a[2] - a[3], a[0] - a[1] + a[2] - a[3] + a[4] - a[5]] for c, a in v.items()})):
                for dd, raw in src.items():
                    i = self.key.get(dd)
                    tab = conv(raw) if i is not None and raw else None
                    if tab:
                        a = np.array([tab.get(c, (0,) * 3) for c in cs], float)
                        for k in range(3):
                            F[k][i, col] = a[:, k]
        df = lambda a: pd.DataFrame(a, self.d, self.cols)
        self.f, self.t = df(F[0]), df(F[1])
        self.net = df(F[2])
        self.f5, self.t5, self.n5 = (x.rolling(5).sum() for x in (self.f, self.t, self.net))
        v5 = self.V.rolling(5).sum().replace(0, np.nan)
        self.conc = self.n5 / v5
        both = lambda x: pd.concat([x.loc[:, (self.mk == m).to_numpy()].notna().any(axis=1) for m in idx if (self.mk == m).any()], axis=1).all(axis=1)
        self.fresh, self.full = both(self.net), both(self.net) & both(self.f5)      # 上市、上櫃都公布才算數
        self.tr5 = self.t5 / v5
        self.gnet = by((self.net * C).fillna(0)).where(by(self.net.notna().astype(int)) > 0)
        med = (self.ex[20].where(self.traded)).T.groupby(self.grp).median().T * 100      # 族群 20 日贏大盤多少（成員中位數）
        self.rotx, self.roty = med, (self.share / self.share20 - 1) * 100
        self.credit = credit
        self.prof = prof

    @staticmethod
    def _rank(x):
        r, n = x.rank(axis=1), x.notna().sum(axis=1)
        return (1 + 98 * r.sub(1).div((n - 1).replace(0, np.nan), axis=0)).round()

    def group_gate(self, i):
        g = pd.DataFrame({"share": self.share.iloc[i], "avg": self.share20.iloc[i], "net": self.gnet.iloc[i], "up": self.gup.iloc[i], "n": self.gn.iloc[i], "top": self.gtop.iloc[i], "amt": self.gamt.iloc[i]})
        g["c1"], g["c2"], g["c3"] = g.share > g.avg, g.net > 0, g.up > .5
        g["k"] = g.c1.astype(int) + g.c2.astype(int) + g.c3.astype(int)
        g["single"] = g.top > .7
        g["ok"] = (g.k >= 2) & ~g.single
        return g

    def day(self, i):
        """第 i 天收盤後的判定，只用到當天為止的資料。"""
        g, row = self.group_gate(i), lambda x: x.iloc[i]
        st = self.state.iloc[i]
        x = pd.DataFrame({"grp": self.grp, "rs": row(self.rs), "win": row(self.win), "amt20": row(self.amt20), "f5": row(self.f5), "t5": row(self.t5), "conc": row(self.conc),
                          "traded": row(self.traded)})
        x["g2"] = x.grp.map(g.ok) & x.traded
        x["g3"] = (x.rs >= RS_MIN) & (x.win >= WIN_MIN) & (x.amt20 >= AMT_MIN)
        x["has"] = row(self.f5).notna() & row(self.net).notna()
        x["g4"] = ((x.f5 > 0) | (x.t5 > 0)) & (x.conc > 0)
        x["ok"] = x.g2 & x.g3 & x.g4
        # 評分（各項 0～100；文件只給權重，細項為自訂）
        pct = lambda s: s.rank(pct=True) * 100
        lo, hi = self.A.iloc[max(0, i - 59):i + 1].min(), self.A.iloc[max(0, i - 59):i + 1].max()
        pos = (row(self.A) - lo) / (hi - lo).replace(0, np.nan) * 100
        w = slice(max(0, i - 19), i + 1)
        upv = (self.V.iloc[w].where(self.up.iloc[w], 0)).sum() / self.V.iloc[w].sum().replace(0, np.nan) * 100
        med = x.rs.groupby(x.grp).median()
        gs = g.k / 3 * 50 + med.rank(pct=True).reindex(g.index) * 50
        x["s1"], x["s2"], x["s3"], x["s4"] = x.rs, pct(x.conc), x.grp.map(gs), (pos + upv) / 2
        raw = .35 * x.s1 + .30 * x.s2 + .20 * x.s3 + .15 * x.s4
        e20 = self.x1.iloc[w]
        tot, one = e20.sum(), e20.max()
        x["p1"] = row(self.lim) & (row(self.net) < 0)
        x["p2"] = (tot > 0) & (one >= tot * .5)
        x["score"] = raw - 10 * x.p1 - 10 * x.p2
        x["hot"] = row(self.A) > row(self.ma20) * 1.15
        p = x[x.ok].sort_values(["score", "rs"], ascending=False, kind="stable")
        return st, g, x, p

    def leaders(self, i, x):
        """市值、資金、股價三種龍頭。股價龍頭（自訂）：當天創 60 日新高或漲停者優先，再比大盤下跌日的平均超額報酬。"""
        w = slice(max(0, i - 19), i + 1)
        down = (self.IC.iloc[w] < self.IC.shift().iloc[w])
        hard = self.x1.iloc[w].where(down).mean().fillna(-1)
        att = (self.newhi.iloc[i] | self.lim.iloc[i]).astype(float) * 10 + hard
        cap = self.C.iloc[i].ffill() * self.shares
        out = {}
        for gname, cs in self.grp.groupby(self.grp).groups.items():
            cs = [c for c in cs if self.traded.iloc[i][c]]
            if cs:
                out[gname] = {"cap": cap[cs].idxmax() if cap[cs].max() > 0 else None, "amt": self.amt.iloc[i][cs].idxmax(), "px": att[cs].idxmax()}
        return out

    def tags(self, i, code, st, g, x, lead):
        """符合哪些策略。保守時只觀察，不啟用。"""
        if st == "保守":
            return []
        out, v = [], lambda p: p.iloc[i][code]
        if st == "偏多" and v(self.newhi) and v(self.linehi) and v(self.V) >= 1.5 * v(self.v20):
            out.append("突破")
        near = abs(v(self.A) / v(self.ma20) - 1) <= .03                                  # 自訂：離 20 日線 3% 內
        if self.ex[20].iloc[i][code] > 0 and self.ex[60].iloc[i][code] > 0 and v(self.V) < v(self.v20) and near and v(self.n5) >= 0 and not v(self.newhi):
            out.append("拉回")
        t = self.t[code].iloc[max(0, i - 4):i + 1]
        prev = self.tr5.iloc[i - 5][code] if i >= 5 else np.nan
        if len(t) == 5 and (t > 0).all() and v(self.tr5) > (prev if prev == prev else 0) and self.A.iloc[i][code] / self.A.iloc[i - 20][code] - 1 < .15:   # 自訂：20 日漲幅未滿 15%
            out.append("認養")
        gn = x.grp[code]
        L = lead.get(gn, {})
        if st == "偏多" and g.up[gn] > .5 and any(self.newhi.iloc[i][c] for c in {L.get("amt"), L.get("px")} if c):
            peers = x[(x.grp == gn) & x.traded].rs.sort_values(ascending=False).index[:3]
            if code in peers[1:3] and i >= 5 and v(self.rs) > self.rs.iloc[i - 5][code]:
                out.append("補漲")
        return out

    def broken(self, i0, i1, code, tags):
        """從第 i0 天入選後，到第 i1 天為止第一個觸發的失效條件；多種策略時以先觸發者為準。"""
        A, m = self.A[code], self.ma20[code]
        gn = self.grp[code]
        for j in range(i0 + 1, i1 + 1):
            if "突破" in tags and A.iloc[j] < self.hi60[code].iloc[i0]:
                return j, "跌回突破價之下"
            n3, t3 = self.net[code].iloc[j - 2:j + 1], self.t[code].iloc[j - 2:j + 1]
            if "拉回" in tags and A.iloc[j] < m.iloc[j] and (n3 < 0).all():
                return j, "跌破 20 日線且法人連賣 3 日"
            if "認養" in tags and (t3 < 0).all():
                return j, "投信連賣 3 日"
            if "認養" in tags and j - i0 == 20 and A.iloc[j] <= A.iloc[i0]:
                return j, "20 日內沒有表現"
            if "補漲" in tags and self.share.iloc[j][gn] <= self.share20.iloc[j][gn]:
                return j, "族群成交占比跌回均值"
            if "補漲" in tags:
                top = self.amt[[c for c in self.cols if self.grp[c] == gn]].iloc[i0].idxmax()
                if self.A[top].iloc[j] < self.ma20[top].iloc[j]:
                    return j, "龍頭轉弱（跌破 20 日線）"
        return None

    # ---------- 驗證 ----------
    def forward(self, i, h):
        """隔日開盤買、第 h 個交易日收盤賣，減同期所屬指數。"""
        return (self.A.iloc[i + h] / self.O.iloc[i + 1]) - (self.IC.iloc[i + h] / self.IO.iloc[i + 1])

    def long_test(self, years=3):
        """只用價格的部分（大盤＋個股關卡、RS 分數）可以回測較久。每 5 個交易日取樣一次。"""
        n, days = len(self.d), []
        res = {}
        start = max(80, n - int(245 * years))
        cut = n - 245
        base = (self.amt20 >= AMT_MIN)
        for h in HOLDS:
            acc = {k: {"前段": [], "近一年": []} for k in ("high", "low", "gate")}
            for i in range(start, n - h, 5):
                f = self.forward(i, h) * 100
                ok, rs = base.iloc[i] & f.notna(), self.rs.iloc[i]
                part = "近一年" if i >= cut else "前段"
                sel = {"high": ok & (rs >= 80), "low": ok & (rs <= 20), "gate": ok & (rs >= 80) & (self.win.iloc[i] >= WIN_MIN) & (self.state.iloc[i] != "保守")}
                for k, s in sel.items():
                    if s.sum() >= 5:
                        acc[k][part].append(float(f[s].mean()))
            res[str(h)] = {k: {p: {"n": len(v), "avg": round(float(np.mean(v)), 2) if v else None, "win": round(float(np.mean(np.array(v) > 0)), 3) if v else None} for p, v in d.items()} for k, d in acc.items()}
        return {"from": self.ds[start], "cut": self.ds[max(cut, start)], "h": res}

    def backtest(self, log, quint):
        """完整四關的回測。每天把資金分成 HOLD 份，各持有 10 個交易日；沒有名單的那份放現金。"""
        hold, n = 10, len(self.d)
        idx = sorted(self.key[d] for d in log if self.key[d] + 1 < n)
        if len(idx) < 20:
            return None
        first, sel = idx[0], {self.key[d]: [c for c, *_ in e["p"] if c in self.cols] for d, e in log.items()}
        A, O = self.A, self.O
        r0 = (A / O - 1)                       # 進場日：開盤買到收盤
        day_ret, bench = [], []
        IX = self.ix
        for j in range(first + 1, n):
            tot = 0.
            for i in range(max(first, j - hold), j):
                cs = sel.get(i) or []
                if cs:
                    f = (r0 if i + 1 == j else self.r1).iloc[j][cs].dropna()
                    if len(f):
                        tot += (float(f.mean()) - (COST / 100 if j == i + hold else 0)) / hold
            day_ret.append(tot)
            bench.append(float(IX.c.iloc[j] / (IX.o.iloc[j] if j == first + 1 else IX.c.iloc[j - 1]) - 1))
        a, b = np.cumprod(1 + np.array(day_ret)), np.cumprod(1 + np.array(bench))
        dd = lambda x: float((1 - x / np.maximum.accumulate(np.r_[1, x])[1:]).max())
        ds = self.ds[first + 1:]
        years = {}
        for k, y in enumerate(d[:4] for d in ds):
            years.setdefault(y, []).append(k)
        prod = lambda v, ks: float(np.prod(1 + np.array(v)[ks]) - 1)
        step = max(1, len(ds) // 240)
        keep = sorted(set(range(0, len(ds), step)) | {len(ds) - 1})
        q = {}
        cut = self.ds[max(0, n - 245)]
        for h in HOLDS:
            q[str(h)] = {}
            for part, ok in (("前段", lambda d: d < cut), ("近一年", lambda d: d >= cut)):
                v = [x[str(h)] for d, x in quint.items() if ok(d) and str(h) in x]
                q[str(h)][part] = {"n": len(v), "hi": round(float(np.mean([z[0] for z in v])), 2) if v else None, "lo": round(float(np.mean([z[1] for z in v])), 2) if v else None}
        return {"from": ds[0], "to": ds[-1], "days": len(idx), "want": PAST, "cut": cut, "ret": round((a[-1] - 1) * 100, 1), "bench": round((b[-1] - 1) * 100, 1), "dd": round(dd(a) * 100, 1), "bdd": round(dd(b) * 100, 1),
                "years": [[y, round(prod(day_ret, ks) * 100, 1), round(prod(bench, ks) * 100, 1), len(ks)] for y, ks in years.items()], "empty": sum(not sel[i] for i in idx),
                "t": [ds[k] for k in keep], "a": [round((a[k] - 1) * 100, 2) for k in keep], "b": [round((b[k] - 1) * 100, 2) for k in keep], "q": q}

    def log_test(self, log):
        """每日名單的後續表現。"""
        out = {}
        for h in HOLDS:
            r = {"回推": [], "實際": []}
            for d, e in log.items():
                i = self.key.get(d)
                if i is None or i + h >= len(self.d):
                    continue
                f = self.forward(i, h) * 100
                r[e["src"]] += [float(f[c]) for c, *_ in e["p"] if c in f.index and f[c] == f[c]]
            out[str(h)] = {k: {"n": len(v), "avg": round(float(np.mean(v)), 2) if v else None, "net": round(float(np.mean(v)) - COST, 2) if v else None,
                               "win": round(float(np.mean(np.array(v) > 0)), 3) if v else None} for k, v in r.items()}
        return out


def safe(name, f, *a):
    """回測、驗證這類附加功能出錯時，不影響當天名單。"""
    try:
        return f(*a)
    except Exception as e:
        note("warning", f"{name}失敗：{type(e).__name__} {e}")
        return None


def result(P, log):
    """回傳 (網頁資料, 新的名單紀錄, 每檔摘要)。"""
    n = len(P.d) - 1
    log = {d: v for d, v in log.items() if d in P.key and v["src"] == "實際"}      # 回推的每次重算，規則才會一致
    fresh = bool(P.fresh.iloc[n])
    quint = {}
    # 有法人資料的日子全部用同一套規則回推；已有實際記錄的日子保留當時名單；當天以最後一次更新為準
    for i in range(80, n + 1):
        d = P.ds[i]
        if not P.full.iloc[i]:
            continue
        st, g, x, p = P.day(i)
        if i % 5 == 0:                       # 總分前 20% 和後 20% 的後續差異
            u = x[x.traded & (x.amt20 >= AMT_MIN) & x.score.notna()].score
            if len(u) >= 25:
                hi, lo = u.index[u >= u.quantile(.8)], u.index[u <= u.quantile(.2)]
                quint[d] = {str(h): [float((P.forward(i, h)[z] * 100).mean()) for z in (hi, lo)] for h in HOLDS if i + h <= n}
        if d in log and i != n:
            continue
        lead = P.leaders(i, x)
        log[d] = {"src": "實際" if i == n else "回推", "m": st, "p": [[c, round(float(p.score[c]), 1), P.tags(i, c, st, g, x, lead)] for c in p.index[:LIMIT[st]]]}
    log = {d: log[d] for d in sorted(log)}
    st, g, x, p = P.day(n)
    if not P.full.iloc[n]:
        p, x["has"] = p.iloc[:0], False
    lead = P.leaders(n, x)
    day = P.ds[n]
    R = lambda v, k=1: None if v is None or v != v else round(float(v), k)
    lots = lambda v: None if v != v else int(round(v / 1000))
    def margin5(c):
        tab = (P.credit or {}).get(P.mk[c]) or {}
        a, b = tab.get(day, {}).get(c), tab.get(P.ds[n - 5], {}).get(c)
        return (a[0] / b[0] - 1) if a and b and b[0] else None
    cand = []
    for k, c in enumerate(p.index[:30]):
        q, m5 = p.loc[c], margin5(c)
        L = lead.get(q.grp, {})
        warn = []
        if q.p1: warn.append("漲停但法人賣超，扣 10 分")
        if q.p2: warn.append("超額報酬過半來自同一天，扣 10 分")
        if q.hot: warn.append("過熱：高於 20 日線 15% 以上，不追價")
        if m5 is not None and m5 > .10 and P.n5.iloc[n][c] < 0: warn.append("籌碼轉差：融資 5 日增加逾 10%，法人卻賣超")
        cand.append({"code": c, "name": P.name[c], "grp": q.grp, "in": k < LIMIT[st], "score": R(q.score), "s": [R(q[z], 0) for z in ("s1", "s2", "s3", "s4")], "rs": R(q.rs, 0), "win": R(q.win * 100, 0),
                     "f5": lots(q.f5), "t5": lots(q.t5), "conc": R(q.conc * 100, 2), "amt20": R(q.amt20 / 1e8, 2), "tags": P.tags(n, c, st, g, x, lead) if k < LIMIT[st] else [], "warn": warn,
                     "hot": bool(q.hot), "close": R(P.C.iloc[n][c], 2), "ma20": R(P.ma20.iloc[n][c] * P.C.iloc[n][c] / P.A.iloc[n][c], 2), "brk": R(P.hi60.iloc[n][c] * P.C.iloc[n][c] / P.A.iloc[n][c], 2),
                     "m5": R(m5 * 100) if m5 is not None else None, "lead": [t for t, kk in (("市值龍頭", "cap"), ("資金龍頭", "amt"), ("股價龍頭", "px")) if L.get(kk) == c]})
    base = x[x.traded]
    funnel = [["全部有交易", len(base)], ["族群轉強", int(base.g2.sum())], ["個股跑贏大盤", int((base.g2 & base.g3).sum())], ["法人買進", int(base.ok.sum())], ["今日名單", min(len(p), LIMIT[st])]]
    # 移出名單
    keys, out = list(log), []
    if len(keys) > 1:
        now = {c for c, *_ in log[keys[-1]]["p"]}
        for c, *_ in log[keys[-2]]["p"]:
            if c not in now and c in x.index:
                q = x.loc[c]
                why = [w for w, bad in (("族群不再轉強", not q.g2), ("個股強度不足", not q.g3), ("法人未買進", not q.g4)) if bad] or ["排名落到名單外"]
                out.append({"code": c, "name": P.name[c], "why": "、".join(why)})
    # 追蹤：同一檔連續入選只算第一次
    track, seen = [], {}
    for d in sorted(log):
        i = P.key[d]
        for c, sc, tg in log[d]["p"]:
            if not tg or c not in P.cols or n - i > 40 or (c in seen and i <= seen[c]):
                continue
            life = max(PLAN[t] for t in tg)
            end = min(n, i + life)
            b = P.broken(i, end, c, tg)
            j = b[0] if b else end
            seen[c] = j
            entry = P.O.iloc[i + 1][c] if i + 1 <= n else np.nan
            ret = P.A.iloc[j][c] / entry - 1 if entry == entry and j > i else None
            ir = P.IC.iloc[j][c] / P.IO.iloc[i + 1][c] - 1 if ret is not None else None
            track.append({"d": d, "code": c, "name": P.name[c], "tags": tg, "src": log[d]["src"], "st": "失效" if b else "觀察期滿" if n - i >= life else "有效", "why": b[1] if b else "", "end": P.ds[j] if j > i else None,
                          "ret": R(ret * 100, 2) if ret is not None else None, "ex": R((ret - ir) * 100, 2) if ret is not None else None})
    track = track[::-1][:60]
    gl = []
    for gname, q in g.sort_values(["ok", "k", "amt"], ascending=False).iterrows():
        if q.n < 3:
            continue
        L = lead.get(gname, {})
        nm = lambda c: f"{c} {P.name[c]}" if c else None
        gl.append({"g": gname, "n": int(q.n), "share": R(q.share * 100, 2), "avg": R(q.avg * 100, 2), "net": R(q.net / 1e8, 2), "up": R(q.up * 100, 0), "c": [bool(q.c1), None if q.net != q.net else bool(q.c2), bool(q.c3)],
                   "ok": bool(q.ok), "single": bool(q.single), "top": R(q.top * 100, 0), "money": R(q.amt / 1e8, 2), "rot": [[R(P.rotx.iloc[z][gname], 2), R(P.roty.iloc[z][gname], 2)] for z in range(n - 5, n + 1)], "cap": nm(L.get("cap")), "amt": nm(L.get("amt")), "px": nm(L.get("px"))})
    # 規則寫成的盤後重點
    rep = []
    sg = [a["g"] for a in gl if a["single"]]
    out_f = [a["g"] for a in gl if a["c"][0] and a["c"][1] is False][:4]
    if sg: rep.append("單一個股行情，不算全族群轉強：" + "、".join(sg[:5]))
    if out_f: rep.append("成交變熱但法人賣超，可能有人出貨：" + "、".join(out_f))
    near = base[base.g3 & ~base.g4 & base.has].sort_values("rs", ascending=False).index[:5]
    if len(near): rep.append("很強但法人沒有買進：" + "、".join(f"{c} {P.name[c]}" for c in near))
    lm = base[base.p1].index[:5]
    if len(lm): rep.append("漲停但法人賣超：" + "、".join(f"{c} {P.name[c]}" for c in lm))
    turn = [c for c in base.index[(base.rs >= RS_MIN) & (P.n5.iloc[n][base.index] < 0)] if (margin5(c) or 0) > .10][:5]
    if turn: rep.append("籌碼轉差（融資增、法人賣）：" + "、".join(f"{c} {P.name[c]}" for c in turn))
    cm = {m: day in ((P.credit or {}).get(m) or {}) for m in ("上市", "上櫃")}
    page = {"date": day, "stage": "初版" if not fresh else "完整" if all(cm.values()) else "法人版", "fresh": fresh, "credit": all(cm.values()), "state": st, "above": bool(P.above.iloc[n]), "ix": R(P.ix.c.iloc[n], 2), "ma": R(P.ix.c.iloc[n - 19:].mean(), 2),
            "adv": R(P.adv.iloc[n] * 100, 0), "max": LIMIT[st], "funnel": funnel, "cand": cand, "out": out, "groups": gl, "track": track, "rep": rep, "test": safe("RS 驗證", P.long_test), "log": safe("名單表現", P.log_test, log), "bt": safe("回測", P.backtest, log, quint),
            "days": [sum(v["src"] == k for v in log.values()) for k in ("回推", "實際")], "cost": round(COST, 3)}
    each = {}
    for c in x.index:
        q = x.loc[c]
        if q.rs == q.rs:
            each[c] = {"g": q.grp, "rs": [R(q.rs, 0)] + [R(P.rank[k].iloc[n][c], 0) for k in W], "w": R(q.win * 100, 0), "a": R(q.amt20 / 1e8, 2), "k": [bool(q.g2), bool(q.rs >= RS_MIN), bool(q.win >= WIN_MIN), bool(q.amt20 >= AMT_MIN),
                       bool(q.f5 > 0 or q.t5 > 0) if q.has else None, bool(q.conc > 0) if q.has else None], "sc": R(q.score), "m": R(P.amt.iloc[n][c] / 1e8, 2), "z": [int(g.k[q.grp]), bool(g.single[q.grp]), bool(q.traded), R(q.conc * 100, 4) if q.has else None, R(q.s2, 3), R(q.s3, 3), R(q.s4, 3), 10 * int(q.p1) + 10 * int(q.p2), bool(q.hot), R(q.rs, 4), R(q.win * 100, 3), R(q.amt20 / 1e8, 5)]}
    return page, {d: v for d, v in log.items() if v["src"] == "實際"}, each


def indexes(day):
    start = (day - pd.Timedelta(days=int(365 * 4))).strftime("%Y-%m-%d")
    idx = {"上市": index_history("TAIEX", start), "上櫃": index_history("TPEx", start)}
    if idx["上市"].index[-1] < day or idx["上櫃"].index[-1] < day:
        raise RuntimeError(f"指數尚未更新到 {day:%Y-%m-%d}")
    return idx


def run(names, data, flows, credit, day, cache, idx, hist):
    prof = cache.get("prof") or {}
    for m in ("上市", "上櫃"):
        cs = [c for c, _, k in names.values() if k == m]
        if sum(c in prof for c in cs) < len(cs) * .5:
            raise RuntimeError(f"{m}沒有族群資料")
    page, log, each = result(Panel(names, data, idx, prof, flows, credit, day, hist), cache.get("log") or {})
    page["hist"] = {m: sum(x != "-" for x in (hist.get(m) or {}).values()) for m in ("上市", "上櫃")}
    return page, {"prof": prof, "log": log}, each


def demo(names, data, flows, credit, day):
    g = np.random.default_rng(3)
    gs = ["半導體", "通信網路", "電腦及週邊", "光電", "電子零組件", "資訊服務", "生技醫療", "航運", "鋼鐵", "金融保險", "電機機械", "食品"]
    prof = {c: [gs[int(g.integers(0, len(gs)))], float(g.uniform(5e7, 3e9))] for c, _, _ in names.values()}
    r = pd.DataFrame({t: x.c for t, x in data.items()}).pct_change().fillna(0)
    idx = {}
    for m, base in (("上市", 38000), ("上櫃", 300)):
        a = r[[t for t in r if names[t][2] == m]].median(axis=1)
        c = np.exp(np.log1p(a).cumsum())
        c = c / c.iloc[-1] * base
        idx[m] = pd.DataFrame({"o": c.shift().fillna(c) * 1.0005, "c": c})
    return result(Panel(names, data, idx, prof, flows, credit, day), {})
