"""試查「轉換(附認股權)公司債公告彙總表」：記錄表單欄位、各區塊標題與轉換價調整的寫法。"""
import json, re, time, html, traceback, requests
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"; out = {}; M = "https://mopsov.twse.com.tw/mops/web/"
txt = lambda h: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style).*?</\1>|<!--.*?-->", " ", h, flags=re.S)))).strip()
try:
    h = S.get(M + "t108sb08_1_q2", timeout=40).content.decode("utf-8", "replace")
    i = h.find("ajax_t108sb08"); out["表單"] = [re.sub(r"\s+", " ", t)[:220] for t in re.findall(r"<(?:input|select|form)[^>]+>", h[max(0, i - 300):]) if "onKey" not in t][:60]; time.sleep(3)
    sel = re.search(r'name="month".*?</select>', h, re.S); out["月份選項"] = re.findall(r'value=["\']?(\w*)', sel[0])[:14] if sel else ""; sel = re.search(r'name="TYPEK".*?</select>', h, re.S); out["市場選項"] = re.findall(r'value=["\']?(\w*)', sel[0]) if sel else ""
    base = {"step": "1", "firstin": "ture", "off": "1", "keyword4": "", "code1": "", "TYPEK2": "", "checkbtn": "", "queryName": "", "inpuType": "co_id", "encodeURIComponent": "1"}
    for mk, y, m, ex in (("otc", 115, "08", {}), ("otc", 115, "8", {}), ("otc", 115, "08", {"b_date": "1", "e_date": "31"}), ("otc", 115, "12", {}), ("sii", 115, "08", {}), ("otc", 110, "08", {})):
        d = {**base, "TYPEK": mk, "co_id_1": "", "co_id_2": "", "year": str(y), "month": m, "b_date": "", "e_date": "", **ex}
        r = S.post(M + "ajax_t108sb08_1_q2", data=d, timeout=90, headers={"Referer": M + "t108sb08_1_q2"}); t = r.content.decode("utf-8", "replace"); rows = [[txt(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", x, re.S)] for x in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S)]
        adj = [x for x in rows if any("調整為" in c or "重設" in c or "調整" in c for c in x)]
        out[f"{mk}{y}-{m}-{len(ex)}"] = {"原文": t[:3200] if len(t) < 5000 else "", "狀態": r.status_code, "長度": len(t), "標題": [txt(x) for x in re.findall(r"<(?:center|font|h\d|b|span|div)[^>]*>([^<]*公告[^<]*)<", t)][:60], "列": len(rows), "調整": len(adj), "調整樣本": [a[:-1] for a in adj[:25]], "其他樣本": [a[:-1] for a in rows if a and not any("停止受理" in c or "調整" in c or "公司代號" in c or "開始之轉換" in c or "開始上市" in c for c in a)][:30], "開頭": txt(t)[:200]}
        time.sleep(5)
except Exception: out["錯誤"] = traceback.format_exc()[-1500:]
json.dump(out, open("cb_check.json", "w"), ensure_ascii=False, indent=1)
