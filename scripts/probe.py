"""估算權證淨買金額的規模：只輸出檔數，不含任何股票代號。"""
import json, re, time, requests
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
def n(s):
    s = re.sub(r"[,\s]", "", str(s))
    try: return float(s)
    except ValueError: return 0.0
def get(u):
    for k in range(4):
        try:
            q = requests.get(u, headers=UA, timeout=90); q.raise_for_status(); j = q.json(); time.sleep(4); return j
        except Exception as e: err = e; time.sleep(8 + 8 * k)
    raise err
T, P = "https://www.twse.com.tw/rwd/zh/", "https://www.tpex.org.tw/www/zh-tw/"
days = ["20261224", "20261228", "20261229", "20261230", "20261231"]
B = get("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap37_O")
und = {r["權證代號"].strip(): r["標的證券/指數"].strip() for r in B}
out = {"櫃買標的寫法": sorted({re.sub(r"\d", "9", re.sub(r"[\u4e00-\u9fff]+", "中", v)) for v in und.values()})[:12]}
for d in days:
    try:
        S, tot, miss, rowsn = {}, 0, 0, 0
        for kind, sg in (("0999", 1), ("0999P", -1)):
            t = get(T + f"fund/T86?date={d}&selectType={kind}&response=json")
            if t.get("stat") != "OK": raise ValueError("休市 " + str(t.get("stat")))
            m = max((x for x in get(T + f"afterTrading/MI_INDEX?date={d}&type={kind}&response=json")["tables"] if x.get("data")), key=lambda x: len(x["data"]))
            F = m["fields"]; c, v, a, u, cl = (F.index(x) for x in ("證券代號", "成交股數", "成交金額", "標的代號", "收盤價"))
            M = {r[c].strip(): r for r in m["data"]}; tot += sum(n(r[a]) for r in m["data"])
            for r in t["data"]:
                q = M.get(r[0].strip()); rowsn += 1
                if not q or not n(q[v]): miss += 1; continue
                S.setdefault(q[u].strip(), [0, 0])[0 if sg > 0 else 1] += -n(r[17]) * n(q[a]) / n(q[v])
        dd = f"{d[:4]}%2F{d[4:6]}%2F{d[6:]}"
        t = get(P + f"insti/dailyTrade?type=Daily&sect=WW&date={dd}&response=json")["tables"][0]
        m = get(P + f"afterTrading/dailyQuotes?date={dd}&id=&response=json")["tables"][0]
        F = m["fields"]; v, a = F.index("成交股數"), F.index("成交金額(元)")
        M = {str(r[0]).strip(): r for r in m["data"]}; ot = 0
        for r in t["data"]:
            k = str(r[0]).strip(); q = M.get(k); rowsn += 1
            if not q or not n(q[v]) or k not in und: miss += 1; continue
            ot += n(q[a])
            # 避險買賣超在第 17~19 欄（自行買賣 14~16、避險 17~19、合計 20~22）
            S.setdefault(und[k], [0, 0])[1 if "售" in r[1] else 0] += -n(r[19]) * n(q[a]) / n(q[v])
        x = sorted(s[0] for s in S.values())
        out[d] = {"權證列": rowsn, "沒對到": miss, "標的": len(S), "上市權證成交億": round(tot / 1e8, 1), "上櫃億": round(ot / 1e8, 1),
                  "認購淨買>300萬": sum(i > 3e6 for i in x), ">500萬": sum(i > 5e6 for i in x), ">1000萬": sum(i > 1e7 for i in x), ">3000萬": sum(i > 3e7 for i in x), "最大(萬)": round(x[-1] / 1e4), "中位(萬)": round(x[len(x) // 2] / 1e4, 1), "<-500萬": sum(i < -5e6 for i in x)}
    except Exception as e: out[d] = repr(e)[:200]
    print(d, out[d])
json.dump(out, open("probe.json", "w"), ensure_ascii=False, indent=1)
