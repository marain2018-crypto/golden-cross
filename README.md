# 飆股雷達

每個交易日盤後掃描台股上市、上櫃普通股，依自訂飆股指標（`scripts/surge.py`）與 60/240MA 黃金交叉篩選。

## 上線步驟（只需做一次）
1. 在 GitHub 建立新的儲存庫，預設分支為 `main`。免費帳號使用 GitHub Pages 需設為公開（Public）。
2. 先到 **Settings → Pages → Build and deployment → Source**，選 **GitHub Actions**。
3. 到 **Settings → Secrets and variables → Actions → New repository secret**，名稱填 `SITE_PASSWORD`，內容填你要的網站密碼（至少 12 個字元，不要和其他網站共用）。
4. 把這個資料夾的所有內容上傳到儲存庫，包含隱藏的 `.github` 資料夾。
5. 到 **Actions** 查看「盤後更新」。成功後，網址會顯示在該次執行的頁面上。

之後週一至週五台灣時間 17:52（約 18:00 完成）與 22:37 各執行一次（GitHub 排程可能延遲）。券資比要等晚上融資融券公布後，第二次才會是當天資料。也可以在 Actions 按 **Run workflow** 手動更新。

更換密碼：更新 `SITE_PASSWORD` 後按一次 **Run workflow**。舊版資料仍留在 Git 紀錄中，知道舊密碼的人仍可解開舊清單。

資料以 AES-256 加密，但加密檔是公開的，任何人都能離線猜密碼，所以請用長密碼。

## 修改條件
- 均線天數、KD、MACD、分價圖天數與格數：`scripts/indicators.py` 最上方
- 還原／未還原股價：`scripts/update.py` 的 `ADJUST`
- 執行時間：`.github/workflows/update.yml` 的 `cron`（UTC，台灣時間減 8 小時）

## 在自己的電腦執行
    pip install -r requirements.txt
    python scripts/update.py --demo   # 模擬資料；真實資料需先設定環境變數 SITE_PASSWORD
    python -m http.server -d docs     # 開啟 http://localhost:8000

## 資料來源與限制
- 策略九（`scripts/news.py`、`scripts/calendar9.py`、`.github/workflows/news.yml`）：GitHub 的排程常常延後很久，所以每次啟動會連續更新 3 次、間隔 10 分鐘（台灣時間 1 點到 6 點只更新 1 次），結果加密後放在 `live` 分支，只有一個檔案、每次覆蓋，不會重新發布網站。消息只收標題和原文連結；利多利空是關鍵字規則，同一類只算一次，尚未回測。行事曆是 2027 年的官方時程，每年要更新 `calendar9.py`；預估值來自 Forex Factory（只有當週）；美國就業、物價與利率的公布值直接查官方。`notes` 分支的 `note.json` 是每天開盤前的整理（公開文字），格式不對就不使用。
- 策略十（`scripts/cb.py`、`scripts/cb_study.json`）：可轉債價格、餘額與賣回日來自櫃買中心每天公布的 CSV，第一次會往回補約 140 天，之後每天只抓新的一天。轉換價以公司公告為準（公開資訊觀測站「轉換公司債公告彙總表」，照生效日套用；櫃買看板常停在發行時的舊價格）。「自動篩選」＝股價大於轉換價、還沒 100% 轉換、還沒到期，股價目標＝轉換價 × 2，賣出點＝轉換價 × 0.9。「剛站上」＝之前至少連續 20 個交易日都在轉換價下面，10 天內收盤站上。「沒有爆量」＝站上那天的 5 日平均成交金額不到前 20 日平均的 1.5 倍。回測數字是 2020～2026 年的結果，不會自動更新；股票只含現在還在交易的公司，結果會偏樂觀。
- 策略八（`scripts/flow.py`、`scripts/chipsx.py`）：大盤的期貨、選擇權、現貨與融資來自 FinMind（整理自期交所、證交所），分數與燈號的定義和 `flow_study.json` 的回測完全相同，改規則要重新回測。個股的借券賣出與當沖來自證交所、櫃買中心，千張大戶與小股東來自集保結算所每週公布的股權分散表（官方只提供最新資料，歷史從 2026/12/24 開始累積）。歷史存在 `cxhist.json`（加密）。個股分數只算回測有用的三種：外資買賣超、投信買超、借券賣出增加（`chipsx.py` 的 `KIND` 第四欄），其他籌碼只顯示變化；回測數字在 `chipsx_study.json`（2024/12～2026/12）。
- 策略七（`scripts/world.py`）：台股加權與櫃買指數來自 FinMind（Yahoo 備援），其他國家指數來自 Yahoo Finance，約 10 年。都是價格指數，不含股息、不換算匯率。還沒收盤的當天不採用；單一市場抓不到時沿用上一份並在頁面註明。漲跌幅在瀏覽器裡用選到的起點重算。
- 策略六（`scripts/warrant.py`）：每檔權證的發行商避險買賣超來自證交所 T86 與櫃買中心三大法人，成交與標的來自兩邊的每日行情，履約價與到期日來自權證基本資料。投資人淨買＝發行商避險買賣超的相反數，是估計值。歷史存在 `wrhist.json`（150 個交易日，加密），每次只補缺的日子；`seed/wrhist.json` 是第一次上線用的加密歷史。規則改 `scripts/warrant.py` 時，`docs/index.html` 的策略六也要一起改。失敗時只有策略六顯示原因，不影響其他策略。回測結果在 `warrant_study.json`（2024/2～2026/12）：照名單買沒有效果，頁面上方會直接寫。
- 策略五（`scripts/chip.py`）：族群用證交所、櫃買中心的官方產業分類，處置股與注意股也來自這兩個單位；大盤指數與含息指數來自 FinMind。`chip.json` 是給網頁重算用的原料，名單在瀏覽器裡用目前條件算，所以規則改 `scripts/chip.py` 時，`docs/index.html` 的策略五也要一起改。`chiphist.json` 存法人歷史，`chiplog.json` 存每天的真實名單。建議條件是用 2020/12～2026/12 的股價回測後選的；回測只含現在還在交易的股票，結果會偏樂觀。
- 策略四（`scripts/margin.py`）：融資融券來自證交所 MI_MARGN 與櫃買中心。第一次補 80 個交易日。判定門檻在檔案最上方。
- 策略三（`scripts/opt.py`）：選擇權、台指期、法人期貨來自 FinMind 公開 API（整理自期交所），加權指數 15 分 K 與日 K 來自 Yahoo Finance。第一次補 60 個交易日，之後只抓最新兩天；失敗時沿用上一份。`scripts/opt_demo.py` 只供模擬資料使用。
- 三大法人：證交所 T86、櫃買中心三大法人買賣明細。第一次會補 60 個交易日，之後只補新的；抓不到時其他功能照常。
- 股票清單：證交所、櫃買中心 OpenAPI。歷史價量：Yahoo Finance（透過非官方套件 yfinance，可能限流或失效）。
- 成功下載率低於 80% 時會中止，網站保留前一次的資料。
- 上市未滿 30 個交易日、當日無交易的股票與 ETF 不列入；天數不足的指標會顯示無法計算。
- 公開或商業使用前，請確認各資料來源的授權條款。
