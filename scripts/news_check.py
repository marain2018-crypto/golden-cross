"""策略八／九來源測試（第三次）：集保大戶、利率油價匯率、新聞標題與連結。"""
import json, re, time, requests
U = {"User-Agent": "Mozilla/5.0 (compatible; personal-dashboard)"}; out = {}
F = "https://api.finmindtrade.com/api/v4/data?start_date=2026-11-15&dataset="
def go(k, u, f):
    try: q = requests.get(u, headers=U, timeout=60); out[k] = f(q) if q.ok else {"http": q.status_code}
    except Exception as e: out[k] = {"err": repr(e)[:110]}
    time.sleep(1)
def tdcc(q):
    L = q.content.decode("utf-8-sig", "replace").splitlines(); return {"行": len(L), "欄": L[0], "日期": L[1].split(",")[0], "檔數": len({x.split(",")[1] for x in L[1:] if x.count(",") > 2}), "級距": len({x.split(",")[2] for x in L[1:] if x.count(",") > 2})}
go("集保大戶", "https://opendata.tdcc.com.tw/getOD.ashx?id=1-5", tdcc)
go("集保大戶2", "https://openapi.tdcc.com.tw/v1/opendata/1-5", lambda q: {"筆": len(q.json()), "例": q.json()[0]})
for k, d, v in (("美債", "GovernmentBondsYield&data_id=United%20States%2010-Year", "value"), ("油價", "CrudeOilPrices&data_id=WTI", "price"), ("匯率", "TaiwanExchangeRate&data_id=USD", "spot_sell")): go(k, F + d, lambda q, v=v: [[x["date"], x[v]] for x in q.json()["data"]])
go("費半", "https://query1.finance.yahoo.com/v8/finance/chart/%5ESOX?range=2mo&interval=1d", lambda q: (lambda r: [[time.strftime("%Y-%m-%d", time.gmtime(t)), round(c, 1)] for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]) if c])(q.json()["chart"]["result"][0]))
def rss(q):
    c = lambda m: re.sub(r"<!\[CDATA\[|\]\]>|\s+", " ", m).strip(); x = q.content.decode("utf-8", "replace"); g = lambda t, e: c((re.findall(f"<{t}[^>]*>(.*?)</{t}>", e, re.S) or [""])[0]); return [[g("title", e)[:80], g("link", e), g("pubDate", e)] for e in re.findall(r"<item.*?</item>", x, re.S)][:40]
for k, u in {"中央社": "https://feeds.feedburner.com/rsscna/finance", "經濟日報": "https://money.udn.com/rssfeed/news/1001/5591?ch=money", "經濟日報國際": "https://money.udn.com/rssfeed/news/1001/5588?ch=money", "經濟日報證券": "https://money.udn.com/rssfeed/news/1001/5590?ch=money", "Yahoo國際": "https://tw.stock.yahoo.com/rss?category=intl-markets"}.items(): go(k, u, rss)
json.dump(out, open("news_check.json", "w"), ensure_ascii=False, indent=1)
