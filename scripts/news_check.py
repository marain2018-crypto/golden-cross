"""策略八／九正式程式的真實連線測試。輸出統計與標題分類結果（公開新聞標題），不輸出個股名單。"""
import json, time, sys
import news, chipsx
out = {}; t = time.time()
a = news.build({}, None); out["秒"] = round(time.time() - t, 1); out["錯誤"] = a["bad"]; out["數量"] = {k: sum(x["k"] == k for x in a["feed"]) for k in ("國際", "國內", "公司", "數據")}; out["分析"] = a["an"]
out["標題"] = [[time.strftime("%d %H:%M", time.gmtime(x["t"] + 28800)), x["k"], x["d"], x["p"], x.get("q"), x["h"][:60], x["s"], x.get("m"), x.get("w")] for x in a["feed"] if x["k"] != "公司"][:140]
out["公告分類"] = {}
for x in a["feed"]:
    if x["k"] == "公司": out["公告分類"][x["g"]] = out["公告分類"].get(x["g"], 0) + 1
out["行事曆"] = [[e["d"], e["t"], e["a"], e["p"], e["n"], e["pv"], e["fc"], e["ac"]] for e in a["ev"]][:45]; out["指標"] = {k: (v[-2:] if isinstance(v, list) else v) for k, v in a["g"].items()}
t = time.time(); b = news.build(a, None); out["第二次"] = [round(time.time() - t, 1), len(a["feed"]), len(b["feed"]), b["bad"]]
try: out["公布值測試"] = {k: news.released({"k": k, "d": d}) for k, d in (("nfp", "2026-12-04"), ("ue", "2026-12-04"), ("cpi", "2026-12-10"), ("ppi", "2026-12-15"))} | {"fed": news.fomc("2026-12-09")}
except Exception as e: out["公布值測試"] = repr(e)[:100]
t = time.time(); days = ["2026-12-25", "2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31"]; h, e = chipsx.update({}, days); out["籌碼"] = {"秒": round(time.time() - t), "錯": e, "借券": {m: {d: len(v) for d, v in h["sbl"][m].items()} for m in h["sbl"]}, "當沖": {m: {d: len(v) for d, v in h["dt"][m].items()} for m in h["dt"]}, "集保": {d: len(v) for d, v in h["td"].items()}}
json.dump(out, open("news_check.json", "w"), ensure_ascii=False, indent=1)
