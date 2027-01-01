"""策略十 可轉債：誰的股價站上轉換價、離漲一倍還有多遠。資料來自櫃買中心每天公布的「轉換公司債資訊看板」。

每檔可轉債每天只留兩個數字：股價（×100）、可轉債價（×100）。
轉換價以公司公告為準：櫃買中心的看板常常停在發行時的舊價格，
所以另外抓公開資訊觀測站的「轉換公司債公告彙總表」，照生效日套用每一次調整。
「剛站上」的定義和回測一樣：之前至少連續 20 個交易日都在轉換價下面，今天收盤站上。
"""
import csv, html, io, json, re, time
from datetime import datetime
from pathlib import Path

import numpy as np
import requests

B = "https://www.tpex.org.tw/storage/bond_zone/tradeinfo/cb"
ISSUE = "https://www.tpex.org.tw/openapi/v1/bond_ISSBD5_data"
NOTICE = "https://mopsov.twse.com.tw/mops/web/ajax_t108sb08_1"
VER = 2
KEEP, WAIT, FRESH = 140, 20, 10          # 留幾天、站上之前要在下面幾天、幾天內算剛站上
BUDGET = 420                             # 第一次要補約 140 天，最多花幾秒；沒補完的下次再補
INFO = {"name": "債券簡稱", "cs": "轉換起日", "ce": "轉換迄日", "conv": "轉換價格", "ef": "下次轉換價格生效日期", "ps": "最近賣回權起日", "pe": "最近賣回權迄日", "pp": "最近賣回權價格", "rs": "強制贖回起日", "off": "終止櫃檯買賣日", "orig": "原始發行總額", "bal": "上月底發行餘額", "cb": "轉債參考價格", "stk": "轉換標的股票價格", "halt": "停止交易起日"}
COLS = ["bc", "bn", "sc", "stk", "conv", "cb", "cg", "vol", "bal", "orig", "cs", "end", "put", "pp", "gt", "fresh", "hot", "call", "off", "days", "nc", "nd"]
STUDY = Path(__file__).with_name("cb_study.json")


def note(kind, text):
    print(f"::{kind} title=策略十::{text}")


