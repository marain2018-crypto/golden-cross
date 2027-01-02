"""盤後更新：抓上市＋上櫃普通股 → 篩 60MA 黃金交叉 240MA → 輸出 docs/data。
用法： python scripts/update.py          真實資料
       python scripts/update.py --demo   模擬資料（不連網）
"""
import argparse, base64, hashlib, hmac, json, os, re, shutil, sys, time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

import cb
import chip
import chipsx
import flow
import inst
import kd
import margin
import opt
import warrant
import world
from indicators import analyse

OUT = Path(__file__).resolve().parent.parent / "docs" / "data"
TPE = timezone(timedelta(hours=8))
# False = 一般股價（和 TradingView 預設、多數看盤軟體相同）；True = 還原除權息股價。
ADJUST = False
MIN_OK = 0.8      # 成功率低於 80% 就中止，不拿殘缺資料覆蓋網站
CHUNK = 80
DEMO_N = int(os.environ.get("DEMO_N", 900))
LISTS = [
    ("上市", ".TW", "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL", "Code", "Name"),
    ("上櫃", ".TWO", "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes", "SecuritiesCompanyCode", "CompanyName"),
]


class Vault:
    """有設定 SITE_PASSWORD 時，用 PBKDF2 + AES-256-GCM 加密所有輸出資料。"""
    ITER = 600_000

    def __init__(self, password):
        self.key = None
        if password:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            site = "golden-cross|" + os.environ.get("GITHUB_REPOSITORY", "local")
            self.salt = hashlib.sha256(site.encode()).digest()[:16]   # 每個網站不同，每天固定
            self.key = hashlib.pbkdf2_hmac("sha256", password.encode(), self.salt, self.ITER, 32)
            self.aes = AESGCM(self.key)

    def name(self, code):
        """加密時檔名也不透露股票代號。"""
        return hmac.new(self.key, code.encode(), "sha256").hexdigest()[:24] if self.key else code

    def write(self, path, obj):
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        if self.key:
            iv = os.urandom(12)
            b64 = lambda x: base64.b64encode(x).decode()
            text = json.dumps({"enc": 1, "iter": self.ITER, "salt": b64(self.salt), "iv": b64(iv),
                               "ct": b64(self.aes.encrypt(iv, text.encode(), None))})
        path.write_text(text, "utf-8")

    def read(self, b):
        if not b.get("enc"):
            return b
        un = base64.b64decode
        return json.loads(self.aes.decrypt(un(b["iv"]), un(b["ct"]), None))


def load_old(vault, name):
    """讀回上次發布在網站上的檔案；第一次、換過密碼或讀取失敗時回傳空的，從頭補。"""
    for i in range(3):
        try:
            owner, repo = os.environ["GITHUB_REPOSITORY"].split("/")
            q = requests.get(f"https://{owner}.github.io/{repo}/data/{name}", params={"t": int(time.time())}, timeout=120)
            if getattr(q, "status_code", 200) == 404:
                print(f"{name} 還不存在，從頭建立")
                return {}
            q.raise_for_status()
            return vault.read(q.json())
        except Exception as e:
            err = e
            time.sleep(5 * (i + 1))
    print(f"沒有可用的 {name}，重新補抓:", type(err).__name__)
    return {}


def demo_inst(names, days):
    rng = np.random.default_rng(7)
    res = {"上市": {}, "上櫃": {}}
    for d in days[-inst.DAYS:]:
        for m in res:
            res[m][d] = {c: [int(x) for x in rng.lognormal(12.5, 1, 6) * np.repeat([3, .6, .4], 2) * np.repeat(rng.random(3) > .15, 2)]
                         for c, _, k in names.values() if k == m}
    return res


def options(vault, is_demo):
    """策略三。來源失敗時沿用網站上一份，不影響其他功能。"""
    try:
        if is_demo:
            import opt_demo
            o, ins, fut, bars, daily = opt_demo.make()
            ds = sorted(o)
            old = {d: [s for s in (opt.summary(t, c, datetime.fromisoformat(d).date()) for c, t in opt.tables(o[d]).items()) if s] for d in ds[:-2]}
            res, _ = opt.build({d: o[d] for d in ds[-2:]}, old, ins, fut, bars, daily)
        else:
            res, hist = opt.run(load_old(vault, "opthist.json"))
            vault.write(OUT / "opthist.json", hist)
        print("選擇權", res["date"], "歷史", res["bt"]["days"], "天")
    except Exception as e:
        print("選擇權資料更新失敗，沿用上一份:", type(e).__name__, e)
        res = load_old(vault, "opt.json")
        hist = load_old(vault, "opthist.json")
        if hist:
            vault.write(OUT / "opthist.json", hist)
    if res:
        vault.write(OUT / "opt.json", res)
    return res.get("date")


