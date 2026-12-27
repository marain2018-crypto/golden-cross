"""三大法人每日買賣（證交所 T86、櫃買中心三大法人買賣明細）。單位：股。
歷史資料存在網站自己的加密檔 data/inst.json，每次只補缺的日子；抓不到時不影響其他功能。"""
import re, time

import requests

DAYS = 60                 # 保留幾個交易日
BUDGET = 15 * 60          # 補歷史資料最多花幾秒，沒補完的下次再補
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
num = lambda s: int(str(s).replace(",", "").strip() or 0)


def parse_twse(j, day):
    """外資含外資自營商；自營商為自行買賣＋避險。"""
    if j.get("stat") != "OK" or j.get("date") != day.replace("-", ""):
        return None
    F = [f.replace(" ", "") for f in j["fields"]]
    if len(F) != 19 or "外陸資買進" not in F[2] or "投信買進" not in F[8] or "自營商買進" not in F[12] or "避險" not in F[15]:
        raise ValueError("證交所欄位格式改變")
    pick = lambda r: [r[2] + r[5], r[3] + r[6], r[8], r[9], r[12] + r[15], r[13] + r[16]]
    return rows(j["data"], 19, 18, pick)


def parse_tpex(j, day):
    t = (j.get("tables") or [{}])[0]
    y, m, d = day.split("-")
    if t.get("date") != f"{int(y) - 1911}/{m}/{d}" or not t.get("data"):
        return None
    if len(t["fields"]) != 24 or "合計" not in t["fields"][23]:
        raise ValueError("櫃買中心欄位格式改變")
    pick = lambda r: [r[8], r[9], r[11], r[12], r[20], r[21]]
    return rows(t["data"], 24, 23, pick)


def rows(data, n, total, pick):
    out, bad = {}, 0
    for x in data:
        code = x[0].strip()
        if len(x) != n or not re.fullmatch(r"[1-9]\d{3}", code):
            continue
        r = [None, None] + [num(v) for v in x[2:]]
        v = pick(r)
        # 用官方的「三大法人合計」欄位檢查解析是否正確
        bad += (v[0] - v[1] + v[2] - v[3] + v[4] - v[5]) != r[total]
        out[code] = v
    if not out or bad > len(out) * .02:
        raise ValueError(f"合計核對不符 {bad}/{len(out)}")
    return out


def get(market, day):
    if market == "上市":
        u = f"https://www.twse.com.tw/rwd/zh/fund/T86?date={day.replace('-', '')}&selectType=ALLBUT0999&response=json"
    else:
        u = f"https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade?type=Daily&sect=EW&date={day.replace('-', '%2F')}&response=json"
    q = requests.get(u, headers=UA, timeout=30)
    q.raise_for_status()
    return (parse_twse if market == "上市" else parse_tpex)(q.json(), day)


def update(cache, days):
    """days：交易日（舊到新）。回傳 {市場: {日期: {代號: [外買,外賣,投買,投賣,自買,自賣]}}}"""
    days = days[-DAYS:]
    res = {m: {d: v for d, v in (cache.get(m) or {}).items() if d in days} for m in ("上市", "上櫃")}
    end, fails = time.time() + BUDGET, {"上市": 0, "上櫃": 0}
    for d in reversed(days):
        for m in res:
            if d in res[m] or fails[m] >= 4 or time.time() > end:
                continue
            for attempt in range(2):
                try:
                    v = get(m, d)
                    if v:
                        res[m][d] = v
                        fails[m] = 0
                    else:
                        print(f"法人 {m} {d}：官方尚無資料")
                    break
                except Exception as e:
                    print(f"法人 {m} {d} 第 {attempt + 1} 次失敗: {e}")
                    time.sleep(6)
            else:
                fails[m] += 1
            time.sleep(2)
    print("法人資料天數:", {m: len(v) for m, v in res.items()})
    return res


def for_stock(table, days, code):
    """回傳 (清單摘要, 圖表明細)。某天有公布但沒這檔＝法人當天沒有買賣；整天沒抓到＝None。"""
    days = days[-DAYS:]
    v = [table[d].get(code, [0] * 6) if d in table else None for d in days]
    have = [(d, x) for d, x in zip(days, v) if x]
    if not have:
        return None, {"t": days, "v": v}
    net = [[x[0] - x[1], x[2] - x[3], x[4] - x[5]] for _, x in have]
    lots = lambda a: int(round(a / 1000))

    def streak(k):          # 連續買超為正、連續賣超為負
        s = 0
        for x in reversed(net):
            sign = (x[k] > 0) - (x[k] < 0)
            if not sign or (s and sign != (s > 0) - (s < 0)):
                break
            s += sign
        return s
    return {"d": have[-1][0], "n": [lots(a) for a in net[-1]],
            "s": [lots(sum(x[k] for x in net[-5:])) for k in range(3)], "k": [streak(k) for k in range(3)]}, {"t": days, "v": v}
