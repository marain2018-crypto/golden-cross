"""策略八個股籌碼的歷史（法人、融資券、借券、當沖；新到舊），存在 GitHub 暫存區，中斷可接著抓。只輸出筆數，不含股票代號。"""
import gzip, json, sys, threading, time
from pathlib import Path
import chip, chipsx, inst, margin
END, START = time.time() + float(sys.argv[1]) * 3600, sys.argv[2]
H = Path("cxh"); H.mkdir(exist_ok=True)
days = [str(d.date()) for d in chip.index_history("TAIEX", START).index][::-1]
log = {m: [0, 0, []] for m in chipsx.MK}
def one(m, d):
    r = {}
    for k, f in (("in", lambda: inst.get(m, d)), ("mg", lambda: margin.get(m, d)), ("sb", lambda: chipsx.get("sbl", m, d)), ("dt", lambda: chipsx.get("dt", m, d))):
        v = f()
        if not v: raise ValueError(k + " 沒有資料")
        r[k] = {c: ([x[0] - x[1], x[2] - x[3], x[4] - x[5]] if k == "in" else x[:2] if k == "mg" else x) for c, x in v.items()}
        time.sleep(2.2)
    return r
def work(m):
    bad = 0
    for d in days:
        p = H / f"{m}-{d}.json.gz"
        if p.exists(): log[m][0] += 1; continue
        if time.time() > END or bad >= 6: continue
        try: p.write_bytes(gzip.compress(json.dumps(one(m, d), separators=(",", ":")).encode(), 6)); log[m][0] += 1; log[m][1] += 1; bad = 0
        except Exception as e: bad += 1; log[m][2].append(f"{d} {type(e).__name__} {str(e)[:60]}"); time.sleep(45)
        if log[m][1] % 20 == 1: print(time.strftime("%H:%M"), m, d, log[m][:2], flush=True)
ts = [threading.Thread(target=work, args=(m,)) for m in chipsx.MK]; [t.start() for t in ts]; [t.join() for t in ts]
out = {m: {"完成": v[0], "這次": v[1], "共": len(days), "錯誤": v[2][:6]} for m, v in log.items()}
chipsx.note("notice", "個股籌碼歷史 " + json.dumps(out, ensure_ascii=False)[:380]); print(json.dumps(out, ensure_ascii=False, indent=1))
