"""可轉債最新一天的資料，用公開金鑰加密後輸出（cb_now.bin），只有做模板的人解得開。"""
import gzip, json, os, time, requests, numpy as np, pandas as pd
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import cb_bt, cb, chip, update
PUB = b"""-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAoAjq1/WnXfwBeB9JdlcY
qtFRZPLfWB5eoGIzmfIjK9JOB3J6KoY8S7gmYAqRx2w582d0rgHp6Z9Y9798C1Ch
4xdHi0C+P46cL5Mq3x2hvcpEwSrrzbUobnx+tOgOn2UNf6C+1z3wlKBCfKREEzLV
5tcmYO8zwFMC4ZagQPjDC1Jska8ajLklUjL7KKo4uKbiU6NGU1hwB9MmVoxwH1PX
PoGkA0Rr1FevDj9i0NKWnyBh0b+P5bDRts7k9Ll7pU4qXsYR7UHTlywd3fAFjy7l
gaoa20MXY3ibE/ru1hI3Z7Ppx1bE0idJhi3OB/eg3cwJzFtDvXlmGcDR52e0NRqW
uKQLS0AlzXOouri1Ou7J5xiMRJ7BCvdo67Qea55r0uToPS3s4IER6YUgXiJudcII
PlD49pt1stSmCwrlKc48IicDBywQAlhuyg8uZVWy9Up3vK6IRRk9pmsxKPind+Fa
TJ/xDoj/m27sm17Dlxbwnj8ztTDsXVnwPKVNGL4Tq+MdAgMBAAE=
-----END PUBLIC KEY-----"""
R = cb_bt.read("cball"); ds = list(R); last = ds[-1]; win = ds[-260:]; live = R[last]["i"]; f = lambda x: x if isinstance(x, (int, float)) else None
def j(u):
    for i in range(4):
        try: r = requests.get(u, timeout=60, headers={"User-Agent": "Mozilla/5.0"}); r.raise_for_status(); return r.json()
        except Exception as e: print(u, repr(e)[:90]); time.sleep(8 * (i + 1))
    return []
iss = {x["BondCode"].strip(): [x["IssueDate"], x["MaturityDate"], x["PutOptionDate"], x["PutOptionPrice"], x["Guaranteed"], x["IssueAmount"], x["OutstandingAmount"], x["OutstandingChangeDate"], x["OutstandingChangeDescription"], x["Conversion/ExchangePriceAtIssuance"], x["ListingDate"], x["ListingStatus"], x["IssuerName"]] for x in j("https://www.tpex.org.tw/openapi/v1/bond_ISSBD5_data") if x["BondCode"].strip()}
names = update.stock_list(); by = {v[0]: (t, v[1], v[2]) for t, v in names.items()}; need = sorted({c[:4] for c in live if c[:4] in by}); data = update.download([by[c][0] for c in need]); prof = chip.profile({}, names); stk = {}
for c in need:
    x = data.get(by[c][0])
    if x is None or len(x) < 30: continue
    a = x.a; amt = (x.c * x.v / 1e8).rolling(20).mean(); m60, m240 = x.c.rolling(60).mean(), x.c.rolling(240).mean(); stk[c] = [by[c][1], by[c][2], (prof.get(c) or [""])[0], round(float(x.c.iloc[-1]), 2), round(float(x.c.iloc[-1] / x.c.iloc[-2] - 1) * 100, 2), round(float(amt.iloc[-1]), 2), None if m60.isna().iloc[-1] else round(float(m60.iloc[-1]), 2), None if m240.isna().iloc[-1] else round(float(m240.iloc[-1]), 2), x.index[-1].strftime("%Y-%m-%d"), round(float(x.v.iloc[-5:].mean() / max(1, x.v.iloc[-25:-5].mean())), 2), (prof.get(c) or [0, 0])[1]]
ser = {c: [[f((R[d]["i"].get(c) or [None] * 17)[k]) for d in win] for k in (3, 14, 15)] + [[((R[d].get("t") or {}).get(c) or [None] * 6)[4] for d in win]] for c in live}
ADJ_ = {c: v for c, v in cb.adjust(range(2018, 2028)).items()}; print("公告", len(ADJ_), sum(map(len, ADJ_.values())))
out = json.dumps({"day": last, "days": win, "live": live, "t": R[last].get("t"), "iss": iss, "stk": stk, "ser": ser, "adj": ADJ_}, ensure_ascii=False, separators=(",", ":")).encode()
key, nonce = os.urandom(32), os.urandom(12); pub = serialization.load_pem_public_key(PUB); ek = pub.encrypt(key, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
open("cb_now.bin", "wb").write(ek + nonce + AESGCM(key).encrypt(nonce, gzip.compress(out, 9), None)); print("完成", last, len(live), "檔", len(iss), len(stk), os.path.getsize("cb_now.bin"))
# 1798825292
