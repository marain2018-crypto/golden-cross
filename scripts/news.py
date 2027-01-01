"""策略九：經濟行事曆、國內外重大消息、利多利空。每 10 分鐘由 .github/workflows/news.yml 執行一次，
結果加密後放在 live 分支（只有一個檔案、每次覆蓋），不會動到網站其他資料。
新聞只放標題和原文連結；利多利空用下面的關鍵字規則判斷，規則看不出來就標中性。

用法：python scripts/news.py <上一份檔案或不存在的路徑> <輸出檔> [Claude 每日分析檔]"""
import html, json, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

import calendar9 as cal

UA = {"User-Agent": "Mozilla/5.0 (compatible; personal-dashboard)"}
TP = timezone(timedelta(hours=8))
CN, UD = "https://feeds.feedburner.com/rsscna/", "https://money.udn.com/rssfeed/news/1001/"
FEEDS = [   # 名稱, 預設類別, 網址, 可信順序（同一件事多家報導時，留數字小的）
    ("中央社", "國內", CN + "finance", 1), ("中央社", "國際", CN + "intworld", 1), ("中央社", "國際", CN + "mainland", 1), ("中央社", "國內", CN + "technology", 1),
    ("經濟日報", "國際", UD + "5588?ch=money", 2), ("經濟日報", "國內", UD + "5590?ch=money", 2), ("經濟日報", "國內", UD + "5591?ch=money", 2), ("經濟日報", "國際", UD + "5589?ch=money", 2), ("經濟日報", "國內", UD + "10846?ch=money", 2),
    ("自由財經", "國內", "https://news.ltn.com.tw/rss/business.xml", 3), ("ETtoday", "國內", "https://feeds.feedburner.com/ettoday/finance", 4),
    ("Yahoo 股市", "國內", "https://tw.stock.yahoo.com/rss?category=tw-market", 5), ("Yahoo 股市", "國際", "https://tw.stock.yahoo.com/rss?category=intl-markets", 5),
]
MOPS = "https://mopsov.twse.com.tw/mops/web/t05sr01_1"
KEEP_H, MAX_FEED = 72, 420


def note(kind, text):
    print(f"::{kind} title=策略九::" + re.sub(r"\s+", " ", str(text))[:400])


