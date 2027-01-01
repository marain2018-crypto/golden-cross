"""策略九的固定行事曆（2027 年）。日期整理自美國勞工統計局、經濟分析局、聯準會、ISM，以及台灣主計總處、財政部、經濟部、國發會、央行公布的時程；
還沒公布確切日期的不列，由每天早上的整理補上。時間用當地時間記錄，程式再換算成台灣時間（自動處理夏令時間）。"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TP, NY = ZoneInfo("Asia/Taipei"), ZoneInfo("America/New_York")
# 代號: (名稱, 地區, 重要 1~3, 當地時間, 高於預估, 低於預估, 說明, 官方連結)
TYPE = {
    "nfp": ("非農就業人數", "美", 3, "08:30", "利空", "利多", "每月最重要的就業數字。太強，市場擔心升息；變成負的，就改成擔心景氣。", "https://www.bls.gov/news.release/empsit.nr0.htm"),
    "ue": ("失業率", "美", 2, "08:30", "利多", "利空", "失業率高一點，升息壓力會小一點。", "https://www.bls.gov/news.release/empsit.nr0.htm"),
    "cpi": ("消費者物價 CPI（年增）", "美", 3, "08:30", "利空", "利多", "決定聯準會會不會再升息，公布當晚波動最大。", "https://www.bls.gov/news.release/cpi.nr0.htm"),
    "ppi": ("生產者物價 PPI（月增）", "美", 2, "08:30", "利空", "利多", "工廠端的物價，會慢慢傳到消費者物價。", "https://www.bls.gov/news.release/ppi.nr0.htm"),
    "ret": ("零售銷售（月增）", "美", 2, "08:30", "利空", "利多", "美國人花錢的力道。太強，物價不容易降。", "https://www.census.gov/retail/sales.html"),
    "ism": ("ISM 製造業指數", "美", 2, "10:00", "利空", "利多", "50 以上是擴張。市場怕升息的時候，太強反而是壓力。", "https://www.ismworld.org/"),
    "iss": ("ISM 服務業指數", "美", 2, "10:00", "利空", "利多", "服務業是美國經濟最大塊，也看得到物價壓力。", "https://www.ismworld.org/"),
    "gdp": ("經濟成長率", "美", 2, "08:30", "利空", "利多", "每季的總成績，會公布三次，第一次影響最大。", "https://www.bea.gov/data/gdp/gross-domestic-product"),
    "pce": ("PCE 物價指數", "美", 3, "08:30", "利空", "利多", "聯準會最看重的物價數字。", "https://www.bea.gov/data/personal-consumption-expenditures-price-index"),
    "fed": ("聯準會利率決議", "美", 3, "14:00", "利空", "利多", "半小時後主席開記者會，講話內容常比結果更影響股市。", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
    "fes": ("聯準會政策策略會議", "美", 2, "14:00", "", "", "官方行事曆標示為貨幣政策策略會議。", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
    "boj": ("日本央行利率會議", "日", 2, "整天", "利空", "利多", "日圓急升時，全球資金容易撤出股市。", "https://www.boj.or.jp/en/mopo/mpmsche_minu/"),
    "ecb": ("歐洲央行利率決議", "歐", 1, "整天", "利空", "利多", "影響歐元和歐股，對台股影響較小。", "https://www.ecb.europa.eu/"),
    "tcp": ("台灣消費者物價（年增）", "台", 2, "16:00", "利空", "利多", "高於 2% 太久，央行就可能升息。", "https://www.stat.gov.tw/"),
    "tex": ("台灣出口", "台", 2, "16:00", "利多", "利空", "看 AI 伺服器和晶片出貨。", "https://www.mof.gov.tw/"),
    "tor": ("外銷訂單", "台", 2, "16:00", "利多", "利空", "客戶下的訂單，通常領先出口 1 到 3 個月。", "https://www.moea.gov.tw/"),
    "tue": ("台灣失業率", "台", 1, "16:00", "", "", "影響通常不大。", "https://www.stat.gov.tw/"),
    "tnd": ("景氣燈號", "台", 2, "16:00", "", "", "連續紅燈太久，要留意是不是過熱。", "https://index.ndc.gov.tw/"),
    "tm1": ("台灣貨幣供給 M1B", "台", 1, "16:20", "利多", "利空", "市場上的活錢多不多。", "https://www.cbc.gov.tw/"),
    "cbc": ("台灣央行利率決議", "台", 3, "16:30", "利空", "利多", "每季一次，升息對營建和高負債公司不利。", "https://www.cbc.gov.tw/"),
    "rev": ("上市櫃月營收截止", "台", 2, "整天", "", "", "所有公司上個月的營收都會出來，留意年增和月增。", "https://mops.twse.com.tw/"),
    "tsm": ("台積電月營收", "台", 3, "13:30", "利多", "利空", "直接影響大盤和半導體。", "https://investor.tsmc.com/"),
    "tsc": ("台積電法說會", "台", 3, "14:00", "", "", "看資本支出和毛利率，影響整條半導體供應鏈。", "https://investor.tsmc.com/"),
    "off": ("台股休市", "台", 2, "整天", "", "", "休市期間的國際消息，會在下一個開盤日一次反映。", "https://www.twse.com.tw/"),
    "opn": ("台股新年開盤", "台", 2, "09:00", "", "", "先反映休市期間的國際股市。", "https://www.twse.com.tw/"),
    "usx": ("美股休市", "美", 1, "整天", "", "", "當晚沒有美股可以參考。", "https://www.nyse.com/markets/hours-calendars"),
    "ces": ("CES 消費電子展（到 1/9）", "美", 2, "整天", "", "", "AI、機器人、車用題材容易有消息。", "https://www.ces.tech/"),
}
DATE = {
    "nfp": "0108 0205 0305 0402 0507 0604 0702 0806 0903 1008 1105 1203", "cpi": "0113 0211 0310 0413 0512 0610 0714 0811 0914 1014 1110 1210",
    "ppi": "0114 0212 0312 0414 0513 0611 0715 0810 0910 1015 1112 1215", "ret": "0115 0217 0316 0416 0514 0616 0716 0816 0916 1015 1116 1215",
    "ism": "0105 0201 0301 0401 0503 0601 0701 0802 0901 1001 1101 1201", "iss": "0107 0203 0303 0405 0505 0603 0706 0804 0903 1005 1103 1203",
    "gdp": "0128 0225 0331 0429 0527 0625 0729 0825 0930 1028 1124 1222", "pce": "0128 0225 0331 0429 0527 0625 0729 0825 0930",
    "fed": "0127 0317 0428 0609 0728 0915 1117", "fes": "1027", "boj": "0122 0318 0428 0611 0722 0922 1029 1217", "ecb": "0204 0318 0429 0610 0722 0909 1028 1216",
    "tcp": "0108", "tex": "0108", "tor": "0120 0224 0323 0420 0520 0622 0720 0820 0921 1020 1123 1221", "tue": "0125 0225 0324 0426 0524 0623 0722 0823 0923", "tnd": "0128", "tm1": "0122",
    "cbc": "0318 0617 0923 1216", "tsm": "0108", "tsc": "0114", "opn": "0104", "ces": "0106", "usx": "0118 0215 0326 0531 0618 0705 0906 1125 1224",
    "off": "0202 0203 0204 0205 0208 0209 0210 0301 0405 0406 0430 0609 0915 0928 1011 1025 1224 1231",
}
DATE["ue"] = DATE["nfp"]
# 上一次公布的數字（程式查到新的會自動換掉）與官方預估
PREV = {"ism": "55.4", "iss": "55.8", "ret": "約持平", "gdp": "4.3%", "pce": "3.8%", "tcp": "2.53%", "tex": "927 億美元", "tor": "1,309.8 億美元", "tue": "3.31%", "tnd": "紅燈", "tm1": "4.69%", "fed": "4.00～4.25%"}
GUESS = {"tex|2027-01-08": "876～912 億美元", "tor|2027-01-20": "1,231～1,270 億美元", "nfp|2027-01-08": "+6.7 萬", "ue|2027-01-08": "4.1%"}


def revenue(y=2027):
    """每月 10 日前公布上月營收，遇週末順延到週一。"""
    for m in range(1, 13):
        d = datetime(y, m, 10)
        while d.weekday() > 4:
            d += timedelta(1)
        yield d.strftime("%m%d")


def events(y=2027):
    """→ [{k 代號, d 台灣日期, t 台灣時間或「整天」, ts 排序用時間戳}]"""
    out = []
    for k, s in {**DATE, "rev": " ".join(revenue(y))}.items():
        zone = NY if TYPE[k][1] == "美" else TP
        for x in s.split():
            out.append(at(k, datetime(y, int(x[:2]), int(x[2:])), TYPE[k][3], zone))
    return sorted(out, key=lambda e: e["ts"])


def at(k, day, clock, zone):
    if ":" not in clock:
        return {"k": k, "d": day.strftime("%Y-%m-%d"), "t": clock, "ts": int(day.replace(tzinfo=TP).timestamp())}
    h, m = map(int, clock.split(":"))
    t = day.replace(hour=h, minute=m, tzinfo=zone).astimezone(TP)
    return {"k": k, "d": t.strftime("%Y-%m-%d"), "t": t.strftime("%H:%M"), "ts": int(t.timestamp())}
