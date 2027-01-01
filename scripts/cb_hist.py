"""可轉債歷史：櫃買中心每天的「轉換公司債資訊看板」與「買賣斷交易行情表」。用法：cb_hist.py 年份；存 cbh/年份.json.gz。"""
import csv, gzip, io, json, sys, time
from datetime import date, timedelta
from pathlib import Path
import requests
Y = int(sys.argv[1]); H = Path("cbh"); H.mkdir(exist_ok=True); P = H / f"{Y}.json.gz"
B = "https://www.tpex.org.tw/storage/bond_zone/tradeinfo/cb"; S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"
INFO = ["債券簡稱", "轉換起日", "轉換迄日", "轉換價格", "下次轉換價格生效日期", "最近賣回權起日", "最近賣回權迄日", "最近賣回權價格", "強制贖回起日", "強制贖回迄日", "強制贖回價格", "終止櫃檯買賣日", "原始發行總額", "上月底發行餘額", "轉債參考價格", "轉換標的股票價格", "停止交易起日"]
TRADE = ["收市", "漲跌", "最高", "最低", "單位", "均價"]
def num(s):
    s = s.replace(",", "").strip()
    try: return float(s)
    except ValueError: return s or None
def table(f, d):
    for i in range(4):
        try:
            r = S.get(f"{B}/{d:%Y}/{d:%Y%m}/{f}.{d:%Y%m%d}-C.csv", timeout=40)
            if r.ok: break
        except requests.RequestException: pass
        time.sleep(8 * (i + 1))
    else: raise RuntimeError("連不上")
    if "errors" in r.url or b"<html" in r.content[:200].lower(): return None
    t = r.content.decode("cp950", "replace") if b"HEADER,\xe4\xbb" not in r.content and b"HEADER,\xe5\x82" not in r.content else r.content.decode("utf-8", "replace")
    rows = list(csv.reader(io.StringIO(t))); head = next(x[1:] for x in rows if x and x[0] == "HEADER"); return head, [x[1:] for x in rows if x and x[0] == "BODY"]
R = json.loads(gzip.decompress(P.read_bytes())) if P.exists() else {}; d, end, miss, err = date(Y, 1, 1), min(date(Y, 12, 31), date.today()), 0, 0
while d <= end:
    k = d.isoformat()
    if d.weekday() < 5 and k not in R:
        try:
            a = table("RSdrs001", d); time.sleep(.5)
            if a is None: miss += 1; R[k] = None
            else:
                h, rows = a; ix = [h.index(c) if c in h else None for c in INFO]; o = {"i": {x[0].strip(): [None if j is None else (x[j].strip() if n == 0 else num(x[j])) for n, j in enumerate(ix)] for x in rows if x[0].strip()}}
                b = table("RSta0113", d); time.sleep(.5)
                if b:
                    h, rows = b; ix = [h.index(c) for c in TRADE]; kind = h.index("交易"); o["t"] = {x[0].strip(): [num(x[j]) for j in ix] for x in rows if x[0].strip() and "等價" in x[kind]}
                R[k] = o
        except Exception as e:
            err += 1; print(k, repr(e)[:120], flush=True)
            if err > 15: break
    d += timedelta(1)
P.write_bytes(gzip.compress(json.dumps(R, ensure_ascii=False, separators=(",", ":")).encode(), 6))
ok = [k for k, v in R.items() if v]; print(Y, "有資料", len(ok), "沒有檔案", miss, "失敗", err, "第一天", ok[:1], "檔數", len(R[ok[-1]]["i"]) if ok else 0)
print(f"::notice title=可轉債歷史::{Y} 有資料 {len(ok)} 天，沒有檔案 {miss}，失敗 {err}，最後一天 {len(R[ok[-1]]['i']) if ok else 0} 檔")
