"""策略五第三輪：用正式程式的規則與含息指數，確認要上線的條件。只輸出統計數字到 bt3.json。"""
import json, time
from collections import Counter

import chip, surge, update

t0 = time.time()
names = update.stock_list()
data = update.download(list(names))
day = Counter(x.index[-1] for x in data.values()).most_common(1)[0][0]
prof, idx, sig = chip.profile({}, names), chip.indexes(day), {}
for t, x in data.items():
    x = x[x.index <= day]
    data[t] = x = x[(x.c > 0) & (x.h > 0) & (x.l > 0)].dropna()
    if len(x) >= 30:
        sig[t] = surge.compute(x)["d"].to_numpy()
t1 = time.time()
res = chip.studies(names, data, idx, prof, day, sig, {}, {})
res["sec"] = [round(t1 - t0), round(time.time() - t1)]
res["tr"] = {m: "t" in x for m, x in idx.items()}
json.dump(res, open("bt3.json", "w"), ensure_ascii=False, indent=0, default=float)
chip.note("notice", f"第三輪回測完成 {res['sec']} 秒，含息指數 {res['tr']}")
