"""策略六「權證追蹤」：每檔權證當天投資人淨買多少，再加總到標的股票。
來源：證交所 T86、MI_INDEX；櫃買中心三大法人、每日行情；權證條件來自兩邊的基本資料。
投資人淨買＝發行券商（自營商避險）賣出－買進，也就是避險買賣超的相反數，所以是推算值。
歷史存在網站自己的加密檔 data/wrhist.json，每次只補缺的日子。"""
import base64, json, re, threading, time
from pathlib import Path

import numpy as np
import requests

KEEP = 150                  # 保留幾個交易日
SHORT = 12                  # 成交額、認售只給網頁最近幾天
BUDGET = 5 * 60             # 補歷史最多花幾秒，沒補完下次再補（平常一天約 1 分鐘）
NEED = 26                   # 少於這麼多天就還不能判斷「平常」
SEED = Path(__file__).resolve().parent.parent / "seed" / "wrhist.json"
MK = ("上市", "上櫃")

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
TW, TP = "https://www.twse.com.tw/rwd/zh/", "https://www.tpex.org.tw/www/zh-tw/"
# 一列權證：代號, 名稱, 標的代號, 購1/售-1, 投資人淨買股數, 其他法人淨買股數, 成交股數, 成交金額, 成交筆數, 收盤價
COLS = ("code", "name", "und", "side", "net", "oth", "vol", "amt", "cnt", "close")


def num(s):
    s = re.sub(r"[,\s]", "", str(s))
    try:
        return float(s)
    except ValueError:
        return 0.0


def get(url, tries=5, wait=3):
    """官方網站抓太快會被擋，所以每次都停一下；失敗時越等越久。"""
    for k in range(tries):
        try:
            q = requests.get(url, headers=UA, timeout=120)
            q.raise_for_status()
            j = q.json()
            time.sleep(wait)
            return j
        except Exception as e:
            err = e
            time.sleep(15 * (k + 1) ** 2)
    raise err


def roc(day):
    y, m, d = day.split("-")
    return int(y) - 1911, m, d


def twse(day, get=get):
    d8, (y, m, d) = day.replace("-", ""), roc(day)
    t = get(f"{TW}fund/T86?date={d8}&selectType=ALL&response=json")
    if t.get("stat") != "OK" or t.get("date") != d8:
        return None
    F = [f.replace(" ", "") for f in t["fields"]]
    if len(F) != 19 or "避險" not in F[15] or "避險" not in F[17]:
        raise ValueError("證交所法人欄位格式改變")
    H = {}
    for r in t["data"]:
        b, s, n = num(r[15]), num(r[16]), num(r[17])
        if b - s != n:
            raise ValueError("證交所避險買賣超核對不符")
        H[str(r[0]).strip()] = (-n, num(r[18]) - n)
    out = []
    for kind, side, word in (("0999", 1, "認購權證"), ("0999P", -1, "認售權證")):
        j = get(f"{TW}afterTrading/MI_INDEX?date={d8}&type={kind}&response=json")
        ts = [x for x in j.get("tables") or [] if word in (x.get("title") or "") and x.get("data") and "標的代號" in x.get("fields", [])]
        if j.get("stat") != "OK" or not ts:
            raise ValueError(f"證交所{word}行情沒有資料")
        if f"{y}年{m}月{d}日" not in ts[0]["title"]:
            raise ValueError("證交所行情日期不符")
        f = ts[0]["fields"]
        c, n, v, k, a, p, u, w = (f.index(x) for x in ("證券代號", "證券名稱", "成交股數", "成交筆數", "成交金額", "收盤價", "標的代號", "標的名稱"))
        for r in ts[0]["data"]:
            code = str(r[c]).strip()
            h = H.get(code, (0.0, 0.0))
            if num(r[v]) or h[0]:
                out.append([code, str(r[n]).strip(), str(r[u] or "").strip() or "?" + str(r[w] or "").strip(), side, h[0], h[1], num(r[v]), num(r[a]), num(r[k]), num(r[p])])
    return out      # 標的代號空白時記成「?名稱」，彙整時再用名稱找


