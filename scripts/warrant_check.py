"""檢查權證資料解析與「權證→股票」對應是否正確。只輸出筆數。"""
import json, time
import warrant as w
out = {}
for d in ("2026-12-31", "2025-04-07", "2024-01-03"):
    for m, fn in (("上市", w.twse), ("上櫃", w.tpex)):
        t = time.time()
        try:
            r = fn(d); S = {}
            for x in r:
                if x[3] > 0 and x[6]: S[x[2]] = S.get(x[2], 0) + x[4] * x[7] / x[6]
            out[f"{d} {m}"] = {"列": len(r), "購": sum(x[3] > 0 for x in r), "沒標的": sum(not x[2] or x[2][0] == "?" for x in r), "沒標的例": sorted({f"{x[2]}<{x[1][:-7]}" for x in r if not x[2] or x[2][0] == "?"})[:12], "標的": len(S), "有淨買賣但沒成交": sum(x[6] == 0 for x in r),
                               "成交億": round(sum(x[7] for x in r) / 1e8, 2), "其他法人參與": sum(x[5] != 0 for x in r), ">500萬": sum(v > 5e6 for v in S.values()), ">1000萬": sum(v > 1e7 for v in S.values()), "秒": round(time.time() - t)}
            if d == "2026-12-31" and m == "上櫃": O = {x[0]: x for x in r}
        except Exception as e:
            out[f"{d} {m}"] = repr(e)[:200]
        print(d, m, out[f"{d} {m}"], flush=True)
try:
    B = w.get("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap37_O")
    N = {x["SecuritiesCompanyCode"].strip(): x["CompanyName"].strip() for x in w.get("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes")}
    und = {r["權證代號"].strip(): r["標的證券/指數"].strip() for r in B}
    ok = bad = blank = nolist = 0; ex = {}; ng = set()
    for c, x in O.items():
        if c not in und: nolist += 1
        elif not x[2]: blank += 1; ex[und[c]] = ex.get(und[c], 0) + 1
        elif N.get(x[2]) == und[c]: ok += 1
        else: bad += 1; ng.add(f"{und[c]}!{N.get(x[2])}<{x[1][:-7]}")
    nm = set(N.values())
    out["對應檢查"] = {"相同": ok, "不同": bad, "對不到": blank, "官方清單沒有": nolist, "不同的": sorted(ng)[:20], "對不到的": sorted(ex)[:20], "其中不是上櫃股票": sum(k not in nm for k in ex), "不是股票的權證數": sum(v for k, v in ex.items() if k not in nm)}
except Exception as e:
    out["對應檢查"] = repr(e)[:200]
json.dump(out, open("check.json", "w"), ensure_ascii=False, indent=1)
