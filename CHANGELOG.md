# 修改紀錄 (Changelog)

本文件記錄「理財魔術師：我的投資配方算算看」從初期雛型到正式 MVP 之關鍵架構與資料演進。

## [v1.3] - 2026-12-24（AI 無監督分群 + 專案精簡）
- **新增無監督機器學習分群**：於 [data_pipeline.py](scripts/data_pipeline.py) 加入 **Agglomerative Hierarchical Clustering（Average Linkage、相關性距離）**，並透過 **Silhouette Score** 自動挑選最佳分群數（`k=3`, Silhouette `0.1868`）。
- **MVP 隱形集中偵測升級**：[quant-engine.js](js/quant-engine.js)、[index.html](index.html) 與 [app.js](js/app.js) 整合「AI 實質連動群組分佈」視覺條與跨市場隱形集中警示，主動揭露「表面不同產業、實質同漲同跌」的群聚風險。
- **專案精簡化**：移除非 MVP 所需之中繼與模擬資料檔（`raw_historical_prices.csv`、`cleaned_market_dataset.json`、`yahoo_finance_quotes_202612.csv`、`js/data-pipeline.js`）與未掛載之試算函式，僅保留 MVP 執行所需資料、腳本、測試與修改紀錄。

## [v1.2] - 2026-12-24（真實 Yahoo Finance 月資料 + 歷史匯率換算）
- **真實市場資料接入**：建立免費 GitHub Actions 工作流程（[.github/workflows/update-market-data.yml](.github/workflows/update-market-data.yml)），透過 `yfinance` 直接從 `finance.yahoo.com` 抓取 2021-01 ~ 2026-12 含息還原月收盤價（`Adj Close`，含 `00679B.TWO` 上櫃代號對齊）。
- **歷史當期匯率換算**：新增 [usdtwd_monthly.csv](data/usdtwd_monthly.csv)（`TWD=X`），所有美股／美元 ETF 皆以**各月當期匯率**換算為新台幣後再計算報酬、波動度與 Ledoit-Wolf 共變異數矩陣。
- **動態匯率與報價**：[assets-data.js](js/assets-data.js) 與下單試算表改由資料集動態讀取最新收盤價與匯率（`33.005` TWD），不再寫死固定值。

## [v1.1] - 2026-12-23（顧客端 UI 重構與 GitHub Pages 上線）
- **純顧客視角介面**：將 [index.html](index.html) 與 [app.js](js/app.js) 重構為面向一般投資人的四大旅程分頁（風險與連動體檢、黃金比例最佳化、股災抗跌測試、適配測驗與下單清單），並加入隱私脫敏模式與配方儲存功能。
- **GitHub Pages 部署**：發佈至 `https://13155305.github.io/wealth-magician/`。

## [v1.0] - 2026-12-22（四大核心模組初版）
- 完成 15 檔台美股／ETF 投資沙盒、Box-Capped 馬可維茲最佳化、XAI 歐拉邊際風險歸因、2008／2020／2022 歷史壓力測試、RiskFit 體適能測驗與台美股下單股數試算表。