def num(s):
    s = (s or "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def iso(s):
    """2027/12/10、20271210、2027-12-10 都轉成 2027-12-10；空白或亂碼回傳空字串。"""
    m = re.fullmatch(r"(\d{4})[/-]?(\d{2})[/-]?(\d{2})", (s or "").strip())
    return "-".join(m.groups()) if m and m[1] > "1990" else ""


def table(kind, d, s):
    """回傳（欄名, 每列）；那天沒有檔案（休市或還沒公布）回傳 None。"""
    y = d.replace("-", "")
    for i in range(3):
        try:
            r = s.get(f"{B}/{y[:4]}/{y[:6]}/{kind}.{y}-C.csv", timeout=40)
            if r.ok:
                break
            err = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            err = type(e).__name__
        time.sleep(5 * (i + 1))
    else:
        raise RuntimeError(f"{kind} {d} {err}")
    if "errors" in r.url or b"<html" in r.content[:300].lower():
        return None
    return parse(r.content)


def parse(raw):
    for enc in ("utf-8", "cp950"):
        try:
            t = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        t = raw.decode("cp950", "replace")
    rows = list(csv.reader(io.StringIO(t)))
    head = next((x[1:] for x in rows if x and x[0] == "HEADER"), None)
    if not head:
        raise RuntimeError("可轉債檔案格式改變")
    return head, [x[1:] for x in rows if x and x[0] == "BODY"]


def info(t):
    head, rows = t
    miss = [v for k, v in INFO.items() if v not in head and k in ("name", "conv", "cb", "stk", "orig", "bal", "ce")]
    if miss:
        raise RuntimeError(f"可轉債欄位改變，少了 {miss}")
    ix = {k: head.index(v) for k, v in INFO.items() if v in head}
    return {x[0].strip(): {k: x[i].strip() for k, i in ix.items()} for x in rows if x and x[0].strip()}


def trades(t):
    head, rows = t
    k, v, c = head.index("交易"), head.index("單位"), head.index("漲跌")
    return {x[0].strip(): (int(num(x[v]) or 0), num(x[c].replace("+", ""))) for x in rows if x[0].strip() and "等價" in x[k]}


ADJ = re.compile(r"代碼[：:]\s*(\w+)\s*[)）].*?自\s*(\d+)\s*年\s*(\d+)\s*月\s*(\d+)\s*日起.*?自\s*([\d,.]+)\s*元\s*調整為\s*([\d,.]+)\s*元")


def notices(text):
    """公告彙總表 → [(申報日, 序號, 代號, 生效日, 原價, 新價)]"""
    clean = lambda h: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()
    out = set()
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S):
        c = [clean(x) for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
        m = ADJ.search(c[-2]) if len(c) >= 6 else None
        d = re.fullmatch(r"(\d+)/(\d+)/(\d+)", c[-4]) if m else None
        if not d:
            continue
        a, b = num(m[5]), num(m[6])
        if not a or not b or not .05 < b / a < 20:
            continue
        out.add((f"{int(d[1]) + 1911}-{d[2]:0>2}-{d[3]:0>2}", int(num(c[-3]) or 0), m[1], f"{int(m[2]) + 1911}-{int(m[3]):02d}-{int(m[4]):02d}", a, b))
    return sorted(out)


def chain(items):
    """一檔的公告照申報順序串起來。更正公告的「原價」和上一則相同，就取代上一則。回傳 [[生效日, 原價, 新價]]"""
    out = []
    for _, _, _, eff, a, b in items:
        while out and (out[-1][0] == eff or abs(out[-1][1] - a) < .005 and abs(out[-1][2] - a) > .005):
            out.pop()
        out.append([eff, a, b])
    return sorted(out)


def adjust(years, s=requests):
    """轉換價調整公告。years 是西元年。回傳 {代號: [[生效日, 原價, 新價]]}"""
    all_ = []
    for y in years:
        for i in range(3):
            try:
                r = s.post(NOTICE, data={"run": "", "step": "1", "TYPEK": "otc", "co_id_1": "", "co_id_2": "", "year": y - 1911, "month": "", "day1": "", "day2": "", "coid": "", "firstin": "true"}, headers={"User-Agent": "Mozilla/5.0"}, timeout=90)
                r.raise_for_status()
                t = r.content.decode("utf-8", "replace")
                if "公司債" not in t:
                    raise RuntimeError("公告格式改變")
                all_ += notices(t)
                break
            except Exception as e:
                err = e
                time.sleep(6 * (i + 1))
        else:
            raise RuntimeError(f"轉換價公告 {y} {type(err).__name__} {err}")
        time.sleep(3)
    by = {}
    for x in sorted(all_):
        by.setdefault(x[2], []).append(x)
    return {c: chain(v) for c, v in by.items()}


def price(adj, board, eff, d):
    """某一天的轉換價。adj：這檔的公告；board、eff：櫃買看板最新的價格與生效日。"""
    past = [x for x in adj if x[0] <= d]
    if eff and eff <= d and (not past or eff > past[-1][0]):
        return board
    if past:
        return past[-1][2]
    return adj[0][1] if adj else board


def small(rows):
    """一天的資料縮成 {代號: [股價×100, 可轉債價×100]}"""
    o = {}
    for c, x in rows.items():
        stk, cb = num(x["stk"]), num(x["cb"])
        if stk and stk > 0:
            o[c] = [round(stk * 100), round(cb * 100) if cb and cb > 0 else None]
    return o


def update(old, days):
    """old：上一份 cb.json；days：交易日（舊到新）。回傳（每天的價格, 最新一天的明細, 成交, 沒抓到的）。"""
    days = days[-KEEP:]
    hist = back(old)
    hist = {d: v for d, v in hist.items() if d in days}
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0"
    end, bad, last, tr, top = time.time() + BUDGET, [], None, {}, None
    for d in reversed(days):
        if last is not None and (d in hist or len(bad) >= 5 or time.time() > end):
            continue
        try:
            t = table("RSdrs001", d, s)
            if t is None:
                if last is not None:
                    hist[d] = {}                      # 價格來源多出來、實際沒有開盤的日子
                continue
            rows = info(t)
            hist[d] = small(rows)
            if last is None:
                last, top = rows, d
                try:
                    q = table("RSta0113", d, s)
                    tr = trades(q) if q else {}
                except Exception as e:
                    bad.append(f"成交 {type(e).__name__} {e}")
        except Exception as e:
            bad.append(f"{d} {type(e).__name__} {e}")
            if last is None and len(bad) >= 3:
                break
        time.sleep(.5)
    if last is None:
        raise RuntimeError("；".join(bad) or "最近都沒有檔案")
    return {d: v for d, v in sorted(hist.items()) if d <= top}, last, tr, top, bad


def back(old):
    """從上一份網頁資料還原歷史。"""
    if not old or not old.get("days") or old.get("v") != VER:
        return {}
    out = {d: {} for d in old["days"]}
    i = old["cols"].index("bc")
    for r, p, (_, c) in zip(old["list"], old["raw"], old["ser"]):
        for d, a, b in zip(old["days"], p, c):
            if a is not None:
                out[d][r[i]] = [a, b]
    for c, (p, q) in (old.get("rest") or {}).items():
        for d, a, b in zip(old["days"], p, q):
            if a is not None:
                out[d][c] = [a, b]
    for d in old.get("shut") or []:
        out[d] = {}
    return out


def issue(s=requests):
    """發行資料：賣回日、到期日、有沒有擔保。{代號: {...}}"""
    for i in range(3):
        try:
            r = s.get(ISSUE, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            return {x["BondCode"].strip(): {"end": iso(x.get("MaturityDate")), "put": iso(x.get("PutOptionDate")), "pp": num(x.get("PutOptionPrice")), "gt": 1 if str(x.get("Guaranteed")) == "1" else 0} for x in r.json() if (x.get("BondCode") or "").strip()}
        except Exception as e:
            err = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"發行資料 {type(err).__name__} {err}")


def streak(p):
    """p：倍數×1000（舊到新，可有 None）。回傳（站上第幾天，0 是今天；不是剛站上就 None, 近 30 天有幾天高於 1.3 倍）。"""
    below, at = 0, None
    for i, x in enumerate(p):
        if x is None:
            continue
        if x >= 1000:
            if below >= WAIT:
                at = i
            below = 0
        else:
            below += 1
            at = None
    n = len(p) - 1 - at if at is not None else None
    return n, sum(1 for x in p[-30:] if x and x >= 1300)


def page(hist, last, tr, top, iss, adj):
    days = [d for d, v in hist.items() if v]
    rows, ser, raw = [], [], []
    for c, x in sorted(last.items()):
        board, stk, cb, orig, bal = (num(x[k]) for k in ("conv", "stk", "cb", "orig", "bal"))
        eff, a = iso(x.get("ef")), adj.get(c, [])
        conv = price(a, board, eff, top)
        soon = next((z for z in a if z[0] > top and not (eff and eff > z[0])), None)
        if not (conv and stk and cb and orig) or min(conv, stk, cb, orig) <= 0:
            continue
        w, q = [hist[d].get(c, [None, None])[0] for d in days], [hist[d].get(c, [None, None])[1] for d in days]
        p = [None if v is None else round(v / 100 / price(a, board, eff, d) * 1000) for d, v in zip(days, w)]
        fresh, hot = streak(p)
        b = iss.get(c, {})
        vol, cg = tr.get(c, (0, None))
        pe = iso(x.get("pe"))
        put = pe if pe >= top else b.get("put") or ""
        # 前四碼是發行公司；名稱有 E1、E2 的是交換債，換的是別家公司的股票，官方檔沒寫是哪一家
        rows.append([c, x["name"].strip(), "" if re.search(r"E\d", x["name"]) else c[:4], stk, conv, cb, cg, vol, round((bal or 0) / orig * 100, 2), round(orig / 1e8, 2), iso(x.get("cs")), b.get("end") or iso(x.get("ce")), put, (num(x.get("pp")) if pe >= top else b.get("pp")) or None, b.get("gt"), fresh if fresh is not None and fresh < FRESH else None, hot, iso(x.get("rs")), iso(x.get("off")), sum(v is not None for v in p), soon[2] if soon else None, soon[0] if soon else ""])
        ser.append([p, q])
        raw.append(w)
    # 今天沒有價格（例如暫停交易）的先不列出，但歷史要留著，恢復後走勢才接得上
    have = {r[0] for r in rows}
    off = sorted({c for d in days[-15:] for c in hist[d]} - have)
    rest = {c: [[hist[d].get(c, [None, None])[k] for d in days] for k in (0, 1)] for c in off}
    return {"rest": rest, "date": top, "days": days, "shut": [d for d, v in hist.items() if not v], "v": VER, "cols": COLS, "list": rows, "ser": ser, "raw": raw}


def stocks(o, names, data, day):
    """補上股票自己的資料：名稱、當天漲跌、60MA 是否在 240MA 上面；以及站上那天（沒有剛站上就看今天）的量能倍數。"""
    need, by, out, amt = {r[COLS.index("sc")] for r in o["list"]}, {}, {}, {}
    for t, (code, name, _) in names.items():
        if code in need and t in data:
            by[code] = (name, data[t])
    for c, (name, x) in by.items():
        x = x[x.index <= day]
        if len(x) < 30:
            continue
        a, b = x.c.rolling(60).mean().iloc[-1], x.c.rolling(240).mean().iloc[-1]
        out[c] = [name, round(float(x.c.iloc[-1] / x.c.iloc[-2] - 1) * 100, 2), int(a == a and b == b and a > b)]
        v = x.c * x.v
        m = v.rolling(5).mean()
        amt[c] = (m / ((v.rolling(25).sum() - v.rolling(5).sum()) / 20)).iloc[-FRESH - 5:]
    o["stk"], o["vx"] = out, []
    i, j = COLS.index("sc"), COLS.index("fresh")
    for r in o["list"]:
        q = amt.get(r[i])
        d = o["days"][-1 - (r[j] or 0)]
        v = float(q[q.index <= d].iloc[-1]) if q is not None and (q.index <= d).any() else float("nan")
        o["vx"].append(round(v, 2) if np.isfinite(v) else None)
    return o


def run(old, days):
    hist, last, tr, top, bad = update(old, days)
    try:
        iss = issue()
        keep = {c: [v.get("end"), v.get("put"), v.get("pp"), v.get("gt")] for c, v in iss.items() if c in last}
    except Exception as e:
        bad.append(str(e)[:120])
        keep = (old or {}).get("iss") or {}
        iss = {c: dict(zip(("end", "put", "pp", "gt"), v)) for c, v in keep.items()}
    try:
        y = int(top[:4])
        adj = adjust(range(y - 4, max(y, datetime.now().year) + 1))
    except Exception as e:
        bad.append(str(e)[:120])
        adj = (old or {}).get("adj") or {}
    adj = {c: v for c, v in adj.items() if c in last}
    o = page(hist, last, tr, top, iss, adj)
    o["iss"], o["adj"] = keep, adj
    return o, bad


def demo(names, data, day):
    """模擬資料：格式和官方檔一樣，走同一套解析。"""
    g, use = np.random.default_rng(10), list(names)[:150]
    days = [d.strftime("%Y-%m-%d") for d in data[use[0]].index[data[use[0]].index <= day][-KEEP:]]
    conv, bond, hist, last, tr = {}, {}, {}, {}, {}
    for i, t in enumerate(use):
        c = data[t].c[data[t].index <= day].to_numpy()[-KEEP:]
        k = g.choice([1.02, 1.25, 1.6, .8, .45], p=[.3, .3, .2, .15, .05])
        conv[t] = round(float(np.median(c[-12:]) * k), 2)
        if i % 9 == 0:
            conv[t] = round(float(c[:-(i % 8) - 1].max() * .5 + c[-1] * .5), 2)
        bond[t] = c
    for j, d in enumerate(days):
        out = {}
        for i, t in enumerate(use):
            p = bond[t][j] / conv[t] * 100
            cb = max(97 + i % 9, p * (1.02 + .01 * (i % 7)))
            out[names[t][0] + "1"] = {"name": names[t][1] + "一", "cs": "2026/03/01", "ce": f"20{27 + i % 4}/0{1 + i % 9}/15", "conv": f"{conv[t] * (1.05 if i % 11 == 3 else 1):.4f}", "ef": "2026/03/01", "ps": "", "pe": "", "pp": "0", "rs": "2027/01/10" if i == 5 else "", "off": "", "orig": "500,000,000", "bal": f"{500000000 * (100 - i % 97) // 100:,}", "cb": f"{cb:.2f}", "stk": f"{bond[t][j]:.2f}", "halt": ""}
        hist[d] = small(out)
        last = out
    tr = {names[t][0] + "1": (int(i % 5 * 7), round((i % 7 - 3) * .4, 2)) for i, t in enumerate(use)}
    iss = {names[t][0] + "1": {"end": f"20{27 + i % 4}-0{1 + i % 9}-25", "put": f"20{27 + i % 2}-0{1 + i % 9}-25" if i % 3 else "", "pp": 101.0, "gt": i % 2} for i, t in enumerate(use)}
    adj = {names[t][0] + "1": [[days[-40], round(conv[t] * 1.05, 4), conv[t]]] for i, t in enumerate(use) if i % 11 == 3}
    adj.update({names[t][0] + "1": [["2099-01-06", conv[t], round(conv[t] * .97, 2)]] for i, t in enumerate(use) if i % 11 == 7})
    o = page(hist, last, tr, days[-1], iss, adj)
    o["adj"] = adj
    o["iss"] = {c: [v["end"], v["put"], v["pp"], v["gt"]] for c, v in iss.items()}
    return o


def study():
    return json.loads(STUDY.read_text("utf-8")) if STUDY.exists() else None