def tpex(day, get=get):
    y, m, d = roc(day)
    q = f"{day[:4]}%2F{m}%2F{d}"
    t = (get(f"{TP}insti/dailyTrade?type=Daily&sect=WW&date={q}&response=json").get("tables") or [{}])[0]
    if t.get("date") != f"{y}/{m}/{d}" or not t.get("data"):
        return None
    if len(t["fields"]) != 24 or "合計" not in t["fields"][23]:
        raise ValueError("櫃買法人欄位格式改變")
    H = {}
    for r in t["data"]:
        n = num(r[19])
        if num(r[17]) - num(r[18]) != n or n + num(r[16]) != num(r[22]):
            raise ValueError("櫃買避險買賣超核對不符")
        H[str(r[0]).strip()] = (-n, num(r[23]) - n)
    t = (get(f"{TP}afterTrading/dailyQuotes?date={q}&id=&response=json").get("tables") or [{}])[0]
    if t.get("date") != f"{y}/{m}/{d}" or not t.get("data"):
        raise ValueError("櫃買行情沒有資料")
    f = t["fields"]
    v, a, k, p = (f.index(x) for x in ("成交股數", "成交金額(元)", "成交筆數", "收盤"))
    names = {str(r[0]).strip(): r[1].strip() for r in t["data"] if re.fullmatch(r"[0-9]\d{3}", str(r[0]).strip())}
    look, out = lookup(names), []
    for r in t["data"]:
        code, name = str(r[0]).strip(), r[1].strip()
        if not re.fullmatch(r"7\d{4}[\dA-Z]", code) or not re.search("[購售]", name[-3:]):
            continue
        h = H.get(code, (0.0, 0.0))
        if num(r[v]) or h[0]:
            out.append([code, name, look(name), -1 if "售" in name[-3:] else 1, h[0], h[1], num(r[v]), num(r[a]), num(r[k]), num(r[p])])
    return out


ALIAS = {"緯軟": "4953", "藏壽司": "2754"}      # 權證用的簡稱和官方簡稱不同的


def lookup(names):
    """用權證名稱反查標的代號：標的簡稱＋發行商2字＋到期2字＋購/售＋序號2字。對不準的寧可留空。"""
    norm = lambda s: re.sub(r"(-KY|-DR|-創|[*\s])", "", s)
    full = {norm(n): c for c, n in names.items()}
    memo = {}
    def find(name):
        u = norm(name[:-7])
        if u not in memo:
            a = [c for n, c in full.items() if n.startswith(u)] if len(u) >= 2 else []
            b = [c for n, c in full.items() if len(n) >= 2 and u.startswith(n)] if not a else []
            memo[u] = full.get(u) or ALIAS.get(u) or (a[0] if len(a) == 1 else b[0] if len(b) == 1 and len(u) >= 4 else "")
        return memo[u]
    return find


# ---------- 加總、歷史 ----------
def note(kind, text):
    """GitHub 執行頁面的公開註記。只寫筆數和錯誤類型，不寫股票資料。"""
    print(f"::{kind} title=策略六::" + re.sub(r"\s+", " ", str(text))[:400])


def total(rows):
    """[[權證…]] → {股票代號: [認購淨買, 認購成交, 認售淨買, 認售成交]}，單位萬元。"""
    res = {}
    for code, name, und, side, net, oth, vol, amt, cnt, close in rows:
        if not re.fullmatch(r"[1-9]\d{3}", und or ""):
            continue                                     # 指數、ETF 的權證不列入
        v = res.setdefault(und, [0.0] * 4)
        k = 0 if side > 0 else 2
        v[k] += net * (amt / vol if vol else close) / 1e4
        v[k + 1] += amt / 1e4
    return {c: [round(x) for x in v] for c, v in res.items()}


def best(rows, top=5):
    """每檔股票當天買賣最多的權證：{股票: [[權證代號, 名稱, 淨買萬元, 購1售-1, 收盤價]]}"""
    res = {}
    for code, name, und, side, net, oth, vol, amt, cnt, close in rows:
        v = round(net * (amt / vol if vol else close) / 1e4, 1)
        if re.fullmatch(r"[1-9]\d{3}", und or "") and abs(v) >= 1:
            res.setdefault(und, []).append([code, name, v, side, close])
    return {c: sorted(v, key=lambda x: -abs(x[2]))[:top] for c, v in res.items()}


def ymd(s):
    """民國或西元日期 → 2027-03-15；看不懂就空白。"""
    n = re.sub(r"\D", "", str(s or ""))
    if len(n) in (6, 7):
        n = str(int(n[:-4]) + 1911) + n[-4:]
    return f"{n[:4]}-{n[4:6]}-{n[6:]}" if len(n) == 8 and "1990" < n[:4] < "2100" and "00" < n[4:6] <= "12" and "00" < n[6:] <= "31" else ""


