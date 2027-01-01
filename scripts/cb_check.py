"""可轉債免費資料來源測試：只記錄哪些網址能用、有哪些欄位、各幾列樣本。"""
import json, re, time, requests
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"
out = {}
def get(name, url, **k):
    try:
        r = S.get(url, timeout=60, **k); o = {"狀態": r.status_code, "類型": r.headers.get("content-type"), "長度": len(r.content), "網址": r.url[:200]}
        raw = r.content
        try: t = raw.decode("utf-8")
        except UnicodeDecodeError: t = raw.decode("cp950", "replace")
        try:
            j = json.loads(t)
            if isinstance(j, list): o["筆數"], o["樣本"] = len(j), j[:3]
            else: o["鍵"] = list(j)[:20]; o["樣本"] = json.dumps(j, ensure_ascii=False)[:1800]
        except ValueError: o["文字"] = t[:1500]
        out[name] = o; print(name, o["狀態"], o["長度"]); return r, t
    except Exception as e: out[name] = {"錯誤": repr(e)[:200]}; print(name, repr(e)[:100]); return None, ""
r, t = get("swagger", "https://www.tpex.org.tw/openapi/swagger.json")
try:
    j = json.loads(t); out["債券路徑"] = {p: [v["get"].get("summary"), v["get"].get("tags")] for p, v in j["paths"].items() if re.search("bond|cb|轉換|債", p + json.dumps(v.get("get", {}).get("summary"), ensure_ascii=False) + str(v.get("get", {}).get("tags")), re.I)}
    out["swagger"].pop("樣本", None)
    for p in list(out["債券路徑"]):
        if re.search(r"cb|convert|轉", p + str(out["債券路徑"][p]), re.I): get("openapi " + p, "https://www.tpex.org.tw/openapi/v1" + p); time.sleep(1)
except Exception as e: out["swagger解析"] = repr(e)
B = "https://www.tpex.org.tw/storage/bond_zone/tradeinfo/cb"
for d in ("20261231", "20261230", "20240102", "20200102", "20160104"):
    for f in ("RSta0113", "RSdrs001"):
        get(f"{f} {d}", f"{B}/{d[:4]}/{d[:6]}/{f}.{d}-C.csv"); time.sleep(1)
for k, v in {"cbDaily": "https://www.tpex.org.tw/www/zh-tw/bond/cbDaily?date=2026/12/31&response=json", "發行資料": "https://www.tpex.org.tw/www/zh-tw/bond/publish?response=json", "data.gov 11406": "https://data.gov.tw/api/v2/rest/dataset/11406"}.items(): get(k, v); time.sleep(1)
m = re.findall(r'https?://[^"\\ ]+', json.dumps(out.get("data.gov 11406", {}), ensure_ascii=False)); 
for i, u in enumerate([u for u in dict.fromkeys(m) if "tpex" in u and "openapi" not in u][:3]): get(f"發行檔{i}", u)
for ds, k in (("TaiwanStockConvertibleBondInfo", {}), ("TaiwanStockConvertibleBondDaily", {"data_id": "15142", "start_date": "2026-12-01"}), ("TaiwanStockConvertibleBondDailyOverview", {"data_id": "15142", "start_date": "2026-12-01"}), ("TaiwanStockConvertibleBondInstitutionalInvestors", {"data_id": "15142", "start_date": "2026-12-01"})):
    get("FinMind " + ds, "https://api.finmindtrade.com/api/v4/data", params={"dataset": ds, **k}); time.sleep(2)
json.dump(out, open("cb_check.json", "w"), ensure_ascii=False, indent=1)