def strong(vault, is_demo, names, data, flows, day, sig, vps):
    """策略五。失敗時頁面顯示原因，不沿用前一天的名單；已存的紀錄不會遺失。回傳 (每檔摘要, 資料日期)。"""
    try:
        if is_demo:
            page, _, each = chip.demo(names, data, flows, day, sig, vps)
        else:
            old, hist = load_old(vault, "chiplog.json"), load_old(vault, "chiphist.json")
            vault.write(OUT / "chiplog.json", old)
            vault.write(OUT / "chiphist.json", hist)          # 先原樣寫回，後面就算失敗也不會遺失
            hist = chip.keep(hist, flows)
            vault.write(OUT / "chiphist.json", hist)
            old["prof"] = chip.profile(old.get("prof"), names)
            vault.write(OUT / "chiplog.json", old)
            page, state, each = chip.run(names, data, flows, day, old, chip.indexes(day), hist, sig, vps, chip.disposal(day))
            vault.write(OUT / "chiplog.json", state)
        vault.write(OUT / "chip.json", page)
        return each, page["date"]
    except Exception as e:
        import traceback
        at = traceback.extract_tb(e.__traceback__)[-1]
        why = f"{type(e).__name__} {e}（{Path(at.filename).name} {at.lineno}）"
        chip.note("error", why)
        vault.write(OUT / "chip.json", {"fail": f"{day:%Y-%m-%d} 的強勢族群沒有算成功。為避免誤用，不顯示前一天的名單，請等下一次更新。原因：{why[:300]}"})
        return {}, None


def stock_list():
    res = {}
    for market, suffix, url, ck, nk in LISTS:
        for attempt in range(4):
            try:
                q = requests.get(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}, timeout=40)
                q.raise_for_status()
                got = {x[ck].strip() + suffix: (x[ck].strip(), x[nk].strip(), market)
                       for x in q.json() if re.fullmatch(r"[1-9]\d{3}", x[ck].strip())}   # 只留普通股
                if not got:
                    raise ValueError("清單是空的")
                res.update(got)
                print(f"{market}: {len(got)} 檔")
                break
            except Exception as e:
                print(f"{market}清單第 {attempt + 1} 次失敗: {e}")
                time.sleep(5 * (attempt + 1))
        else:
            sys.exit(f"無法取得{market}股票清單，保留舊資料")
    return res


def download(tickers):
    import yfinance as yf
    res, todo = {}, list(tickers)
    for rnd in range(3):
        for i in range(0, len(todo), CHUNK):
            part = todo[i:i + CHUNK]
            try:
                raw = yf.download(part, period="7y", interval="1d", auto_adjust=ADJUST, group_by="ticker",
                                  threads=4, progress=False, timeout=30)
            except Exception as e:
                print("下載失敗:", e)
                raw = None
            if raw is not None and len(raw):
                have = set(raw.columns.get_level_values(0))
                for t in part:
                    if t not in have:
                        continue
                    x = raw[t][["Open", "High", "Low", "Close", "Volume"]].dropna()
                    if len(x):
                        x.columns = list("ohlcv")
                        adj = raw[t]["Adj Close"] if "Adj Close" in raw[t] else x.c
                        x["a"] = adj.reindex(x.index).fillna(x.c)      # 還原股價，只給策略五算報酬用（要在改時區之前對齊）
                        x.index = pd.DatetimeIndex(x.index).tz_localize(None)
                        res[t] = x
            time.sleep(1.5)
        todo = [t for t in tickers if t not in res]
        print(f"第 {rnd + 1} 輪：成功 {len(res)}，剩 {len(todo)}")
        if not todo:
            break
        time.sleep(30)
    return res


