"""把已抓到的權證歷史加總成正式網站用的格式，用網站密碼加密後輸出。沒有密碼就不輸出。"""
import gzip, json, os, sys
from collections import Counter
from pathlib import Path

import update, warrant_live as live
import warrant

pw = os.environ.get("SITE_PASSWORD", "")
if len(pw) < 12:
    sys.exit("沒有網站密碼，不輸出")
names = {v[0]: v[1] for v in update.stock_list().values()}
files, learn = sorted(Path("hist").glob("*.json.gz")), {}
read = lambda f: json.loads(gzip.decompress(f.read_bytes()))
for f in files:
    if f.name[:2] == "上市":
        for x in read(f):
            if len(x[2]) == 4 and x[2].isdigit():
                learn.setdefault(x[1][:-7].strip(), Counter())[x[2]] += 1
learn = {k: v.most_common(1)[0][0] for k, v in learn.items()}
look, res, q = live.lookup(names), {m: {} for m in live.MK}, Counter()
both = sorted({f.name[3:13] for f in files if f.name[:2] == "上市"} & {f.name[3:13] for f in files if f.name[:2] == "上櫃"})[-live.KEEP:]
for f in files:
    m, d = f.name[:2], f.name[3:13]
    if d not in both:
        continue
    rows = read(f)
    for x in rows:
        if not x[2] or x[2][0] == "?":
            x[2] = learn.get(x[1][:-7].strip()) or look(x[1])
        q["列"] += 1; q["對不到"] += not x[2]
    res[m][d] = live.total(rows)
n = [len(res["上市"][d]) + len(res["上櫃"][d]) for d in both]
Path("seed").mkdir(exist_ok=True)
update.Vault(pw).write(Path("seed/wrhist.json"), {**res, "det": {}})
live.note("notice", f"種子檔 {both[0]}～{both[-1]} 共 {len(both)} 天，每天 {min(n)}～{max(n)} 檔股票，{dict(q)}")
Path("seed/info.json").write_text(json.dumps({"天數": len(both), "從": both[0], "到": both[-1], "每天股票": [min(n), max(n)], **q}, ensure_ascii=False))
