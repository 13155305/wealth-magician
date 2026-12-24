# 理財魔術師：我的投資配方算算看 (Wealth Magician Quantitative Sandbox)

專為散戶打造——兼顧收益與風險的量化投資沙盒（期末專題 MVP 完整實作）。

> **⚖️ 投資警語與免責聲明**：本系統僅供學術研究與量化投資教育試算使用，不構成任何證券、ETF 或金融商品之投資建議。歷史回測與壓力測試數據不代表未來表現。

---

## 1. 專案動機與 VPC 價值主張對接 (50%)

散戶投資者常面臨三大痛點：**複雜計算門檻**、**高度相關的假分散盲點**、以及**面對市場暴跌時的恐慌情緒（Panic）**。本系統透過四個核心模組與三步驟落地工作流，直接對接期中提案之 VPC：

| VPC 構面 | 系統落地功能 |
| :--- | :--- |
| **Pain Relievers (痛點解方)** | ① 拖曳滑桿 1 秒完成 `15×15` 共變異數與夏普值運算<br>② 主動偵測「單一產業集中」與「高相關假分散」（如台積電 × 輝達）<br>③ 重現 2008 金融海嘯（-50%）、2020 疫情（-35%）、2022 升息熊市（-25%）預估最大虧損 |
| **Gain Creators (獲益創造)** | ① 一鍵計算馬可維茲效率前緣與黃金配比，顯著超越 `1/N` 等權重與大盤基準<br>② **XAI 歐拉邊際風險歸因**白話解釋 AI 調整理由<br>③ **RiskFit 體適能**匹配 + 台美股**張數／零股進場下單清單**與 CSV 匯出 |

---

## 2. 系統架構與資料管道 (30% AI + 10% Data Pipeline)

```mermaid
flowchart LR
  A["原始 CSV 股價 (data/raw_historical_prices.csv)"] --> B["Python ETL 清洗管道 (去重/格式/缺值/Winsorize)"]
  B --> C["Ledoit-Wolf 收縮共變異數矩陣 (empirical-dataset.js)"]
  C --> D["模組一：自選配方沙盒"]
  D --> E["模組二：量化引擎與實證回測 (Sharpe/Sortino/Calmar/MDD)"]
  E --> F["模組三：Box-Capped 馬可維茲最佳化 + XAI 歐拉歸因 + 3 層安全閘門"]
  E --> G["模組四：2008 / 2020 / 2022 歷史情境壓力測試"]
  F & G --> H["落地執行：RiskFit 體適能 + 台美股下單清單 + 脫敏報告"]
```

### 核心檔案結構

```text
wealth-magician/
├── data/
│   ├── raw_historical_prices.csv        # 72 個月 (2021-01~2026-12) 原始資料（含髒資料測試案例）
│   ├── yahoo_finance_quotes_202612.csv  # Yahoo Finance / TWSE 參考報價與殖利率對照表 (2026-12-24 基準)
│   └── cleaned_market_dataset.json      # 清洗後實證數據集與稽核統計
├── scripts/
│   └── data_pipeline.py                 # 自動化 ETL 清洗與 Ledoit-Wolf 收縮共變異數管道 (支援 --fetch-live)
├── js/
│   ├── empirical-dataset.js             # 由 Python 管道自動匯出之 JS 模組
│   ├── assets-data.js                   # 15 檔台美股/ETF 資料庫、匯率 (33.04) 與預設配方
│   ├── data-pipeline.js                 # 瀏覽器端即時髒資料清洗與自訂 CSV 上傳解析
│   ├── quant-engine.js                  # 模組二：相關係數矩陣、風險警示、實證淨值與 Sortino/Calmar
│   ├── markowitz.js                     # 模組三：Box-Capped 單體投影最佳化、效率前緣與 5 模型基準對比
│   ├── xai-guardrails.js                # XAI 歐拉風險貢獻歸因與 3 層 AI 安全閘門
│   ├── stress-test.js                   # 模組四：2008/2020/2022 歷史危機壓力測試
│   ├── workflow-business.js             # RiskFit 測驗、台美股下單清單、脫敏報告、FinOps 試算器
│   └── app.js                           # 前端互動控制器
├── tests/
│   └── quant-engine.test.mjs            # Node 單元測試 (7 項全數通過)
├── index.html                           # 完整 Web UI
├── styles.css                           # 響應式樣式表
└── package.json
```

---

## 3. `finance.yahoo.com` 月資料 + 歷史匯率換算

- **原始股價來源**：`.github/workflows/update-market-data.yml` 透過 `yfinance` 直接從 `finance.yahoo.com` 抓取 2021-01 至最新交易日的月收盤資料（採用含息與分割還原後之 `Adj Close`），儲存於 `data/yahoo_monthly_prices.csv` 與 `data/yahoo_finance_quotes.csv`。
- **各月當期匯率換算 (`data/usdtwd_monthly.csv`)**：抓取 `USDTWD=X` 同期間月收盤匯率，所有美股／美元計價 ETF（如 `NVDA`、`SPY`、`QQQ`、`AAPL`、`MSFT`、`TLT`、`IEF`、`GLD`）皆於**該月當期匯率**換算為新台幣後，再計算月報酬率、波動度、Ledoit-Wolf 共變異數矩陣與實證回測，完整反映新台幣投資人承擔之匯率風險。
- **下單試算匯率**：前端 `js/assets-data.js` 直接讀取 `EMPIRICAL_DATASET.pipelineAudit.usdTwdRate` 與 `asOfDate`，不寫死匯率。
- **前瞻預期報酬 (`expectedReturn`)**：採用無匯率偏誤之長期週期假設（債券 ETF `TLT`、`IEF`、`00679B.TW` 採最新殖利率基準），並於 `empiricalReturnTwd` 另行記錄新台幣實證年化報酬；`js/quant-engine.js` 中度相關性警示門檻設為 `0.55`（高度警示 `0.70`）。

---

## 4. 商業可行性與 AI FinOps 成本效益

- **商業模式**：`SaaS Freemium`（免費沙盒試算 + Pro 訂閱 `NT$199/月` 解鎖多組再平衡追蹤與進階回測）搭配**券商開戶 API 導流分潤**。
- **AI 運算成本優勢**：核心矩陣最佳化與 XAI 歸因採前端確定性數學演算法（邊際推論成本 `NT$0`），相較每次互動呼叫雲端 LLM API，在 5,000 MAU 規模下每月可節省超過 `NT$ 8,000` 以上推論費用，且具備 **100% 零幻覺確定性溯源**。

---

## 5. 本機與 GitHub Actions 同步指令

```bash
# 1. 由 GitHub Actions 自動從 finance.yahoo.com 更新最新月資料與 USDTWD=X (需具備網路存取)
pip install yfinance
python3 scripts/data_pipeline.py --fetch-live

# 2. 若於離線環境僅重跑本地資料清洗與 Ledoit-Wolf 收縮矩陣
python3 scripts/data_pipeline.py

# 3. 執行單元測試 (驗證相關矩陣、歷史匯率換算、Capped Markowitz、XAI 歸因、RiskFit、FinOps)
npm test

# 4. 啟動本機靜態伺服器預覽 Web UI
python3 -m http.server 8080
```