def warrants(vault, is_demo, names, data, day, sig):
    """策略六。失敗時頁面顯示原因，不沿用前一天的名單；已抓的歷史不會遺失。回傳 (每檔摘要, 資料日期)。"""
    try:
        err = None
        if is_demo:
            hist = warrant.demo(names, data, day)
        else:
            hist = warrant.start(load_old(vault, "wrhist.json"), vault)
            vault.write(OUT / "wrhist.json", hist)            # 先原樣寫回，後面就算失敗也不會遺失
            days = [d.strftime("%Y-%m-%d") for d, n in sorted(Counter(i for x in data.values() for i in x.index[-warrant.KEEP - 5:]).items())
                    if d <= day and n > len(data) * .5]
            hist, err = warrant.update(hist, days, {v[0]: v[1] for v in names.values()})
            vault.write(OUT / "wrhist.json", hist)
        page, each = warrant.page(hist, names, data, err, sig)
        vault.write(OUT / "wr.json", page)
        return each, page["date"], page
    except Exception as e:
        import traceback
        at = traceback.extract_tb(e.__traceback__)[-1]
        why = f"{type(e).__name__} {e}（{Path(at.filename).name} {at.lineno}）"
        warrant.note("error", why)
        vault.write(OUT / "wr.json", {"fail": f"{day:%Y-%m-%d} 的權證追蹤沒有算成功。為避免誤用，不顯示前一天的名單，請等下一次更新。原因：{why[:300]}"})
        return {}, None, None


def big_flow(vault, is_demo, day):
    """策略八的大盤部分。抓不到就沿用上一份（網頁會標資料日期）。回傳資料日期。"""
    try:
        page = flow.demo(day) if is_demo else flow.run()
    except Exception as e:
        flow.note("error", f"大盤 {type(e).__name__} {e}")
        old = {} if is_demo else load_old(vault, "flow.json")
        page = old if old.get("rows") else {"fail": f"法人期貨與選擇權資料這次沒有抓到，請等下一次更新。原因：{type(e).__name__} {str(e)[:200]}"}
    vault.write(OUT / "flow.json", page)
    return page.get("date")


def chips(vault, is_demo, names, data, days):
    """策略八的個股歷史（借券、當沖、集保）。失敗時用已存的歷史。"""
    if is_demo:
        return chipsx.demo(names, data, days), []
    old = load_old(vault, "cxhist.json")
    vault.write(OUT / "cxhist.json", old)                 # 先原樣寫回，後面就算失敗也不會遺失
    try:
        hist, errs = chipsx.update(old, days)
    except Exception as e:
        hist, errs = {k: {m: (old.get(k) or {}).get(m) or {} for m in chipsx.MK} for k in ("sbl", "dt")} | {"td": old.get("td") or {}}, [f"{type(e).__name__} {e}"]
    vault.write(OUT / "cxhist.json", hist)
    return hist, errs


def chip_page(vault, hist, errs, stocks, days, flows, credit, wr):
    """策略八的個股頁。單一來源缺資料時那一格留空，不影響其他。回傳資料日期。"""
    try:
        page = chipsx.page(hist, stocks, days, flows, credit, wr)
        n = {k: min(len(hist[k][m]) for m in chipsx.MK) for k in ("sbl", "dt")}
        chipsx.note("warning" if errs else "notice", f"個股 {page['date']} 共 {len(page['code'])} 檔，借券 {n['sbl']} 天、當沖 {n['dt']} 天、集保 {len(hist['td'])} 週（最新 {max(hist['td'], default='無')}）" + (f"，沒抓到 {errs}" if errs else ""))
    except Exception as e:
        import traceback
        at = traceback.extract_tb(e.__traceback__)[-1]
        why = f"{type(e).__name__} {e}（{Path(at.filename).name} {at.lineno}）"
        chipsx.note("error", "個股 " + why)
        page = {"fail": f"個股籌碼這次沒有算成功，請等下一次更新。原因：{why[:300]}"}
    vault.write(OUT / "cx.json", page)
    return page.get("date")


def worlds(vault, is_demo, day):
    """策略七。個別市場抓不到時沿用上一份；全部失敗就保留上一份並標日期。回傳資料日期。"""
    old = {} if is_demo else load_old(vault, "world.json")
    try:
        if is_demo:
            res, bad = world.demo(day), {}
        else:
            res, bad = world.fetch(world.back(old))
        page = world.page(res, bad)
        late = {m["n"]: m["last"][5:] for m in page["m"] if (pd.Timestamp(page["date"]) - pd.Timestamp(m["last"])).days > 6}
        world.note("warning" if bad or late else "notice", f"{page['date']} 共 {len(page['m'])} 個市場、{len(page['days'])} 天" + (f"，沒抓到 {bad}" if bad else "") + (f"，較舊 {late}" if late else ""))
    except Exception as e:
        world.note("error", f"{type(e).__name__} {e}")
        page = old if old.get("m") else {"fail": f"全球股市資料這次沒有抓到，請等下一次更新。原因：{type(e).__name__} {str(e)[:200]}"}
    vault.write(OUT / "world.json", page)
    return page.get("date")


