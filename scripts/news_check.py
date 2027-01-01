"""策略九來源測試（第四次）：各新聞來源多即時。最新一則距離現在幾分鐘、過去 24 小時幾則。被擋就記下來，不繞過。"""
import json, re, time, requests
from email.utils import parsedate_to_datetime
U = {"User-Agent": "Mozilla/5.0 (compatible; personal-dashboard)", "Origin": "https://marain2018-crypto.github.io"}; out = {}
CN = "https://feeds.feedburner.com/rsscna/"; UD = "https://money.udn.com/rssfeed/news/1001/"
S = {"中央社產經": CN + "finance", "中央社國際": CN + "intworld", "中央社兩岸": CN + "mainland", "中央社科技": CN + "technology", "中央社政治": CN + "politics", "經濟日報要聞": UD + "10846?ch=money", "經濟日報國際": UD + "5588?ch=money", "經濟日報證券": UD + "5590?ch=money", "經濟日報產業": UD + "5591?ch=money", "經濟日報兩岸": UD + "5589?ch=money",
     "自由財經": "https://news.ltn.com.tw/rss/business.xml", "自由國際": "https://news.ltn.com.tw/rss/world.xml", "ETtoday財經": "https://feeds.feedburner.com/ettoday/finance", "Yahoo台股": "https://tw.stock.yahoo.com/rss?category=tw-market", "Yahoo國際": "https://tw.stock.yahoo.com/rss?category=intl-markets", "CNBC頭條": "https://www.cnbc.com/id/100003114/device/rss/rss.html", "CNBC經濟": "https://www.cnbc.com/id/20910258/device/rss/rss.html", "MarketWatch": "https://feeds.content.dowjones.io/public/rss/mw_topstories", "BBC商業": "https://feeds.bbci.co.uk/news/business/rss.xml", "BBC世界": "https://feeds.bbci.co.uk/news/world/rss.xml", "聯準會": "https://www.federalreserve.gov/feeds/press_all.xml", "BLS": "https://www.bls.gov/feed/bls_latest.rss", "BEA": "https://apps.bea.gov/rss/rss.xml", "白宮": "https://www.whitehouse.gov/feed/", "Google商業": "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=zh-TW&gl=TW&ceid=TW:zh-Hant"}
for k, u in S.items():
    try:
        q = requests.get(u, headers=U, timeout=25); x = q.content.decode("utf-8", "replace"); n = time.time(); a = []
        for d in re.findall(r"<pubDate>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</pubDate>", x, re.S):
            try: a.append((n - parsedate_to_datetime(d.strip()).timestamp()) / 60)
            except Exception: pass
        out[k] = {"http": q.status_code, "則": len(re.findall("<item", x)), "最新幾分鐘前": round(min(a)) if a else None, "24小時內": sum(v < 1440 for v in a), "CORS": q.headers.get("access-control-allow-origin"), "快取": q.headers.get("cache-control"), "最新": re.sub(r"<!\[CDATA\[|\]\]>|\s+", " ", (re.findall(r"<item.*?<title>(.*?)</title>", x, re.S) or [""])[0]).strip()[:60]}
    except Exception as e: out[k] = {"err": repr(e)[:110]}
    time.sleep(.5)
for k, u in {"公開資訊即時重訊": "https://mopsov.twse.com.tw/mops/web/t05sr01_1", "公開資訊新版": "https://mops.twse.com.tw/mops/#/web/home"}.items():
    try: q = requests.get(u, headers=U, timeout=25); x = q.content.decode("utf-8", "replace"); i = x.find("發言日期"); out[k] = {"http": q.status_code, "kb": len(x) // 1024, "片段": re.sub(r"<[^>]+>|\s+", " ", x[i:i + 1800])[:400] if i > 0 else re.sub(r"<[^>]+>|\s+", " ", x)[:200]}
    except Exception as e: out[k] = {"err": repr(e)[:110]}
for k, u in {"BLS API": "https://api.bls.gov/publicAPI/v1/timeseries/data/CES0000000001", "FinMind": "https://api.finmindtrade.com/api/v4/data?dataset=CrudeOilPrices&data_id=WTI&start_date=2026-12-25", "FF": "https://nfs.faireconomy.media/ff_calendar_thisweek.json"}.items():
    try: q = requests.get(u, headers=U, timeout=25); out[k] = {"http": q.status_code, "CORS": q.headers.get("access-control-allow-origin"), "更新": q.headers.get("last-modified"), "快取": q.headers.get("cache-control")}
    except Exception as e: out[k] = {"err": repr(e)[:110]}
json.dump(out, open("news_check.json", "w"), ensure_ascii=False, indent=1)
