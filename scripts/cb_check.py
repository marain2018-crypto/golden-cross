"""找「最新轉換價」的整批官方來源：只記錄網址、欄位與少量樣本。"""
import json, re, time, html, requests
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"; out = {}
txt = lambda h: re.sub(r"\s+", " ", html.unescape(re.sub(r"<(script|style).*?</\1>|<[^>]+>", " ", h, flags=re.S))).strip()
def get(name, url, data=None, keep=2500, raw=False, **k):
    try:
        r = S.post(url, data=data, timeout=40, **k) if data is not None else S.get(url, timeout=40, **k)
        t = r.content.decode("utf-8", "replace"); o = {"狀態": r.status_code, "長度": len(t), "網址": r.url[:160], "文字": (t if raw else txt(t))[:keep]}; out[name] = o; print(name, r.status_code, len(t)); return t
    except Exception as e: out[name] = {"錯誤": repr(e)[:200]}; print(name, repr(e)[:90]); return ""
T = "https://www.tpex.org.tw"
for u in ("/zh-tw/index.html", "/zh-tw/bond/index.html", "/zh-tw/sitemap.html", "/zh-tw/bond/issue/cb.html"):
    h = get("櫃買 " + u, T + u, keep=200); L = re.findall(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', h, re.S); out["連結 " + u] = [[a, txt(b)] for a, b in L if re.search("bond|轉換|可轉", a + b)][:150]; time.sleep(1)
M = "https://mopsov.twse.com.tw/mops/web/"
for p in ("t120sg03", "t05st01", "t146sb10", "t120sb02_q1", "index"):
    h = get("觀測站 " + p, M + p, keep=300); f = re.findall(r"<form.*?</form>", h, re.S); out["表單 " + p] = [re.sub(r"\s+", " ", x)[:3500] for x in f if re.search("轉換|bond|co_id|t120|t05|t146", x)][:4]; out["選單 " + p] = sorted({(a, txt(b)) for a, b in re.findall(r'<a[^>]+href=[\'"]?([^\'" >]+)[^>]*>(.*?)</a>', h, re.S) if re.search("t120|t98|t116|轉換|公司債", a + b)})[:80]; time.sleep(3)
get("重訊 勤凱", M + "ajax_t05st01", data={"encodeURIComponent": 1, "step": 1, "firstin": 1, "off": 1, "keyword4": "", "code1": "", "TYPEK2": "", "checkbtn": "", "queryName": "co_id", "inpuType": "co_id", "TYPEK": "all", "co_id": "4760", "year": "115", "month": "", "b_date": "", "e_date": ""}, keep=6000); time.sleep(3)
j = get("新站 API", "https://mops.twse.com.tw/mops/api/t05st01", data=None, keep=500)
json.dump(out, open("cb_check.json", "w"), ensure_ascii=False, indent=1)