# ---------- 判斷規則 ----------
# 和股市有關才收；先看「不要」再看「要」
DROP = re.compile(r"樂透|威力彩|發票(對獎|中獎|開獎)|煙火|跨年|演唱會|星座|食譜|颱風假|命案|車禍|性侵|偷拍|毒品|詐騙|離婚|婚外|球員|金曲|電影|影集|韓星|女星|男星|尾牙|健身|減肥|寵物|貓|天氣|地震(?!.*(台積電|廠))|選舉|立委|議員|黨主席|罷免|總統府|升旗|祈福|廟|大胃王|網紅|開箱|抽獎|滿額|折扣|優惠|特賣|刮刮卡|廚餘|鳥叫|幸福感|屋主|房客|兇宅|退休族|存股族|小資|他見|網友|網嗨|曝光.?「|達人|老師|算命|風水|運勢|計程車|特報》|[一二三四五六七八九十百\d]+檔.{0,4}(受矚|基金|台股|$)|這.{0,3}檔|點名.{0,10}檔|卜卦|朝聖|芭樂|神卡|套牢|體感|白忙|超萌|大神|苦笑|搞懂|眉角|夯|快上車|股民|自嘲|輸家|誰的錢包|別再買|宅配|貨運基本|注意股名單|悟出|萌|羊咩|網看|造謠|謠言")
NEED = re.compile(r"股|指數|聯準會|Fed\b|央行|利率|升息|降息|通膨|物價|CPI|PPI|PCE|非農|就業|失業|GDP|景氣|經濟成長|關稅|貿易|出口|進口|制裁|管制|晶片|半導體|晶圓|台積電|聯發科|鴻海|輝達|NVIDIA|超微|AMD|英特爾|蘋果|微軟|Google|Meta|亞馬遜|特斯拉|OpenAI|SpaceX|AI|伺服器|記憶體|DRAM|HBM|載板|PCB|面板|電動車|機器人|低軌|衛星|油價|原油|黃金|銅價|美元|日圓|台幣|匯率|美債|殖利率|公債|外資|投信|法人|營收|獲利|財報|EPS|法說|展望|訂單|擴產|漲價|調漲|併購|收購|合併|入股|IPO|上市|掛牌|ETF|配息|股利|庫藏股|減資|增資|違約|破產|裁員|罷工|停工|停電|火災|伊朗|以色列|烏克蘭|俄羅斯|中東|台海|軍演|停火|戰爭|空襲|飛彈|川普|白宮|財政部|金管會|房市|房價|運價|航運|貨櫃|生技|新藥|FDA|資安|核電|電價|碳|光罩|主權基金|經濟架構|自由貿易|CPTPP|協定", re.I)
# (規則, 方向, 力道)：由上往下，第一個符合的就採用
TODAY = [(re.compile(a), d, 2) for a, d in [(r"(美股|費半|道瓊|四大指數|台股|大盤).{0,10}(收黑|收跌|收低|連 ?\d?黑|連.黑)", -1), (r"(美股|費半|道瓊|四大指數|台股|大盤).{0,10}(收紅|收高|收漲|連.紅)(?!元)", 1)]]
RULE = [(re.compile(a, re.I), d, p) for a, d, p in [
    (r"(最差|最慘|蒸發|重挫).{0,24}(看好|翻身|反彈|喊)", 0, 2),
    (r"(違反|破壞|拒絕|中止|破局).{0,4}(停火|和談|協議)|(停火|和談|談判).{0,6}(破局|破裂|失敗|觸礁|中止)", -1, 1),
    (r"停火|和談.{0,4}(進展|登場)|(達成|簽署).{0,8}(協議|協定|共識)|解除.{0,4}(制裁|禁令|管制)|關稅.{0,10}(豁免|調降|下調|取消|降至|暫緩|延後)|(豁免|調降|取消|暫緩).{0,8}關稅", 1, 2),
    (r"關稅.{0,14}(提高|加徵|上調|課徵|調升|升至|開徵|暴增|翻倍)|(提高|加徵|上調|課徵|調升|祭出|開徵|升高|拉高).{0,10}關稅|貿易戰.{0,6}(升溫|開打|擴大|再起)|(擴大|加強|新增|祭出).{0,8}(出口)?(管制|制裁|禁令)|列入.{0,4}(黑名單|實體清單)", -1, 2),
    (r"(空襲|開戰|宣戰|軍演|封鎖|飛彈|轟炸|打擊).{0,14}(伊朗|台海|台灣|中東|荷莫茲|沙烏地)|(伊朗|中東|台海|荷莫茲).{0,14}(空襲|開戰|封鎖|飛彈|轟炸|升溫|緊張|衝突|攻擊)", -1, 2),
    (r"(空襲|開戰|攻擊|飛彈|轟炸).{0,14}(以色列|加薩|烏克蘭|俄|古巴)|(以色列|烏克蘭|俄羅斯|俄軍).{0,14}(空襲|攻擊|飛彈|轟炸)", -1, 1),
    (r"升息.{0,8}(降溫|落空|機率(下降|降|減)|暫緩|暫停|結束|告終)|(暫停|不再|停止|無須).{0,3}升息|(降息|寬鬆).{0,8}(在即|預期升|機率升|啟動|重啟|宣布)|宣布降息|通膨.{0,6}(降溫|放緩|回落|低於)", 1, 3),
    (r"(再|恐|可能|應|需|將|宣布|支持|主張|續|繼續|進一步|意外).{0,4}升息|升息 ?\d ?次|押注.{0,16}升息|升息.{0,10}(壓力|升高|升溫|機率|預期|疑慮|恐懼|在即|一碼|1碼|2碼)|鷹派|通膨.{0,8}(升溫|高於|頑固|黏|停滯|惡化|加速|壓力)|降息.{0,8}(落空|降溫|無望|延後)", -1, 3),
    (r"(美股|道瓊|標普|那斯達克|那指|費半|四大指數|華爾街).{0,16}(重挫|大跌|暴跌|崩)|(費半|美股|那指).{0,6}跌.{0,3}[3-9]\.?\d*%", -1, 3),
    (r"(美股|道瓊|標普|那斯達克|那指|費半|四大指數|華爾街).{0,16}(收黑|收低|收跌|下跌|走低|下挫|翻黑|連.黑|跌)", -1, 2),
    (r"(美股|道瓊|標普|那斯達克|那指|費半|四大指數|華爾街).{0,16}(大漲|飆|狂漲)", 1, 3),
    (r"(美股|道瓊|標普|那斯達克|那指|費半|四大指數|華爾街).{0,16}(收紅|收高|上漲|走高|反彈|翻紅|連.紅|創.{0,3}高)", 1, 2),
    (r"(台指期|夜盤).{0,14}(跌|挫|崩|殺|摔)", -1, 2), (r"(台指期|夜盤).{0,14}(漲|彈|飆|紅)", 1, 2),
    (r"(台股|加權|大盤).{0,14}(重挫|大跌|暴跌|崩|跌破|失守|殺低|閃崩)", -1, 2), (r"(台股|加權|大盤).{0,14}(大漲|飆|創.{0,3}高|站上|收復|反彈)", 1, 2),
    (r"外資.{0,12}(賣超|大賣|狂賣|提款|撤|調節|倒貨|減碼)", -1, 2), (r"外資.{0,12}(買超|大買|回補|回流|加碼|敲進)", 1, 2),
    (r"(台積電|輝達|NVIDIA|超微|博通|美光|聯發科|鴻海).{0,16}(上修|優於|創.{0,3}高|大漲|漲價|調漲|擴產|大單|追單|加碼|超預期|報喜)", 1, 2),
    (r"(台積電|輝達|NVIDIA|超微|博通|美光|聯發科|鴻海).{0,16}(下修|低於|重挫|大跌|砍單|延後|受阻|禁|調查|遭|殺低|利空)", -1, 2),
    (r"(油價|原油|天然氣).{0,10}(漲|升|飆|走高|噴)", -1, 1), (r"(油價|原油|天然氣).{0,10}(跌|降|回落|走低|崩)", 1, 1),
    (r"(美債|公債|殖利率).{0,10}(升|飆|衝|破|創.{0,3}高|警訊)", -1, 2), (r"殖利率.{0,10}(降|回落|走低|下滑)", 1, 2),
    (r"(出口|外銷訂單|工業生產|製造業|PMI|景氣|GDP|經濟成長).{0,12}(創.{0,3}高|優於|上修|成長|年增|擴張|強勁|連.紅)", 1, 2),
    (r"(出口|外銷訂單|工業生產|製造業|PMI|景氣|GDP|經濟成長).{0,12}(衰退|低於|下修|萎縮|負成長|年減|疲|放緩|降溫)", -1, 2),
    (r"裁員|倒閉|破產|違約|停工|停產|火災|爆炸|遭罰|重罰|起訴|搜索|掏空|(財報|帳目|數據|檢測)造假|召回|駭|勒索|下市|虧損|由盈轉虧|砍單|庫存過高|跌停", -1, 1),
    (r"下修|低於預期|不如預期|看淡|衰退|年減|月減|下滑|疲弱|跌價|降價|重挫|大跌|警告|示警|隱憂|疑慮|泡沫|賣壓", -1, 1),
    (r"上修|優於預期|超預期|創.{0,3}高|年增|月增|成長|大單|追單|訂單(滿|湧|旺|增)|訂單.{0,4}(滿載|看到)|供不應求|缺貨|漲價|調漲|擴產|擴廠|建廠|受惠|看好|看旺|報喜|翻倍|倍增|漲停|庫藏股|核准|通過.{0,4}(認證|審查)|取得.{0,6}(訂單|認證|許可)|轉盈|獲利.{0,4}(增|升|佳)|回溫|復甦|反彈|利多", 1, 1),
]]
PAST = re.compile(r"全年|去年|20\d\d年?(大漲|大跌|飆|狂|台股大|漲幅|績效|回顧|成績)|回顧|盤點|一次看|懶人包|搶先看|總整理|教訓|必做|排行|富豪|身家|怎麼(選|買|存)|該(買|賣)|能買|還能追|可以買|目標價|喊.{0,4}(萬點|元)|名嘴|葉育碩|吳嘉隆|郭哲榮|朱成志|阮慕驊|杜金龍|近 ?\d+ ?年|\d+年(來)?(飆|漲|成長)|封關.{0,4}大|大紀錄|紀錄 量價|20\d\d.{0,3}慘")
MACRO = re.compile(r"聯準會|Fed\b|FOMC|央行|升息|降息|非農|CPI|PCE|關稅|台積電法說|開戰|台海", re.I)
SECTOR = [(re.compile(a, re.I), s) for s, a in [
    ("半導體", r"台積電|晶圓|先進製程|半導體|費半|晶片|聯電|力積電|探針卡|矽光子|封裝|日月光|CoWoS"), ("AI 伺服器", r"伺服器|輝達|NVIDIA|鴻海|廣達|緯創|緯穎|\bAI\b|資料中心|GPU"), ("PCB 載板", r"PCB|載板|ABF|欣興|南電|景碩|銅箔|玻纖"),
    ("記憶體", r"記憶體|DRAM|NAND|HBM|美光|南亞科|華邦電|旺宏|群聯"), ("IC 設計", r"聯發科|IC 設計|IC設計|手機晶片|瑞昱|聯詠|創意|世芯"), ("航運", r"貨櫃|海運|航運|長榮海|陽明海|萬海|散裝|塞港|紅海|SCFI"), ("航空觀光", r"航空|機票|華航|長榮航|觀光|旅遊|飯店"),
    ("金融", r"金控|銀行|壽險|保險|金融股|券商"), ("塑化", r"台塑|塑化|乙烯|塑膠|南亞(?!科)"), ("汽車", r"汽車|車用|電動車|特斯拉|關鍵零組件|車廠"), ("生技", r"生技|新藥|FDA|臨床|藥證|醫材|減重藥"), ("營建", r"房市|房價|營建|建商|打房|房貸"),
    ("綠能電力", r"風電|太陽能|儲能|綠電|核電|重電|電網|電價"), ("網通衛星", r"衛星|低軌|SpaceX|網通|Starlink|5G"), ("機器人", r"機器人|Optimus|人形"), ("資安", r"資安|駭客"), ("鋼鐵原物料", r"鋼|銅價|鋁|稀土|水泥"), ("軍工", r"軍工|無人機|國防|軍售"),
]]
# 重大訊息：(規則, 短標籤, 方向, 力道)
CORP = [(re.compile(a), t, d, p) for a, t, d, p in [
    (r"澄清|媒體報導", "澄清報導", 0, 2), (r"訴訟|仲裁|裁罰|罰鍰|判決|法院", "訴訟或罰款", -1, 2), (r"火災|爆炸|停工|停產|災害|地震|駭|資安事件|網路攻擊", "意外事件", -1, 3), (r"重整|破產|退票|違約|掏空|搜索|起訴|重大虧損|停止買賣|終止上市|終止上櫃|變更交易", "重大風險", -1, 3),
    (r"減資", "減資", 0, 2), (r"庫藏股|買回(本公司)?股份", "買回庫藏股", 1, 2), (r"合併(?!.{0,4}(營收|營業|財務|報表|財報))|收購|併購|股份轉換|公開收購|合資|策略(夥伴|聯盟|合作)", "併購或合作", 1, 2), (r"股利|配息|配股|盈餘分配", "股利", 0, 2),
    (r"自結|自行結算|營收", "營收或自結", 0, 2), (r"財務報(告|表)|財報|每股盈餘", "財報", 0, 2), (r"FDA|臨床|藥證|新藥|TFDA|NMPA|孤兒藥|查驗登記", "新藥進度", 0, 2), (r"訂單|合約|得標|承攬|簽約|授權", "合約或訂單", 1, 2),
    (r"現金增資|私募|公司債|可轉換|GDR|海外存託", "籌資", 0, 2), (r"董事長|總經理|執行長", "高層異動", 0, 2), (r"處分.{0,12}(不動產|土地|廠房|股票|股權)|取得.{0,12}(不動產|土地|廠房|設備|使用權)", "買賣資產", 0, 1),
    (r"法人說明會|法說", "法說會", 0, 2), (r"注意交易|公布注意|財務業務資訊", "注意交易說明", 0, 2),
]]


