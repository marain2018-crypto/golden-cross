"""試查「轉換(附認股權)公司債公告彙總表」。"""
import json, re, time, html, requests
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"; out = {}; M = "https://mopsov.twse.com.tw/mops/web/"
txt = lambda h: re.sub(r"\s+", " ", html.unescape(re.sub(r"<(script|style).*?</\1>|<!--.*?-->|<[^>]+>", " ", h, flags=re.S))).strip()
for p in ("t108sb08_1_q2", "t108sb08"):
    h = S.get(M + p, timeout=40).content.decode("utf-8", "replace"); f = [x for x in re.findall(r"<form.*?</form>", h, re.S) if "autoComplete" not in x]; out["表單 " + p] = [re.sub(r"\s+", " ", re.sub(r"<!--.*?-->|style=\"[^\"]*\"|<option.*?</option>", "", x, flags=re.S))[:3800] for x in f]; time.sleep(3)
    act = [re.search(r'action=[\'"]([^\'"]+)', x)[1] for x in f]; out["動作 " + p] = act
    for x in f[:1]:
        inp = {}
        for t in re.findall(r"<input[^>]+>", x):
            n, v = re.search(r'name\s*=\s*[\'"]?([^\'"\s>]+)', t), re.search(r'value\s*=\s*[\'"]([^\'"]*)', t)
            if n and "button" not in t: inp[n[1]] = v[1] if v else ""
        for s in re.findall(r'<select[^>]*name\s*=\s*[\'"]?([^\'"\s>]+)', x): inp.setdefault(s, "")
        out["欄位 " + p] = inp
        for mk in ("sii", "otc"):
            d = {**inp, "TYPEK": mk, "year": "115", "month": "08"}
            r = S.post("https://mopsov.twse.com.tw" + re.search(r'action=[\'"]([^\'"]+)', x)[1], data=d, timeout=60); t = r.content.decode("utf-8", "replace"); out[f"查詢 {p} {mk}"] = {"長度": len(t), "文字": txt(t)[:3000], "原始": t[:200] + " … " + t[3000:5500]}
            for c in ("4760", "4581", "4714", "4749", "1727", "1316"):
                k = [m.start() for m in re.finditer(r">\s*" + c + r"\s*<", t)]
                if k: out[f"{p} {mk} {c}"] = [re.sub(r"\s+", " ", t[i:i + 1500]) for i in k[:3]]
            time.sleep(4)
json.dump(out, open("cb_check.json", "w"), ensure_ascii=False, indent=1)
