"""抓權證歷史（新到舊），存在 GitHub 的暫存區；中斷後可以接著抓。只輸出筆數，不含股票代號。第 3 版：每 1.5 小時存一次"""
import gzip, json, os, sys, threading, time
from pathlib import Path

import yfinance as yf

import chip, warrant

END, START = time.time() + float(sys.argv[1]) * 3600, sys.argv[2]
H = Path("hist"); H.mkdir(exist_ok=True)
days = [str(d.date()) for d in yf.Ticker("2330.TW").history(start=START, auto_adjust=False).index][::-1]
log = {"上市": [0, 0, []], "上櫃": [0, 0, []]}


def work(m, fn):
    bad = 0
    for d in days:
        p = H / f"{m}-{d}.json.gz"
        if p.exists():
            log[m][0] += 1
            continue
        if time.time() > END or bad >= 6:
            continue
        try:
            r = fn(d)
            if not r:
                raise ValueError("沒有資料")
            p.write_bytes(gzip.compress(json.dumps(r, ensure_ascii=False, separators=(",", ":")).encode(), 6))
            log[m][0] += 1; log[m][1] += 1; bad = 0
        except Exception as e:
            bad += 1
            log[m][2].append(f"{d} {type(e).__name__} {str(e)[:60]}")
            time.sleep(60)
        if log[m][1] % 20 == 1:
            print(time.strftime("%H:%M"), m, d, log[m][:2], flush=True)


ts = [threading.Thread(target=work, args=a) for a in (("上市", warrant.twse), ("上櫃", warrant.tpex))]
[t.start() for t in ts]; [t.join() for t in ts]
out = {m: {"完成": v[0], "這次": v[1], "共": len(days), "錯誤": v[2][:8]} for m, v in log.items()}
chip.note("notice", "權證歷史 " + json.dumps(out, ensure_ascii=False)[:900], ) if hasattr(chip, "note") else None
print(json.dumps(out, ensure_ascii=False, indent=1))