ABR = re.compile(r"美股|加國|貿易戰|豐田|本田|川普|聯準會|白宮|華爾街|伊朗|以色列|烏克蘭|俄羅斯|歐盟|歐股|日股|日本|韓國|南韓|中國|大陸|美中|美國|加拿大|印度|越南|泰國|輝達|特斯拉|OpenAI|馬斯克|SpaceX|微軟|蘋果|Google|油價|金價|銅價|美債")
HOME = re.compile(r"台股|台灣|台積電|台日|台美|台廠|台商|賴清德|總統府?|央行總裁|楊金龍|金管會|經濟部|財政部|投信|外資|法人|上市櫃|國發會|主計|中油|台電|鴻海|聯發科|廣達|ADR")


def judge(t):
    """標題 → (方向 1 利多／-1 利空／0 看不出來, 重要 1~3)。回顧、名嘴、選股文一律中性。"""
    return judge3(t)[:2]


def judge3(t):
    for a, d, p in TODAY:
        if a.search(t):
            return d, p, "大盤"
    if PAST.search(t):
        return 0, 1, ""
    for i, (a, d, p) in enumerate(RULE):
        if a.search(t):
            return d, p, "大盤" if 6 <= i <= 12 else f"{i}"
    return 0, 2 if MACRO.search(t) or re.search(r"台積電|輝達|台股|美股|外資|川普|伊朗|中東", t) else 1, ""