def bonds(vault, is_demo, names, data, day):
    """策略十。抓不到就沿用上一份並標資料日期。回傳資料日期。"""
    old = {} if is_demo else load_old(vault, "cb.json")
    try:
        if is_demo:
            page, bad = cb.demo(names, data, day), []
        else:
            cnt = Counter(i for x in data.values() for i in x.index[-cb.KEEP - 10:])
            days = [d.strftime("%Y-%m-%d") for d, n in sorted(cnt.items()) if d <= day and n > len(data) * .5]
            page, bad = cb.run(old, days)
        page = cb.stocks(page, names, data, day)
        page["study"] = cb.study()
        cb.note("warning" if bad else "notice", f"可轉債 {page['date']} 共 {len(page['list'])} 檔，歷史 {len(page['days'])} 天，對到股票 {len(page['stk'])} 檔" + (f"，沒抓到 {bad[:3]}" if bad else ""))
    except Exception as e:
        import traceback
        at = traceback.extract_tb(e.__traceback__)[-1]
        why = f"{type(e).__name__} {e}（{Path(at.filename).name} {at.lineno}）"
        cb.note("error", "可轉債 " + why[:300])
        page = old if old.get("list") else {"fail": f"可轉債資料這次沒有抓到，請等下一次更新。原因：{why[:200]}"}
    vault.write(OUT / "cb.json", page)
    return page.get("date"), page


def months(vault, is_demo, names, data, day, bond):
    """策略十一。算不出來就沿用上一份並標資料日期。回傳資料日期。"""
    try:
        page, bad = kd.page(names, data, day, bond)
        kd.note("warning" if bad else "notice", f"{page['date']} 共 {len(page['code'])} 檔，最新一週買點 {kd.count(page)} 檔，{'這週已結束' if page['wend'] else '這週還沒結束'}，下一個交易日 {page['next']}，可轉債標記 {len(page['cb'])} 檔" + (f"，算不出來 {bad} 檔" if bad else ""))
    except Exception as e:
        import traceback
        at = traceback.extract_tb(e.__traceback__)[-1]
        why = f"{type(e).__name__} {e}（{Path(at.filename).name} {at.lineno}）"
        kd.note("error", why[:300])
        old = {} if is_demo else load_old(vault, "kd.json")
        page = old if old.get("code") else {"fail": f"月周KD 這次沒有算出來，請等下一次更新。原因：{why[:200]}"}
    vault.write(OUT / "kd.json", page)
    return page.get("date")


