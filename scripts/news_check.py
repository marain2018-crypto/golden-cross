"""策略八／九來源測試（第五次）：借券、當沖、外資持股、集保、大盤法人、夜盤、重大訊息格式。只輸出欄位與少量樣本。"""
import csv, io, json, re, time, requests
U = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}; out = {}
def go(k, f):
    try: out[k] = f()
    except Exception as e: out[k] = {"err": repr(e)[:160]}
    time.sleep(2.5)
def js(u):
    q = requests.get(u, headers=U, timeout=40); q.raise_for_status(); return q.json()
def tab(u, code):
    def f():
        j = js(u); r = {"鍵": list(j)[:12], "stat": j.get("stat"), "date": j.get("date")}
        for i, t in enumerate(j.get("tables") or [j]):
            d = t.get("data") or []; r[f"表{i}"] = {"標題": str(t.get("title"))[:60], "日期": t.get("date"), "欄": t.get("fields"), "列": len(d), "例": next((x for x in d if code in str(x[:2])), d[0] if d else None), "群": t.get("groups")}
        return r
    return f
D, S = "20261231", "2026%2F12%2F31"
go("上市借券", tab(f"https://www.twse.com.tw/rwd/zh/marginTrading/TWT93U?date={D}&response=json", "2330"))
go("上櫃借券", tab(f"https://www.tpex.org.tw/www/zh-tw/margin/sbl?date={S}&response=json", "6488"))
go("上市當沖", tab(f"https://www.twse.com.tw/rwd/zh/dayTrading/TWTB4U?date={D}&selectType=All&response=json", "2330"))
go("上櫃當沖", tab(f"https://www.tpex.org.tw/www/zh-tw/intraday/stat?date={S}&type=Daily&response=json", "6488"))
go("上市外資持股", tab(f"https://www.twse.com.tw/rwd/zh/fund/MI_QFIIS?date={D}&selectType=ALLBUT0999&response=json", "2330"))
go("上櫃外資持股", tab(f"https://www.tpex.org.tw/www/zh-tw/insti/qfii?date={S}&response=json", "6488"))
def td(u):
    def f():
        t = requests.get(u, headers=U, timeout=120).content.decode("utf-8-sig"); r = list(csv.reader(io.StringIO(t))) if "{" not in t[:5] else [list(x.values()) for x in json.loads(t)]
        return {"列": len(r), "頭": r[:2], "台積電": [x for x in r if "2330" in [c.strip() for c in x]][:17]}
    return f
go("集保csv", td("https://opendata.tdcc.com.tw/getOD.ashx?id=1-5")); go("集保api", td("https://openapi.tdcc.com.tw/v1/opendata/1-5"))
F = "https://api.finmindtrade.com/api/v4/data?dataset="
for k, d in {"大盤法人": "TaiwanStockTotalInstitutionalInvestors&start_date=2026-12-30", "大盤融資": "TaiwanStockTotalMarginPurchaseShortSale&start_date=2026-12-30", "大盤法人歷史": "TaiwanStockTotalInstitutionalInvestors&start_date=2017-01-01", "大盤融資歷史": "TaiwanStockTotalMarginPurchaseShortSale&start_date=2017-01-01", "期貨法人": "TaiwanFuturesInstitutionalInvestors&data_id=TX&start_date=2026-12-31", "選擇權法人": "TaiwanOptionInstitutionalInvestors&data_id=TXO&start_date=2026-12-31", "夜盤": "TaiwanFuturesDaily&data_id=TX&start_date=2026-12-31"}.items():
    def f(d=d):
        j = js(F + d); x = j.get("data", []); return {"狀態": j.get("status"), "列": len(x), "頭": x[:1], "尾": x[-8:] if "歷史" not in k else x[-1:]}
    go(k, f)
def mops():
    q = requests.get("https://mopsov.twse.com.tw/mops/web/t05sr01_1", headers=U, timeout=30); x = q.content.decode("utf-8", "replace"); i = x.find("發言日期"); return {"http": q.status_code, "列": x.count("<tr"), "html": re.sub(r"\s+", " ", x[i:i + 4500])}
go("重大訊息", mops)
def bea():
    x = requests.get("https://apps.bea.gov/rss/rss.xml", headers=U, timeout=30).text; return [re.sub(r"\s+", " ", m)[:900] for m in re.findall(r"<item.*?</item>", x, re.S)[:3]]
go("BEA", bea)
def fed():
    x = requests.get("https://www.federalreserve.gov/json/calendar.json", headers=U, timeout=30).content.decode("utf-8-sig"); j = json.loads(x); return [[e.get(a) for a in ("month", "day", "days", "time", "title", "type")] for e in j["events"] if "2027" in str(e.get("month")) and "FOMC" in json.dumps(e)][:40]
go("聯準會行事曆", fed)
def ics():
    x = requests.get("https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics", headers=U, timeout=30).text.replace("\r\n ", "").replace("\n ", ""); return [[re.search(r"DTSTART[^:]*:(\S+)", e)[1], re.search(r"SUMMARY:(.*)", e)[1].strip()[:90]] for e in x.split("BEGIN:VEVENT")[1:] if re.search(r"DTSTART[^:]*:2027", e) and re.search("GDP \\(|Personal Income and", e)]
go("BEA行事曆", ics)
json.dump(out, open("news_check.json", "w"), ensure_ascii=False, indent=1)