def sectors(t):
    out = [s for a, s in SECTOR if a.search(t)]
    if "半導體" in out and not re.search(r"晶圓|製程|半導體|晶片|費半|封裝", t) and re.search(r"台積電.{0,3}(ADR|期貨)", t):
        out.remove("半導體")                              # 只是順帶提到台積電股價
    return [s for s in out if not (s == "IC 設計" and re.search(r"手機晶片.{0,8}(壓力|衝擊|成本)", t))][:3]


# ---------- 抓取 ----------
def rss(src):
    name, kind, url, rank = src
    q = requests.get(url, headers=UA, timeout=25)
    q.raise_for_status()
    x, out = q.content.decode("utf-8", "replace"), []
    g = lambda e, k: html.unescape(re.sub(r"<!\[CDATA\[|\]\]>|<[^>]+>", "", (re.findall(f"<{k}[^>]*>(.*?)</{k}>", e, re.S) or [""])[0])).strip()
    for e in re.findall(r"<item.*?</item>", x, re.S):
        t, u = re.sub(r"\s+", " ", g(e, "title")), g(e, "link")
        try:
            ts = int(parsedate_to_datetime(g(e, "pubDate")).timestamp())
        except Exception:
            continue
        if t and re.match(r"https?://", u):
            out.append({"t": ts, "k": kind, "h": t[:90], "s": name, "u": u[:400], "r": rank})
    if not out:
        raise ValueError("沒有內容")
    return out


