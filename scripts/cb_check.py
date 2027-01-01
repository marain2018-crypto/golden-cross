"""試查「轉換(附認股權)公司債公告彙總表」（網頁實際查詢的位址）。"""
import json, re, time, html, traceback, requests
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"; out = {}; M = "https://mopsov.twse.com.tw/mops/web/"
txt = lambda h: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style).*?</\1>|<!--.*?-->", " ", h, flags=re.S)))).strip()
try:
    for mk, y, m in (("otc", 115, "08"), ("otc", 115, "12"), ("sii", 115, "08"), ("otc", 115, ""), ("otc", 108, "08"), ("otc", 113, "")):
        t0 = time.time(); r = S.post(M + "ajax_t108sb08_1", data={"run": "", "step": "1", "TYPEK": mk, "co_id_1": "", "co_id_2": "", "year": y, "month": m, "day1": "", "day2": "", "coid": "", "firstin": "true"}, timeout=180); t = r.content.decode("utf-8", "replace"); parts = re.split(r"(轉\(交\)換公司債[^<]{2,24}公告|附認股權公司債[^<]{2,24}公告)\s*<", t); sec = {}
        for a, b in zip(parts[1::2], parts[2::2]): sec[a] = [[txt(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", x, re.S)] for x in re.findall(r"<tr[^>]*>(.*?)</tr>", b, re.S)]
        out[f"{mk}{y}-{m}"] = {"狀態": r.status_code, "長度": len(t), "秒": round(time.time() - t0, 1), "區塊": {a: len(b) for a, b in sec.items()}, "樣本": {a: b[:6] + [x for x in b if re.search("47602|45811|47148|47491|13166|17863|17272", " ".join(x))] for a, b in sec.items()}, "寫法": sorted({re.sub(r"\d+", "9", x[-2])[-60:] for b in sec.values() for x in b if len(x) > 3 and "價格" in x[-2]})[:25], "原文": txt(t)[:300] if len(t) < 5000 else ""}
        time.sleep(5)
except Exception: out["錯誤"] = traceback.format_exc()[-1500:]
json.dump(out, open("cb_check.json", "w"), ensure_ascii=False, indent=1)