def terms(want, get=get):
    """履約價與最後交易日。want：要查的權證代號。抓不到時網頁顯示「無」。"""
    res = {}
    for u in ("https://openapi.twse.com.tw/v1/opendata/t187ap37_L", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap37_O"):
        try:
            for r in get(u, tries=2):
                c = str(r.get("權證代號") or "").strip()
                if c in want:
                    k = next((x for x in r if x.startswith("最新履約價格")), None)
                    res[c] = [num(r.get(k)) or None, ymd(r.get("最後交易日"))]
        except Exception as e:
            note("warning", f"權證履約價資料沒有抓到：{type(e).__name__}")
    return res


def update(hist, days, names, budget=BUDGET, src=None):
    """補上缺的交易日（新到舊）。hist {市場: {日期: {股票: [4 個數字]}}, "det": {日期, 每檔權證}}"""
    src = src or {"上市": twse, "上櫃": tpex}
    days = days[-KEEP:]
    res = {m: {d: v for d, v in (hist.get(m) or {}).items() if d in days} for m in MK}
    find, last, end, err = lookup(names), {}, time.time() + budget, {}
    old = hist.get("det") or {}
    redo = old.get("date") != days[-1]

    def work(m):
        bad = 0
        for d in reversed(days):
            if d in res[m] and not (redo and d == days[-1]) or bad >= 3 or time.time() > end:
                continue
            try:
                rows = src[m](d)
                if rows is None and d < days[-5]:
                    res[m][d] = {}                        # 休市日（股價來源偶爾多一天），記下來不再重抓
                    continue
                if not rows:
                    raise ValueError("還沒公布")
                for r in rows:
                    if not r[2] or r[2][0] == "?":
                        r[2] = find(r[1])
                v = total(rows)
                if len(v) < 20:
                    raise ValueError(f"只有 {len(v)} 檔")
                res[m][d], bad = v, 0
                if d == days[-1]:
                    last[m] = rows
                    err[m + "對不到"] = sum(not r[2] for r in rows)
            except Exception as e:
                bad += 1
                err.setdefault(m, f"{d[5:]} {type(e).__name__} {str(e)[:40]}")
                print("權證", m, d, type(e).__name__, str(e)[:80])

    ts = [threading.Thread(target=work, args=(m,)) for m in MK]
    [t.start() for t in ts], [t.join() for t in ts]
    res = {m: dict(sorted(v.items())) for m, v in res.items()}
    res["det"] = old
    if len(last) == 2:
        b = {**best(last["上市"]), **best(last["上櫃"])}
        t = terms({x[0] for v in b.values() for x in v})
        res["det"] = {"date": days[-1], "v": {c: [[x[1], x[2], x[3], *(t.get(x[0]) or [None, ""])] for x in v] for c, v in b.items()}}
    return res, err


# ---------- 計算（規則和 docs/index.html 的策略六相同，改一邊要改另一邊） ----------
def table(hist):
    """兩個市場都有資料的日子排成「日期 × 股票」。"""
    days = sorted(d for d in set(hist["上市"]) & set(hist["上櫃"]) if hist["上市"][d] and hist["上櫃"][d])
    code = sorted({c for m in MK for d in days[-60:] for c in hist[m][d]})
    at, X = {c: j for j, c in enumerate(code)}, np.zeros((3, len(days), len(code)))
    for i, d in enumerate(days):
        for m in MK:
            for c, v in hist[m][d].items():
                if c in at:
                    X[:, i, at[c]] += v[:3]
    return days, code, X


def times(net):
    """當天淨買是前 20 天平均大小的幾倍；平均最少當成 50 萬，避免冷門股失真。"""
    a = np.abs(net)
    b = np.array([a[i - 20:i].mean(0) if i >= 20 else np.full(a.shape[1], np.nan) for i in range(len(a))])
    return net / np.maximum(b, 50)


def state(net, x):
    """最新一天的狀態：0 一般、1 剛爆買、2 連續買、3 退潮。"""
    T, out = len(net) - 1, []
    hot = (net >= 300) & (x >= 3)
    for j in range(net.shape[1]):
        h = next((k for k in range(min(10, T + 1)) if hot[T - k, j]), None)
        if h is None:
            out.append(0)
            continue
        run = [k for k in range(h, min(h + 5, T + 1)) if hot[T - k, j]]
        buy, after = sum(net[T - k, j] for k in run), net[T - h + 1:, j].sum() if h else 0
        out.append(3 if after <= -.3 * buy or x[T, j] <= -3 else 0 if h > 4 else 2 if len(run) > 1 else 1)
    return out


b64 = lambda a: base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()


def page(hist, names, data, err=None, sig=None):
    """給網頁的資料，以及每檔股票的摘要。"""
    days, code, X = table(hist)
    if len(days) < NEED:
        raise ValueError(f"權證歷史只有 {len(days)} 天，至少要 {NEED} 天，下次更新會繼續補")
    tick = {v[0]: t for t, v in names.items() if t in data}
    use = [j for j, c in enumerate(code) if c in tick]
    code, X = [code[j] for j in use], X[:, :, use]
    x, d = times(X[0]), np.datetime64(days[-1])
    st, chg, sg = state(X[0], x), [], []
    for c in code:
        df = data[tick[c]]
        a = (df["a"] if "a" in df else df["c"])[:d].to_numpy()
        chg.append(round(float(a[-1] / a[-6] - 1) * 100, 2) if len(a) > 5 and a[-6] > 0 and df.index[df.index <= d][-1] == d else None)
        y = (sig or {}).get(tick[c])                                         # 策略二「兩欄都亮」近 5 天有沒有出現過
        sg.append(int(y is not None and bool(np.any(y[max(0, len(a) - 5):len(a)]))))
    det = hist.get("det") or {}
    res = {"date": days[-1], "days": days, "code": code, "chg": chg, "sg": sg, "st": st, "s": SHORT,
           "n": b64(X[0].T.astype("<i4")), "a": b64(X[1][-SHORT:].T.astype("<i4")), "p": b64(X[2][-SHORT:].T.astype("<i4")),
           "det": det.get("v", {}) if det.get("date") == days[-1] else {}}
    f = Path(__file__).with_name("warrant_study.json")
    res["study"] = json.loads(f.read_text("utf-8")) if f.exists() else None
    each = {c: [int(X[0][-1, j]), round(float(x[-1, j]), 1), st[j], days[-1]] for j, c in enumerate(code)}
    note("notice", f"{days[-1]} 有權證的股票 {len(code)} 檔，歷史 {len(days)} 天，爆買 {sum(s in (1, 2) for s in st)} 檔，退潮 {st.count(3)} 檔" + (f"，{json.dumps(err, ensure_ascii=False)}" if err else ""))
    return res, each


def start(old, vault):
    """網站上已存的歷史，缺的日子用加密種子檔補；兩者都沒有就從頭補抓。"""
    try:
        s = vault.read(json.loads(SEED.read_text("utf-8")))
    except Exception as e:
        print("沒有可用的權證歷史種子檔:", type(e).__name__)
        s = {}
    return {**{m: {**(s.get(m) or {}), **(old.get(m) or {})} for m in MK}, "det": old.get("det") or {}}


def demo(names, data, day):
    """模擬資料：虛構的權證買賣。"""
    rng = np.random.default_rng(6)
    days = [str(d.date()) for d in next(iter(data.values())).index if d <= day][-KEEP:]
    T, hist, det = len(days), {m: {d: {} for d in days} for m in MK}, {}
    for t, (c, name, m) in names.items():
        if rng.random() > .45 or t not in data:
            continue
        base, ev, am, sell = 18 * np.exp(rng.normal() * .8), 0, 0, 0
        for i, d in enumerate(days):
            n = rng.normal() * base * 1.3
            if not ev and rng.random() < (.06 if i > T - 4 else .016):
                ev, am = 1 + int(rng.random() * 4), base * 9 * np.exp(abs(rng.normal()) * .9) + 330
            if ev:
                n += am * (.5 + rng.random() * .7); ev -= 1
                sell = int(rng.random() * 4) if not ev else 0
            elif sell:
                n -= am * (.25 + rng.random() * .5); sell -= 1
            amt = abs(n) * (1.3 + rng.random() * 2.2) + base * 2
            hist[m][d][c] = [round(n), round(amt), round(rng.normal() * base * .3), round(base)]
        w, px = rng.dirichlet(np.ones(5)), float(data[t].c.iloc[-1])
        det[c] = sorted([[f"{name[-3:]}{k}證7{3 + q}購0{q + 1}", round(n * w[q], 1), 1, round(px * (.88 + rng.random() * .3), 2), str(np.datetime64(days[-1]) + int(40 + rng.random() * 160))] for q, k in enumerate("甲乙丙丁戊")], key=lambda x: -abs(x[1]))
    hist["det"] = {"date": days[-1], "v": det}
    return hist