def mops(text=None):
    """公開資訊觀測站「即時重大訊息」。只取代號、名稱、時間、主旨。"""
    if text is None:
        q = requests.get(MOPS, headers=UA, timeout=25)
        q.raise_for_status()
        text = q.content.decode("utf-8", "replace")
    if "發言日期" not in text:
        if "查無需求資料" in text:              # 半夜過後或假日，當天還沒有任何公告
            return []
        raise ValueError("格式改變")
    out, tag = [], lambda s: html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s))).strip()
    for r in re.findall(r"<tr class='(?:even|odd)'>(.*?)</tr>", text, re.S):
        c = [tag(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
        if len(c) < 5 or not re.fullmatch(r"[1-9]\d{3}", c[0]):
            continue
        y, m, d = map(int, c[2].split("/"))
        ts = int(datetime(y + 1911, m, d, *map(int, c[3].split(":")), tzinfo=TP).timestamp())
        hit = next(((t, a, p) for q, t, a, p in CORP if q.search(c[4])), ("其他公告", 0, 0))
        out.append({"t": ts, "k": "公司", "h": f"{c[1]}：{re.sub(r'^(公告)?(本公司|代子公司|子公司)?(公告)?', '', c[4])[:70]}", "s": "公開資訊觀測站", "u": MOPS, "r": 0, "c": c[0], "g": hit[0], "d": hit[1], "p": hit[2]})
    return out


def grams(t):
    t = re.sub(r"[^\w]|_", "", t.lower())
    return {t[i:i + 2] for i in range(len(t) - 1)}


def merge(old, new, now):
    """去掉無關的、合併同一件事的不同報導（算有幾家在報），保留 72 小時。"""
    keep, seen = [], {}
    for x in sorted(new, key=lambda x: (x["t"])) + old:
        if not now - KEEP_H * 3600 < x["t"] <= now + 600 or x["u"] + x["h"] in seen:
            continue
        if x["k"] not in ("公司", "數據"):
            if DROP.search(x["h"]) or not NEED.search(x["h"]):
                continue
            x["d"], x["p"], x["i"] = judge3(x["h"])
            x["w"] = [] if re.search(r"外資|投信|三大法人|自營商", x["h"]) else sectors(x["h"])      # 法人買賣的標題常同時提到買和賣的族群，不算族群
            if ABR.search(x["h"]) and not HOME.search(x["h"]):
                x["k"] = "國際"
            elif HOME.search(x["h"]) and x["k"] == "國際" and re.search(r"台股|台積電|外資", x["h"]):
                x["k"] = "國內"
        seen[x["u"] + x["h"]] = 1
        keep.append(x)
    keep.sort(key=lambda x: (x["r"], x["t"]))
    out, G = [], []
    for x in keep:
        g = grams(x["h"])
        same = None if x["k"] in ("公司", "數據") else next((o for o, q in zip(out, G) if o["k"] not in ("公司", "數據") and abs(o["t"] - x["t"]) < 20 * 3600 and len(g & q) / max(1, min(len(g), len(q))) >= .5), None)
        if same:
            if x["s"] != same["s"] and x["s"] not in same.setdefault("m", []):
                same["m"] = (same["m"] + [x["s"]])[:5]
            continue
        x.pop("m", None) if x["k"] in ("公司", "數據") else None
        out.append(x)
        G.append(g)
    for x in out:
        if len(x.get("m") or []) >= 2 and x["p"] < 3:          # 三家以上都在報，重要程度加一級
            x["q"] = min(3, x["p"] + 1)
    return sorted(out, key=lambda x: -x["t"])[:MAX_FEED]


# ---------- 經濟數據 ----------
FF = {"Non-Farm Employment Change": "nfp", "Unemployment Rate": "ue", "CPI y/y": "cpi", "PPI m/m": "ppi", "Retail Sales m/m": "ret", "ISM Manufacturing PMI": "ism", "ISM Services PMI": "iss", "Advance GDP q/q": "gdp", "Prelim GDP q/q": "gdp", "Final GDP q/q": "gdp", "PCE Price Index y/y": "pce", "Federal Funds Rate": "fed"}
MORE = {   # 不在固定行事曆、但這週會公布的：標題 → (名稱, 重要, 高於, 低於, 說明)
    "ADP Non-Farm Employment Change": ("ADP 民間就業", 2, "利空", "利多", "非農的前哨站，方向不一定和非農一樣。"), "JOLTS Job Openings": ("職缺數 JOLTS", 2, "利空", "利多", "公司還缺多少人。缺越多，薪水和物價越難降。"),
    "Unemployment Claims": ("每週初領失業金", 1, "利多", "利空", "每週四公布，單週影響通常不大。"), "FOMC Meeting Minutes": ("聯準會會議紀要", 3, "", "", "看官員對升息或降息的真正想法。"), "Core PCE Price Index m/m": ("核心 PCE（月增）", 3, "利空", "利多", "聯準會最看重的物價數字。"),
    "Core CPI m/m": ("核心 CPI（月增）", 2, "利空", "利多", "扣掉食物和能源的物價，更能看出趨勢。"), "Core PPI m/m": ("核心 PPI（月增）", 1, "利空", "利多", "扣掉食物和能源的工廠端物價。"), "Average Hourly Earnings m/m": ("平均時薪（月增）", 2, "利空", "利多", "薪水漲太快，物價就難降。"),
    "Prelim UoM Consumer Sentiment": ("密大消費者信心", 2, "利多", "利空", "美國人對經濟和物價的感受。"), "CB Consumer Confidence": ("消費者信心指數", 2, "利多", "利空", "美國人願不願意花錢。"), "Crude Oil Inventories": ("原油庫存", 1, "利多", "利空", "庫存越多，油價越不容易漲。"),
    "Flash Manufacturing PMI": ("製造業 PMI 初值", 1, "利空", "利多", "50 以上是擴張。"), "Flash Services PMI": ("服務業 PMI 初值", 1, "利空", "利多", "50 以上是擴張。"), "Trade Balance": ("貿易收支", 1, "", "", "影響通常不大。"), "Existing Home Sales": ("成屋銷售", 1, "", "", "看利率對房市的影響。"),
    "Durable Goods Orders m/m": ("耐久財訂單（月增）", 1, "", "", "企業願不願意投資設備。"), "Empire State Manufacturing Index": ("紐約製造業指數", 1, "", "", "影響通常不大。"), "Philly Fed Manufacturing Index": ("費城製造業指數", 1, "", "", "影響通常不大。"),
    "Fed Chair": ("聯準會主席談話", 3, "", "", "談到利率時，市場反應會很快。"), "Federal Funds Rate": ("聯準會利率決議", 3, "利空", "利多", ""), "FOMC Press Conference": ("聯準會主席記者會", 3, "", "", "常比利率結果更影響股市。"), "President Trump Speaks": ("川普談話", 2, "", "", "可能談到關稅或戰事。"),
}
ABROAD = {("JPY", "BOJ Policy Rate"): ("日", "日本央行利率決議", 2), ("CNY", "Manufacturing PMI"): ("中", "中國製造業 PMI", 2), ("CNY", "CPI y/y"): ("中", "中國消費者物價（年增）", 1), ("CNY", "GDP q/y"): ("中", "中國經濟成長率", 2), ("EUR", "Main Refinancing Rate"): ("歐", "歐洲央行利率決議", 1), ("CNY", "Trade Balance"): ("中", "中國貿易收支", 1)}


def value(s, k=None):
    """把外國網站的縮寫換成中文單位：188K → 18.8 萬；7.05M → 705 萬；-145.7B → −1,457 億美元。"""
    s = str(s or "").strip()
    m = re.fullmatch(r"([-+]?)([\d.,]+)([KMBT%]?)", s)
    if not m:
        return s[:14]
    sign, v, u = m[1], float(m[2].replace(",", "")), m[3]
    neg = "−" if sign == "-" else "+" if k == "nfp" else ""
    f = lambda x: f"{x:,.1f}".rstrip("0").rstrip(".") if x < 1000 else f"{x:,.0f}"
    return neg + {"K": lambda: f(v / 10) + " 萬", "M": lambda: f(v * 100) + " 萬", "B": lambda: f(v * 10) + " 億美元", "T": lambda: f(v) + " 兆美元", "%": lambda: m[2] + "%"}.get(u, lambda: m[2])()


def number(s):
    """「+6.7 萬」「4.00～4.25%」「−0.2%」→ 可以比大小的數字。"""
    m = re.findall(r"[-−]?\d[\d,]*\.?\d*", str(s or ""))
    return float(m[-1].replace("−", "-").replace(",", "")) if m else None


def forexfactory():
    q = requests.get("https://nfs.faireconomy.media/ff_calendar_thisweek.json", headers=UA, timeout=25)
    q.raise_for_status()
    return [{"c": e["country"], "n": e["title"], "ts": int(datetime.fromisoformat(e["date"]).timestamp()), "f": e.get("forecast") or "", "p": e.get("previous") or ""} for e in q.json() if e["country"] in ("USD", "JPY", "CNY", "EUR")]


def schedule(ff, extra, acts, prev=None, now=None):
    """固定行事曆＋這週的預估值＋每天早上補的項目。"""
    ev = [dict(e) for e in cal.events()]
    for e in ev:
        n, area, p, _, hi, lo, why, url = cal.TYPE[e["k"]]
        e.update(a=area, p=p, n=n, hi=hi, lo=lo, w=why, u=url, pv="", fc="", ac="")
    at = {(e["k"], e["d"]): e for e in ev}
    for x in ff:
        if x["n"].startswith("Fed Chair"):
            x = {**x, "n": "Fed Chair"}
        t = datetime.fromtimestamp(x["ts"], TP)
        k, d, clock = FF.get(x["n"]) if x["c"] == "USD" else None, t.strftime("%Y-%m-%d"), t.strftime("%H:%M")
        if k and (k, d) in at:
            at[k, d].update(pv=value(x["p"], k), fc=value(x["f"], k), t=clock, ts=x["ts"])
        elif x["c"] == "USD" and x["n"] in MORE:
            n, p, hi, lo, why = MORE[x["n"]]
            ev.append({"k": "ff:" + x["n"], "d": d, "t": clock, "ts": x["ts"], "a": "美", "p": p, "n": n, "hi": hi, "lo": lo, "w": why, "u": "", "pv": value(x["p"]), "fc": value(x["f"]), "ac": ""})
        elif (x["c"], x["n"]) in ABROAD:
            a, n, p = ABROAD[x["c"], x["n"]]
            if not any(e["a"] == a and e["d"] == d and e["k"] in ("boj", "ecb") for e in ev):
                ev.append({"k": "ff:" + x["n"], "d": d, "t": clock, "ts": x["ts"], "a": a, "p": p, "n": n, "hi": "", "lo": "", "w": "", "u": "", "pv": value(x["p"]), "fc": value(x["f"]), "ac": ""})
    for x in extra:                       # 每天早上的整理：補新項目、預估值或公布值
        o = next((e for e in ev if e["d"] == x["d"] and (e["k"] == x.get("k") or e["n"] == x["n"])), None)
        if o is None and x.get("t"):
            o = {"k": x.get("k") or "add:" + x["n"], "d": x["d"], "t": x["t"], "a": "台", "p": 2, "hi": "", "lo": "", "w": "", "u": "", "pv": "", "fc": "", "ac": ""}
            if x.get("k") in cal.TYPE:                       # 每月固定的項目：說明沿用既有的
                _, o["a"], o["p"], _, o["hi"], o["lo"], o["w"], o["u"] = cal.TYPE[x["k"]]
            o["ts"] = int(datetime.fromisoformat(f"{x['d']}T{x['t'] if ':' in x['t'] else '00:00'}:00+08:00").timestamp())
            ev.append(o)
        if o:
            o.update({a: b for a, b in x.items() if a in ("n", "a", "p", "hi", "lo", "w", "u", "pv", "fc", "ac") and b not in ("", None)})
    prev, seen = dict(prev or cal.PREV), set()
    for e in sorted(ev, key=lambda e: e["ts"]):
        key = f"{e['k']}|{e['d']}"
        e["ac"] = acts.get(key) or e["ac"]
        e["pv"], e["fc"] = acts.get("pv:" + key) or e["pv"], acts.get("fc:" + key) or e["fc"] or cal.GUESS.get(key, "")
        if not e["pv"] and e["k"] in prev and e["k"] not in seen:      # 只有最近的一次知道「上次」是多少
            e["pv"] = prev[e["k"]]
        if e["ac"]:
            prev[e["k"]] = e["ac"]
        elif now is None or e["ts"] > now - 3600:
            seen.add(e["k"])
        e["r"] = verdict(e)
    return sorted(ev, key=lambda e: (e["ts"], -e["p"]))


def verdict(e):
    """公布值和預估比（沒有預估就和上次比）：1 利多、-1 利空、0 看不出來。"""
    a, b = number(e["ac"]), number(e["fc"] or e["pv"])
    if a is None or b is None or not e["hi"]:
        return 0
    if "～" in e["fc"] and e["k"] != "fed":                 # 官方給的是區間：落在裡面就算符合預期
        lo = number(e["fc"].split("～")[0])
        if lo is not None and lo <= a <= b:
            return 0
        b = lo if lo is not None and a < lo else b
    if e["k"] == "nfp" and a < 0:
        return -1
    if abs(a - b) < 1e-9:
        return 0
    return {"利多": 1, "利空": -1}.get(e["hi"] if a > b else e["lo"], 0)


def bls(series):
    q = requests.get("https://api.bls.gov/publicAPI/v1/timeseries/data/" + series, headers=UA, timeout=25)
    q.raise_for_status()
    j = q.json()
    if j.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(str(j.get("message"))[:60])
    return {f"{x['year']}-{x['period'][1:]}": float(x["value"]) for x in j["Results"]["series"][0]["data"] if x["period"][1:].isdigit() and int(x["period"][1:]) < 13 and re.fullmatch(r"[\d.]+", x["value"])}


def month(d, back):
    y, m = int(d[:4]), int(d[5:7]) - back
    return f"{y + (m - 1) // 12}-{(m - 1) % 12 + 1:02d}"


def released(e, get=bls):
    """官方公布值；資料還是上個月的就回傳 None，下次再試。"""
    d, k = month(e["d"], 1), e["k"]
    if k == "nfp":
        s = get("CES0000000001")
        return value(f"{s[d] - s[month(d, 1)]:+.0f}K", "nfp") if d in s and month(d, 1) in s else None
    if k == "ue":
        s = get("LNS14000000")
        return f"{s[d]:.1f}%" if d in s else None
    if k == "cpi":
        s = get("CUUR0000SA0")
        return f"{(s[d] / s[month(d, 12)] - 1) * 100:.1f}%" if d in s and month(d, 12) in s else None
    if k == "ppi":
        s = get("WPSFD4")
        return f"{(s[d] / s[month(d, 1)] - 1) * 100:.1f}%".replace("-", "−") if d in s and month(d, 1) in s else None
    return None


def fomc(day):
    """聯準會聲明裡的利率區間。day 是美國日期。"""
    u = f"https://www.federalreserve.gov/newsevents/pressreleases/monetary{day.replace('-', '')}a.htm"
    q = requests.get(u, headers=UA, timeout=25)
    if q.status_code == 404:
        return None
    q.raise_for_status()
    t = re.sub(r"<[^>]+>|\s+", " ", q.text).replace("\u2011", "-")
    m = re.search(r"target range for the federal funds rate (?:at|to|by [^.]{0,40}? to) ([\d\-/]+) to ([\d\-/]+) percent", t)
    f = lambda s: sum(eval_frac(p) for p in s.split("-") if p)
    return f"{f(m[1]):.2f}～{f(m[2]):.2f}%" if m else None


def eval_frac(p):
    a = p.split("/")
    return float(a[0]) / float(a[1]) if len(a) == 2 else float(p)


def index(t):
    q = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{t}", params={"range": "3mo", "interval": "1d"}, headers=UA, timeout=25)
    q.raise_for_status()
    r = q.json()["chart"]["result"][0]
    return [[datetime.fromtimestamp(a, timezone.utc).strftime("%Y-%m-%d"), round(c, 2)] for a, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]) if c]