def demo():
    """產生虛構股票，挑出近期黃金交叉者。"""
    rng = np.random.default_rng(60240)
    end = pd.Timestamp("2026-12-25")
    idx = pd.bdate_range(end=end, periods=1700)
    names, data = {}, {}
    for i in range(DEMO_N):
        n = len(idx)
        vol = rng.uniform(.012, .024)
        phase, per = rng.uniform(0, 6.28), rng.uniform(380, 800)
        drift = np.sin(np.arange(n) / per * 6.28 + phase) * .0016 + .0002
        c = rng.uniform(25, 160) * np.exp(np.cumsum(drift + rng.normal(0, vol, n).clip(-.09, .09)))
        o = np.r_[c[0], c[:-1]] * np.exp(rng.normal(0, vol / 4, n))
        h = np.maximum(o, c) * np.exp(np.abs(rng.normal(0, vol / 3, n)))
        l = np.minimum(o, c) * np.exp(-np.abs(rng.normal(0, vol / 3, n)))
        v = rng.lognormal(0, .45, n) * rng.uniform(4e5, 2e7) * (1 + 14 * np.abs(np.r_[0, np.diff(np.log(c))]))
        t = f"S{i}"
        data[t] = pd.DataFrame(dict(o=o, h=h, l=l, c=c, v=v, a=c), index=idx)
        names[t] = (f"D{i:03d}", f"模擬股 {i:03d}", "上市" if i % 2 else "上櫃")
    return names, data


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--demo", action="store_true")
    is_demo = a.parse_args().demo
    password = os.environ.get("SITE_PASSWORD", "")
    if not is_demo and len(password) < 12:
        sys.exit("請先設定 SITE_PASSWORD（至少 12 個字元），避免選股結果未加密就公開")
    vault = Vault(password)
    if is_demo:
        names, data = demo()
    else:
        names = stock_list()
        data = download(list(names))
        for m in ("上市", "上櫃"):
            want = [t for t in names if names[t][2] == m]
            ok = sum(t in data for t in want)
            if ok < len(want) * MIN_OK:
                sys.exit(f"{m}只抓到 {ok}/{len(want)} 檔，中止並保留舊資料")
    # 以多數股票的最後交易日為準；停牌或資料落後的個股不列入
    day = Counter(x.index[-1] for x in data.values()).most_common(1)[0][0]
    shutil.rmtree(OUT / "stocks", ignore_errors=True)
    (OUT / "stocks").mkdir(parents=True)
    days = [d.strftime("%Y-%m-%d") for d, n in sorted(Counter(i for x in data.values() for i in x.index[-90:]).items())
            if d <= day and n > len(data) * .5]
    if is_demo:
        flows = demo_inst(names, days)
    else:
        try:
            flows = inst.update(load_old(vault, "inst.json"), days)
        except Exception as e:
            print("法人資料更新失敗，其他功能照常:", e)
            flows = {"上市": {}, "上櫃": {}}
    if not is_demo:
        vault.write(OUT / "inst.json", flows)
    opt_date = options(vault, is_demo)
    if is_demo:
        credit = margin.demo(names, days)
    else:
        old = load_old(vault, "mgn.json")
        try:
            credit = margin.update(old, days)
        except Exception as e:
            print("融資融券更新失敗，沿用上一份:", e)
            credit = {m: old.get(m) or {} for m in ("上市", "上櫃")}
        vault.write(OUT / "mgn.json", credit)
    seen = set().union(*flows.values())      # 有法人資料的日子＝真的有開盤；價格來源偶爾多出沒有開盤的日子
    open_days = [d for d in days if d in seen or d < min(seen) or d == days[-1]] if seen else days
    extra, errs = chips(vault, is_demo, names, data, open_days)
    study = margin.Study()
    picks = []
    rows, everything, scanned, sig, vps = [], [], 0, {}, {}
    for t, df in data.items():
        df = df[df.index <= day]
        if df.empty or df.index[-1] != day:
            continue
        scanned += 1
        hit = analyse(df)
        if not hit:
            continue
        code, name, market = names[t]
        sig[t], vps[code] = hit[1].pop("sig"), hit[1]["vp"]
        summary, detail = inst.for_stock(flows[market], days, code)
        hit[1]["inst"] = detail
        mg, hit[1]["mg"] = margin.for_stock(credit[market], days, code)
        study.add(df, hit[1]["mg"])
        hit[1]["cx"] = chipsx.detail(extra, market, code)
        picks.append((code, market, hit[0]["lots"], df))
        row = {"code": code, "name": name, "market": market, "file": vault.name(code), **hit[0]}
        everything.append({k: row[k] for k in ("code", "name", "market", "file", "close", "chg", "ab", "ago", "cross", "lots", "vp", "sa", "sb", "sd", "sf", "bits", "cnt", "wr", "adx")} | {"ins": summary, "mg": mg})
        if hit[0]["ago"] is not None:
            rows.append(row)
        vault.write(OUT / "stocks" / f"{vault.name(code)}.json", hit[1])
    rows.sort(key=lambda x: (x["ago"], -x["lots"]))
    everything.sort(key=lambda x: x["code"])
    each, chip_date = strong(vault, is_demo, names, data, flows, day, sig, vps)
    wr, wr_date, wr_page = warrants(vault, is_demo, names, data, day, sig)
    for x in everything:
        x["cs"], x["wa"] = each.get(x["code"]), wr.get(x["code"])
    vault.write(OUT / "all.json", everything)
    chip_page(vault, extra, errs, sorted(picks, key=lambda x: x[0]), days, flows, credit, wr_page)
    world_date = worlds(vault, is_demo, day)
    flow_date = big_flow(vault, is_demo, day)
    bond_date, bond_page = bonds(vault, is_demo, names, data, day)
    kd_date = months(vault, is_demo, names, data, day, bond_page)
    meta = {"date": day.strftime("%Y-%m-%d"), "updated": datetime.now(TPE).strftime("%Y-%m-%d %H:%M:%S"),
            "demo": is_demo, "adjusted": ADJUST, "scanned": scanned, "stocks": rows, "study": study.result(),
            "dates": {"股價": day.strftime("%Y-%m-%d"), "法人": max((d for v in flows.values() for d in v), default=None),
                      "上市券資比": max(credit["上市"], default=None), "上櫃券資比": max(credit["上櫃"], default=None), "選擇權": opt_date, "強勢族群": chip_date, "權證": wr_date, "全球股市": world_date, "法人動向": flow_date, "可轉債": bond_date, "月周KD": kd_date}}
    vault.write(OUT / "latest.json", meta)
    print(f"{meta['date']} 掃描 {scanned} 檔，近 20 日黃金交叉 {len(rows)} 檔")


if __name__ == "__main__":
    main()
