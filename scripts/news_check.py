"""策略九來源測試：經濟行事曆與新聞。只輸出連線狀態、筆數與欄位。"""
import json, re, time, requests
U = {"User-Agent": "Mozilla/5.0 (compatible; personal-dashboard)"}; out = {}
S = {"BLS 行事曆": "https://www.bls.gov/schedule/news_release/bls.ics", "BEA 行事曆": "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics", "BEA json": "https://apps.bea.gov/API/signup/release_dates.json", "聯準會": "https://www.federalreserve.gov/json/ne-calendar.json", "聯準會新聞RSS": "https://www.federalreserve.gov/feeds/press_all.xml", "Census": "https://www.census.gov/economic-indicators/calendar-listview.html", "ForexFactory 本週": "https://nfs.faireconomy.media/ff_calendar_thisweek.json", "ForexFactory 下週": "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
     "上市重大訊息": "https://openapi.twse.com.tw/v1/opendata/t187ap04_L", "上櫃重大訊息": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O", "中央社財經RSS": "https://feeds.feedburner.com/rsscna/finance", "中央社RSS2": "https://www.cna.com.tw/rss/aie.aspx", "經濟日報RSS": "https://money.udn.com/rssfeed/news/1001/5591?ch=money", "Yahoo股市RSS": "https://tw.stock.yahoo.com/rss?category=tw-market", "Yahoo國際RSS": "https://tw.stock.yahoo.com/rss?category=intl-markets", "鉅亨": "https://api.cnyes.com/media/api/v1/newslist/category/tw_stock?limit=5", "Google新聞": "https://news.google.com/rss/search?q=%E5%8F%B0%E8%82%A1&hl=zh-TW&gl=TW&ceid=TW:zh-Hant", "主計總處": "https://www.stat.gov.tw/News_NoticeCalendar.aspx?n=3717", "財政部統計": "https://www.mof.gov.tw/singlehtml/384fb3077bb349ea973e7fc6f13b6974?cntId=3f4bbf6ab4a84d4a9dfa5f3a4cb4f2f1", "央行新聞RSS": "https://www.cbc.gov.tw/tw/sp-rss-lp-302-1.html", "國發會景氣": "https://index.ndc.gov.tw/n/json/data/eco/indicators", "除權息預告": "https://openapi.twse.com.tw/v1/exchangeReport/TWT48U_ALL", "法說會": "https://openapi.twse.com.tw/v1/opendata/t187ap46_L", "月營收": "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"}
for k, u in S.items():
    t = time.time()
    try:
        q = requests.get(u, headers=U, timeout=25); b = q.content; x = b.decode("utf-8", "replace"); r = {"http": q.status_code, "kb": len(b) // 1024, "秒": round(time.time() - t, 1), "型別": q.headers.get("content-type", "")[:30]}
        if x.lstrip()[:1] in "[{":
            j = q.json(); l = j if isinstance(j, list) else next((v for v in j.values() if isinstance(v, list)), []); r.update({"筆": len(l), "欄": list(l[0])[:14] if l and isinstance(l[0], dict) else list(j)[:8] if isinstance(j, dict) else None, "例": str(l[0])[:330] if l else None})
        elif "BEGIN:VCALENDAR" in x: ev = x.split("BEGIN:VEVENT")[1:]; r.update({"事件": len(ev), "2027": [re.sub(r"\s+", " ", e)[:170] for e in ev if "DTSTART" in e and "20270" in e][:6]})
        elif "<item" in x or "<entry" in x: it = re.findall(r"<item.*?</item>", x, re.S); r.update({"則": len(it), "例": re.sub(r"\s+", " ", it[0])[:330] if it else None})
        else: r["開頭"] = re.sub(r"\s+", " ", x)[:160]
    except Exception as e: r = {"err": repr(e)[:110]}
    out[k] = r; time.sleep(1)
json.dump(out, open("news_check.json", "w"), ensure_ascii=False, indent=1)