def gauges():
    """利率、油價、匯率、費半、標普，最近兩個多月。"""
    import flow
    a = (datetime.now(TP) - timedelta(80)).strftime("%Y-%m-%d")
    g = {"y10": lambda: [[r.date, r.value] for r in flow.fm("GovernmentBondsYield", a, "United States 10-Year").itertuples()], "oil": lambda: [[r.date, r.price] for r in flow.fm("CrudeOilPrices", a, "WTI").itertuples()],
         "usd": lambda: [[r.date, r.spot_sell] for r in flow.fm("TaiwanExchangeRate", a, "USD").itertuples() if r.spot_sell > 0], "sox": lambda: index("%5ESOX"), "spx": lambda: index("%5EGSPC")}
    out, err = {}, []
    for k, f in g.items():
        try:
            v = f()
            if len(v) < 20:
                raise ValueError(f"只有 {len(v)} 天")
            out[k] = v[-45:]
        except Exception as e:
            err.append(f"{k} {type(e).__name__}")
    try:
        r = flow.fm("TaiwanFuturesDaily", (datetime.now(TP) - timedelta(12)).strftime("%Y-%m-%d"), "TX")
        out["night"] = flow.night({"dTX": r}, r[r.trading_session == "position"].date.max())
    except Exception as e:
        err.append(f"夜盤 {type(e).__name__}")
    return out, err


