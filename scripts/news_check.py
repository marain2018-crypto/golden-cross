"""策略九來源測試（第二次）：公布值從哪裡拿、法說會、新聞標題樣本。只輸出連線狀態、筆數、少量樣本。"""
import json, re, time, requests
U = {"User-Agent": "Mozilla/5.0 (compatible; personal-dashboard)"}; out = {}
F = "https://api.finmindtrade.com/api/v4/data?dataset="
S = {"BLS API CPI": "https://api.bls.gov/publicAPI/v1/timeseries/data/CUUR0000SA0", "BLS API 非農": "https://api.bls.gov/publicAPI/v1/timeseries/data/CES0000000001", "BLS API 失業率": "https://api.bls.gov/publicAPI/v1/timeseries/data/LNS14000000", "BLS API PPI": "https://api.bls.gov/publicAPI/v1/timeseries/data/WPUFD4",
     "FRED PCE": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=PCEPI&cosd=2025-06-01", "FRED 零售": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=RSAFS&cosd=2026-06-01", "FRED 利率": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFEDTARU&cosd=2026-09-01", "FRED 非農歷史": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=PAYEMS&cosd=2018-01-01",
     "聯準會行事曆": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", "聯準會 json": "https://www.federalreserve.gov/json/calendar.json",
     "FinMind 景氣": F + "TaiwanBusinessIndicator&start_date=2026-06-01", "FinMind 利率": F + "InterestRate&data_id=FED&start_date=2026-01-01", "FinMind 美債": F + "GovernmentBondsYield&data_id=United%20States%2010-Year&start_date=2026-12-15", "FinMind 油價": F + "CrudeOilPrices&data_id=WTI&start_date=2026-12-15", "FinMind 匯率": F + "TaiwanExchangeRate&data_id=USD&start_date=2026-12-15",
     "證交所 API 清單": "https://openapi.twse.com.tw/v1/swagger.json", "櫃買 API 清單": "https://www.tpex.org.tw/openapi/swagger.json", "主計總處新聞": "https://www.dgbas.gov.tw/OpenData.aspx?SN=D86A7A8C8C0AB5A2", "財政部新聞RSS": "https://www.mof.gov.tw/Rss/384fb3077bb349ea973e7fc6f13b6974", "央行新聞": "https://www.cbc.gov.tw/tw/rss-302-1.xml",
     "ForexFactory 本週": "https://nfs.faireconomy.media/ff_calendar_thisweek.json", "中央社財經RSS": "https://feeds.feedburner.com/rsscna/finance", "經濟日報RSS": "https://money.udn.com/rssfeed/news/1001/5591?ch=money", "Yahoo股市RSS": "https://tw.stock.yahoo.com/rss?category=tw-market", "聯準會新聞RSS": "https://www.federalreserve.gov/feeds/press_all.xml"}
for k, u in S.items():
    t = time.time()
    try:
        q = requests.get(u, headers=U, timeout=30); x = q.content.decode("utf-8", "replace"); r = {"http": q.status_code, "kb": len(x) // 1024, "秒": round(time.time() - t, 1)}
        if "API 清單" in k and q.ok: r["找到"] = [[p, str(v.get("get", {}).get("summary"))[:40]] for p, v in q.json().get("paths", {}).items() if re.search("法人說明|股東會|除權|營收|重大訊息|行事曆|財務", str(v.get("get", {}).get("summary")))][:40]
        elif "ForexFactory" in k and q.ok: r["美國"] = [[e["date"], e["title"], e["impact"], e["forecast"], e["previous"]] for e in q.json() if e["country"] == "USD"]
        elif "<item" in x: r["標題"] = [re.sub(r"<!\[CDATA\[|\]\]>|\s+", " ", m).strip()[:60] for m in re.findall(r"<item.*?<title>(.*?)</title>", x, re.S)][:25]; r["時間"] = re.findall(r"<pubDate>(.*?)</pubDate>", x)[:3]
        elif "fomccalendars" in u: z = re.sub(r"<[^>]+>|\s+", " ", x); i = z.find("2027 FOMC"); r["2027"] = re.sub(r"\s+", " ", z[i:i + 700])
        else: r["頭"] = re.sub(r"\s+", " ", x)[:260]; r["尾"] = re.sub(r"\s+", " ", x)[-200:]
    except Exception as e: r = {"err": repr(e)[:110]}
    out[k] = r; time.sleep(1)
json.dump(out, open("news_check.json", "w"), ensure_ascii=False, indent=1)
