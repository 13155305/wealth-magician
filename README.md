# 理財魔術師：我的投資配方算算看 (Wealth Magician)

專為散戶打造——兼顧收益與風險的量化投資沙盒（線上 MVP：https://13155305.github.io/wealth-magician/）。

> **⚖️ 投資警語與免責聲明**：本系統僅供學術研究與量化投資教育試算使用，不構成任何證券、ETF 或金融商品之投資建議。歷史回測與壓力測試數據不代表未來表現。

---

## 1. 四大核心功能與 AI 應用

| 模組 | 顧客價值 | 核心演算法／AI 技術 |
| :--- | :--- | :--- |
| **自選配方沙盒** | 像調配飲料般自由搜尋台美股／ETF 並拖曳權重，即時試算報酬與波動 | `15×15` Ledoit-Wolf 收縮共變異數矩陣 (`delta=0.20`) |
| **風險與連動體檢** | 抓出「表面分散、實質同漲同跌」的隱形集中風險 | **無監督階層式分群 (Agglomerative Clustering + Silhouette Score)** + 相關係數矩陣 |
| **黃金比例最佳化** | 一鍵找出最高夏普值或最低波動配比，並白話解釋調整原因 | **Box-Capped 馬可維茲投影梯度最佳化** + **XAI 歐拉邊際風險歸因** |
| **股災抗跌與下單** | 模擬 2008 / 2020 / 2022 股災回撤，換算台股張數／零股與美股股數 | 歷史情境壓力測試 + RiskFit 適配測驗 + 動態匯率下單清單 |

---

## 2. 專案檔案結構（MVP 精簡版）

```text
wealth-magician/
├── .github/workflows/
│   └── update-market-data.yml      # GitHub Actions 定期從 finance.yahoo.com 更新資料
├── data/
│   ├── yahoo_monthly_prices.csv    # 2021-01 ~ 最新月份 15 檔標的 Yahoo Finance 月收盤與 Adj Close
│   ├── usdtwd_monthly.csv          # 同期間 TWD=X 美元兌新台幣月匯率
│   └── yahoo_finance_quotes.csv    # 最新收盤價與當日匯率對照表
├── scripts/
│   └── data_pipeline.py            # 歷史匯率換算、Ledoit-Wolf 共變異數與無監督階層式分群管道
├── js/
│   ├── empirical-dataset.js        # 由 data_pipeline.py 產生之 MVP 前端數據模組
│   ├── assets-data.js              # 15 檔標的索引、動態匯率與預設配方
│   ├── quant-engine.js             # 相關係數、AI 分群集中警示與實證回測
│   ├── markowitz.js                # Box-Capped 馬可維茲最佳化與 5 模型基準對比
│   ├── xai-guardrails.js           # XAI 歐拉風險歸因與白話決策解釋
│   ├── stress-test.js              # 2008 / 2020 / 2022 股災壓力測試
│   ├── workflow-business.js        # RiskFit 適配測驗、台美股下單清單與脫敏分享
│   └── app.js                      # 純顧客端互動控制器
├── tests/
│   └── quant-engine.test.mjs       # Node 單元測試 (6 項全數通過)
├── index.html                      # MVP Web UI
├── styles.css                      # 響應式樣式表
├── CHANGELOG.md                    # 專案修改紀錄
└── package.json
```

---

## 3. `finance.yahoo.com` 資料與歷史匯率換算說明

- **真實歷史報酬**：`data/yahoo_monthly_prices.csv` 採 `finance.yahoo.com` 含息與分割還原後之 `Adj Close`（`00679B.TW` 對應 Yahoo 上櫃代號 `00679B.TWO`）。
- **各月當期匯率換算**：美元資產（`NVDA`、`SPY`、`QQQ`、`AAPL`、`MSFT`、`TLT`、`IEF`、`GLD`）於計算月報酬前，皆先乘上 `data/usdtwd_monthly.csv` 該月當期 `TWD=X` 匯率換算為新台幣，完整反映台幣投資人之匯率風險。
- **無監督 AI 分群**：`scripts/data_pipeline.py` 依真實台幣月報酬相關性距離 $d_{ij} = \sqrt{(1 - r_{ij})/2}$ 進行階層式分群，並以輪廓係數（Silhouette Score）自動選出最佳群組數，在模組二主動提醒跨市場隱形集中風險。

---

## 4. 本機執行與驗證指令

```bash
# 1. 重建前端數據模組與 AI 分群結果 (使用 data/ 內之 Yahoo Finance CSV)
python3 scripts/data_pipeline.py

# (選用) 透過 yfinance 從 finance.yahoo.com 線上抓取最新資料
python3 scripts/data_pipeline.py --fetch-live

# 2. 執行單元測試
npm test

# 3. 啟動本機靜態伺服器預覽 Web UI
python3 -m http.server 8080
```