# ---------- 每日分析（規則版） ----------
def groups(feed, now, hours=24):
    """過去 24 小時有方向的消息，同一類（同一條規則、同一族群）合成一組，避免一件事被重複加分。
    一組的份量＝最重要的那則，3 則以上再加 1。"""
    G = {}
    for x in feed:
        if now - hours * 3600 < x["t"] <= now + 600 and x.get("d") and x["k"] != "公司":
            w = [] if x.get("i") == "大盤" else x.get("w") or []
            G.setdefault((x["d"], x.get("i") or x["h"], w[0] if w else ""), []).append(x)
    return [(k[0], max(x.get("q") or x["p"] for x in v) + (len(v) > 2), v) for k, v in G.items()]


def balance(feed, now):
    g = groups(feed, now)
    return sum(p for d, p, _ in g if d > 0), sum(p for d, p, _ in g if d < 0)


def analyse(feed, ev, g, now):
    a, b = balance(feed, now)
    lean = "偏多" if a > b * 1.25 and a - b >= 2 else "偏空" if b > a * 1.25 and b - a >= 2 else "多空差不多"
    day = [x for x in feed if now - 24 * 3600 < x["t"] <= now and x["k"] != "公司"]
    S = {}
    for d, p, v in groups(feed, now):
        for s in {s for x in v for s in x.get("w") or []}:
            S[s] = S.get(s, 0) + d * p
    up, dn = [k for k, v in sorted(S.items(), key=lambda i: -i[1]) if v >= 2][:3], [k for k, v in sorted(S.items(), key=lambda i: i[1]) if v <= -2][:3]
    pct = lambda s: (s[-1][1] / s[-2][1] - 1) * 100
    sign = lambda v: ("+" if v >= 0 else "−") + f"{abs(v):.1f}%"
    one = [f"{n} {sign(pct(g[k]))}（{int(g[k][-1][0][5:7])}/{int(g[k][-1][0][8:])}）" for k, n in (("sox", "費半"), ("spx", "標普 500")) if g.get(k)]
    if g.get("night"):
        one.append(f"台指期夜盤 {sign(g['night']['p'])}")
    two = []
    if g.get("y10"):
        c = g["y10"][-1][1] - g["y10"][-6][1]
        two.append(f"美國 10 年期利率 {g['y10'][-1][1]:.2f}%，" + (f"5 天升 {c:.2f} 個百分點，漲多的科技股壓力變大。" if c > .05 else f"5 天降 {-c:.2f} 個百分點，壓力減輕。" if c < -.05 else "這幾天變化不大。"))
    two.append(("消息面對 " + "、".join(up) + " 有利。" if up else "") + ("對 " + "、".join(dn) + " 不利。" if dn else ""))
    nx = [e for e in ev if e["ts"] > now and e["p"] >= 2 and ":" in e["t"]]
    nx = sorted((nx[:1] + [e for e in nx[1:] if e["p"] == 3])[:3], key=lambda e: e["ts"])
    w = lambda e: f"{int(e['d'][5:7])}/{int(e['d'][8:])} {e['t']} {e['n']}"
    top = max((x for x in day if x.get("d") == (1 if a >= b else -1)), key=lambda x: ((x.get("q") or x["p"]), x["t"]), default=None)
    return {"lean": lean, "a": a, "b": b, "sec": {k: v for k, v in S.items() if v}, "head": f"過去 24 小時消息{lean}", "top": top["h"] if top else "", "one": "，".join(one) + ("。" if one else ""), "two": "".join(two), "three": "；".join(map(w, nx)) + ("。" if nx else "")}


def claude_note(path):
    """Claude 每天早上寫的分析（公開分支上的純文字 JSON）。格式不對就整份不用。"""
    try:
        j = json.loads(Path(path).read_text("utf-8"))
        s = lambda v, n: re.sub(r"[<>]", "", str(v))[:n]
        ok = {"date": s(j["date"], 10), "at": s(j.get("at", ""), 16), "head": s(j["head"], 60), "steps": [[s(a, 12), s(b, 160)] for a, b in j["steps"]][:4], "lean": {"偏多": "偏多", "偏空": "偏空"}.get(j.get("lean"), "多空差不多")}
        datetime.fromisoformat(ok["date"])
        ev = []
        for e in j.get("events", [])[:80]:
            if re.fullmatch(r"20\d\d-\d\d-\d\d", str(e.get("d"))) and e.get("n") and (not e.get("t") or re.fullmatch(r"\d\d:\d\d|整天|下午", str(e["t"]))):
                x = {k: s(e[k], 90) for k in ("k", "d", "t", "n", "a", "hi", "lo", "w", "pv", "fc", "ac") if e.get(k)}
                if str(e.get("u", "")).startswith("https://"):
                    x["u"] = s(e["u"], 200)
                if e.get("p") in (1, 2, 3):
                    x["p"] = e["p"]
                ev.append(x)
        return ok, ev
    except FileNotFoundError:
        return None, []
    except Exception as e:
        note("warning", f"每日分析檔格式有誤，這次不使用：{type(e).__name__} {str(e)[:60]}")
        return None, []


