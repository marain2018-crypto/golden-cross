"""策略六「權證追蹤」資料：每檔權證當天投資人淨買多少，再加總到標的股票。
來源：證交所 T86、MI_INDEX；櫃買中心三大法人、每日行情。單位：股、元。
投資人淨買＝發行券商（自營商避險）賣出－買進，也就是避險買賣超的相反數。"""
import re, time

import requests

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