def build(old, note_path=None, now=None):
    now = int(now or time.time())
    bad, new, st = [], [], old.get("st") or {}
    with ThreadPoolExecutor(6) as p:
        for src, f in [(s, p.submit(rss, s)) for s in FEEDS] + [(("公開資訊觀測站", "公司", MOPS, 0), p.submit(mops))]:
            try:
                new += f.result()
            except Exception as e:
                bad.append(f"{src[0]}{src[1]} {type(e).__name__}")
    hour = lambda k, n: now - st.get(k, 0) > n * 60 - 90
    ff, g = old.get("ff") or [], old.get("g") or {}
    if hour("ff", 60) or not ff:
        try:
            ff, st["ff"] = forexfactory(), now
        except Exception as e:
            bad.append(f"經濟行事曆 {type(e).__name__}")
    if hour("g", 60) or not g:
        v, err = gauges()
        g = {**g, **v}
        bad += err
        st["g"] = now
    mine, extra = claude_note(note_path) if note_path else (None, [])
    acts = {k: v for k, v in (old.get("act") or {}).items()}
    prev = {**cal.PREV, **(old.get("prev") or {})}
    if hour("pv", 720) or "cpi" not in prev:              # 每半天確認一次美國官方最新數字，當作「上次」
        try:
            m = datetime.fromtimestamp(now, TP).strftime("%Y-%m-%d")
            wait = {e["k"] for e in cal.events() if 0 <= now - e["ts"] < 3 * 86400 and not (old.get("act") or {}).get(f"{e['k']}|{e['d']}")}
            for k in ("nfp", "ue", "cpi", "ppi"):
                if k in wait and k in prev:              # 剛公布、還沒記下結果的，先保留原本的「上次」
                    continue
                v = next(filter(None, (released({"k": k, "d": month(m, b) + "-28"}) for b in (0, 1, 2))), None)
                if v:
                    prev[k] = v
            st["pv"] = now
        except Exception as x:
            bad.append(f"美國官方數字 {type(x).__name__}")
    ev = schedule(ff, extra, acts, prev, now)
    for e in ev:                          # 公布後才去查官方數字，查到就記住
        key = f"{e['k']}|{e['d']}"
        if e["k"] in ("nfp", "ue", "cpi", "ppi", "fed") and 0 < now - e["ts"] < 3 * 86400 and not acts.get(key):
            try:
                v = fomc((datetime.fromisoformat(e["d"]) - timedelta(1)).strftime("%Y-%m-%d")) if e["k"] == "fed" else released(e)
                if v:
                    acts.update({key: v, "pv:" + key: e["pv"], "fc:" + key: e["fc"]})      # 連同當時的「上次」和「預估」一起記住
            except Exception as x:
                bad.append(f"{e['n']}公布值 {type(x).__name__}")
    for e in ev:                          # 每天早上補的公布值也要記住
        if e["ac"] and e["ts"] <= now and not acts.get(f"{e['k']}|{e['d']}"):
            key = f"{e['k']}|{e['d']}"
            acts.update({key: e["ac"], "pv:" + key: e["pv"], "fc:" + key: e["fc"]})
    ev = schedule(ff, extra, acts, prev, now)
    fresh = []
    for e in ev:
        if e["ac"] and now - KEEP_H * 3600 < e["ts"] <= now:
            b = e["fc"] or e["pv"]
            x, y = number(e["ac"]), number(b)
            cmp_ = "" if x is None or y is None else ("，和" if x == y else "，高於" if x > y else "，低於") + ("預估 " if e["fc"] else "上次 ") + b + ("相同" if x == y else "")
            fresh.append({"t": e["ts"], "k": "數據", "h": f"{e['n']} {e['ac']}{cmp_}", "s": "官方公布", "u": e["u"] or "https://www.stat.gov.tw/", "r": 0, "d": e["r"], "p": e["p"], "w": []})
    feed = merge([x for x in old.get("feed") or [] if x["k"] != "數據"], new + fresh, now)
    for e in ev:
        if e["ac"] and e["ts"] <= now:
            prev[e["k"]] = e["ac"]
    a = now - 3 * 86400
    return {"now": now, "ev": [{k: v for k, v in e.items()} for e in ev if e["ts"] > a and e["ts"] < now + 75 * 86400], "feed": feed, "g": g, "an": analyse(feed, ev, g, now), "note": mine, "bad": bad, "st": st, "ff": ff, "prev": prev,
            "act": {k: v for k, v in acts.items() if v and k.split("|")[1] > datetime.fromtimestamp(now - 90 * 86400, TP).strftime("%Y-%m-%d")}}


def main():
    from update import Vault
    pw = os.environ.get("SITE_PASSWORD", "")
    if len(pw) < 12:
        sys.exit("請先設定 SITE_PASSWORD（至少 12 個字元）")
    vault, old = Vault(pw), {}
    try:
        old = vault.read(json.loads(Path(sys.argv[1]).read_text("utf-8")))
    except FileNotFoundError:
        print("第一次執行")
    except Exception as e:
        note("warning", f"上一份讀不回來，從頭建立：{type(e).__name__}")
    res = build(old, sys.argv[3] if len(sys.argv) > 3 else None)
    if len(res["feed"]) < 5:
        note("error", f"消息只有 {len(res['feed'])} 則，保留上一份。{res['bad']}")
        sys.exit(1)
    vault.write(Path(sys.argv[2]), res)
    n = {k: sum(x["k"] == k for x in res["feed"]) for k in ("國際", "國內", "公司", "數據")}
    note("warning" if res["bad"] else "notice", f"{datetime.fromtimestamp(res['now'], TP):%m/%d %H:%M} 消息 {n}，利多 {res['an']['a']} 利空 {res['an']['b']}，行事曆 {len(res['ev'])} 項，每日分析 {res['note'] and res['note']['date']}" + (f"，沒抓到 {res['bad']}" if res["bad"] else ""))


if __name__ == "__main__":
    main()
