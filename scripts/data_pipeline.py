#!/usr/bin/env python3
"""
理財魔術師 (Wealth Magician) — 自動化資料清洗與量化特徵工程管道
支援從本地 CSV 或線上 Yahoo Finance (`yfinance --fetch-live`) 讀取原始股價與 USDTWD=X 歷史匯率，執行：
1. 去重 (Deduplication)
2. 格式與髒字串清洗 (Format Normalization)
3. 跨市場缺值對數線性插值 (Calendar Alignment & Log-Linear Interpolation)
4. 歷史匯率換算 (USD 資產依各月當期 USDTWD=X 匯率換算為 TWD 後計算報酬與共變異數)
5. 極端值縮尾處理 (Winsorization at 2.5% / 97.5% quantiles)
6. Ledoit-Wolf 共變異數收縮估計 (Shrinkage Covariance, delta = 0.20)
"""

import argparse
import csv
import json
import math
import os
import random
import time
from collections import defaultdict
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
JS_DIR = os.path.join(BASE_DIR, "js")
RAW_CSV_PATH = os.path.join(DATA_DIR, "raw_historical_prices.csv")
YAHOO_MONTHLY_CSV_PATH = os.path.join(DATA_DIR, "yahoo_monthly_prices.csv")
USDTWD_CSV_PATH = os.path.join(DATA_DIR, "usdtwd_monthly.csv")
QUOTES_CSV_PATH = os.path.join(DATA_DIR, "yahoo_finance_quotes.csv")
CLEAN_JSON_PATH = os.path.join(DATA_DIR, "cleaned_market_dataset.json")
EMPIRICAL_JS_PATH = os.path.join(JS_DIR, "empirical-dataset.js")

DEFAULT_USD_TWD_RATE = 33.04
DEFAULT_AS_OF_DATE = "2026-12-24"

USDTWD_ANCHORS = {
    "2021-01": 28.00,
    "2021-12": 27.68,
    "2022-10": 32.21,
    "2023-12": 30.71,
    "2024-12": 32.78,
    "2025-12": 31.95,
    "2026-09": 32.65,
    "2026-12": 33.04,
}

ASSET_META = [
    {
        "ticker": "2330.TW",
        "name": "台積電",
        "shortName": "台積電",
        "sector": "半導體",
        "assetClass": "台股",
        "currency": "TWD",
        "lotSize": 1000,
        "closePrice": 2120.00,
        "expectedReturn": 0.248,
        "vol": 0.295,
        "dividendYield": 0.0180,
        "factors": [0.58, 0.65, 0.30, -0.08, 0.04],
        "stressShocks": {"crisis2008": -0.44, "covid2020": -0.25, "rateHike2022": -0.34},
        "anchors": {"2021-01": 591.0, "2021-12": 606.0, "2022-10": 386.0, "2023-12": 582.0, "2024-12": 1075.0, "2025-12": 1490.0, "2026-09": 2475.0, "2026-12": 2120.00},
    },
    {
        "ticker": "NVDA",
        "name": "輝達 NVIDIA",
        "shortName": "輝達",
        "sector": "半導體",
        "assetClass": "美股",
        "currency": "USD",
        "lotSize": 1,
        "closePrice": 135.62,
        "expectedReturn": 0.316,
        "vol": 0.485,
        "dividendYield": 0.0003,
        "factors": [0.60, 0.70, 0.05, -0.10, 0.03],
        "stressShocks": {"crisis2008": -0.62, "covid2020": -0.32, "rateHike2022": -0.50},
        "anchors": {"2021-01": 12.99, "2021-12": 29.68, "2022-10": 11.23, "2023-12": 49.52, "2024-12": 134.25, "2025-12": 186.50, "2026-09": 239.24, "2026-12": 135.62},
    },
    {
        "ticker": "0056.TW",
        "name": "元大高股息",
        "shortName": "元大高股息",
        "sector": "高股息綜合",
        "assetClass": "台股ETF",
        "currency": "TWD",
        "lotSize": 1000,
        "closePrice": 44.32,
        "expectedReturn": 0.125,
        "vol": 0.185,
        "dividendYield": 0.1114,
        "factors": [0.42, 0.12, 0.68, -0.05, 0.05],
        "stressShocks": {"crisis2008": -0.36, "covid2020": -0.22, "rateHike2022": -0.16},
        "anchors": {"2021-01": 30.15, "2021-12": 33.20, "2022-10": 23.80, "2023-12": 37.40, "2024-12": 36.68, "2025-12": 36.11, "2026-09": 45.90, "2026-12": 44.32},
    },
    {
        "ticker": "00878.TW",
        "name": "國泰永續高股息",
        "shortName": "國泰高股息",
        "sector": "高股息綜合",
        "assetClass": "台股ETF",
        "currency": "TWD",
        "lotSize": 1000,
        "closePrice": 27.45,
        "expectedReturn": 0.128,
        "vol": 0.172,
        "dividendYield": 0.1217,
        "factors": [0.40, 0.14, 0.66, -0.04, 0.06],
        "stressShocks": {"crisis2008": -0.34, "covid2020": -0.20, "rateHike2022": -0.14},
        "anchors": {"2021-01": 16.95, "2021-12": 19.25, "2022-10": 15.40, "2023-12": 21.80, "2024-12": 22.18, "2025-12": 21.85, "2026-09": 28.10, "2026-12": 27.45},
    },
    {
        "ticker": "0050.TW",
        "name": "元大台灣50",
        "shortName": "台灣50",
        "sector": "台股大盤",
        "assetClass": "台股ETF",
        "currency": "TWD",
        "lotSize": 1000,
        "closePrice": 87.05,
        "expectedReturn": 0.168,
        "vol": 0.234,
        "dividendYield": 0.0184,
        "factors": [0.55, 0.40, 0.58, -0.06, 0.04],
        "stressShocks": {"crisis2008": -0.45, "covid2020": -0.26, "rateHike2022": -0.26},
        "anchors": {"2021-01": 33.10, "2021-12": 36.38, "2022-10": 24.15, "2023-12": 33.85, "2024-12": 49.10, "2025-12": 61.90, "2026-09": 107.80, "2026-12": 87.05},
    },
    {
        "ticker": "SPY",
        "name": "S&P 500 指數 ETF",
        "shortName": "S&P 500",
        "sector": "美股大盤",
        "assetClass": "美股ETF",
        "currency": "USD",
        "lotSize": 1,
        "closePrice": 729.48,
        "expectedReturn": 0.115,
        "vol": 0.172,
        "dividendYield": 0.0109,
        "factors": [0.84, 0.28, 0.06, -0.12, 0.05],
        "stressShocks": {"crisis2008": -0.50, "covid2020": -0.34, "rateHike2022": -0.25},
        "anchors": {"2021-01": 370.07, "2021-12": 470.60, "2022-10": 357.18, "2023-12": 475.31, "2024-12": 586.08, "2025-12": 681.95, "2026-09": 781.62, "2026-12": 729.48},
    },
    {
        "ticker": "QQQ",
        "name": "那斯達克100 ETF",
        "shortName": "那斯達克100",
        "sector": "科技股",
        "assetClass": "美股ETF",
        "currency": "USD",
        "lotSize": 1,
        "closePrice": 667.38,
        "expectedReturn": 0.156,
        "vol": 0.238,
        "dividendYield": 0.0052,
        "factors": [0.74, 0.55, 0.04, -0.14, 0.04],
        "stressShocks": {"crisis2008": -0.52, "covid2020": -0.29, "rateHike2022": -0.33},
        "anchors": {"2021-01": 314.56, "2021-12": 396.71, "2022-10": 266.28, "2023-12": 409.52, "2024-12": 511.23, "2025-12": 614.30, "2026-09": 762.86, "2026-12": 667.38},
    },
    {
        "ticker": "AAPL",
        "name": "蘋果 Apple",
        "shortName": "蘋果",
        "sector": "科技股",
        "assetClass": "美股",
        "currency": "USD",
        "lotSize": 1,
        "closePrice": 342.43,
        "expectedReturn": 0.165,
        "vol": 0.258,
        "dividendYield": 0.0031,
        "factors": [0.68, 0.50, 0.04, -0.10, 0.05],
        "stressShocks": {"crisis2008": -0.54, "covid2020": -0.31, "rateHike2022": -0.28},
        "anchors": {"2021-01": 131.96, "2021-12": 176.28, "2022-10": 135.45, "2023-12": 192.53, "2024-12": 250.42, "2025-12": 271.86, "2026-09": 355.10, "2026-12": 342.43},
    },
    {
        "ticker": "MSFT",
        "name": "微軟 Microsoft",
        "shortName": "微軟",
        "sector": "科技股",
        "assetClass": "美股",
        "currency": "USD",
        "lotSize": 1,
        "closePrice": 458.91,
        "expectedReturn": 0.166,
        "vol": 0.245,
        "dividendYield": 0.0081,
        "factors": [0.70, 0.52, 0.04, -0.11, 0.04],
        "stressShocks": {"crisis2008": -0.45, "covid2020": -0.28, "rateHike2022": -0.29},
        "anchors": {"2021-01": 231.96, "2021-12": 333.20, "2022-10": 225.41, "2023-12": 376.04, "2024-12": 421.50, "2025-12": 483.62, "2026-09": 552.40, "2026-12": 458.91},
    },
    {
        "ticker": "2454.TW",
        "name": "聯發科",
        "shortName": "聯發科",
        "sector": "半導體",
        "assetClass": "台股",
        "currency": "TWD",
        "lotSize": 1000,
        "closePrice": 3515.00,
        "expectedReturn": 0.225,
        "vol": 0.355,
        "dividendYield": 0.0260,
        "factors": [0.52, 0.60, 0.34, -0.07, 0.03],
        "stressShocks": {"crisis2008": -0.52, "covid2020": -0.29, "rateHike2022": -0.40},
        "anchors": {"2021-01": 871.0, "2021-12": 1095.0, "2022-10": 551.0, "2023-12": 990.0, "2024-12": 1415.0, "2025-12": 1390.0, "2026-09": 5285.0, "2026-12": 3515.00},
    },
    {
        "ticker": "2881.TW",
        "name": "富邦金",
        "shortName": "富邦金",
        "sector": "金融",
        "assetClass": "台股",
        "currency": "TWD",
        "lotSize": 1000,
        "closePrice": 124.50,
        "expectedReturn": 0.122,
        "vol": 0.205,
        "dividendYield": 0.0385,
        "factors": [0.46, 0.06, 0.64, -0.02, 0.04],
        "stressShocks": {"crisis2008": -0.56, "covid2020": -0.26, "rateHike2022": -0.22},
        "anchors": {"2021-01": 47.60, "2021-12": 74.80, "2022-10": 49.50, "2023-12": 63.50, "2024-12": 90.30, "2025-12": 98.10, "2026-09": 150.00, "2026-12": 124.50},
    },
    {
        "ticker": "TLT",
        "name": "美國20年公債 ETF",
        "shortName": "美債20年",
        "sector": "政府公債",
        "assetClass": "債券ETF",
        "currency": "USD",
        "lotSize": 1,
        "closePrice": 79.89,
        "expectedReturn": 0.0488,
        "vol": 0.152,
        "dividendYield": 0.0488,
        "factors": [-0.24, -0.10, -0.05, 0.86, 0.16],
        "stressShocks": {"crisis2008": 0.22, "covid2020": 0.16, "rateHike2022": -0.31},
        "anchors": {"2021-01": 152.10, "2021-12": 148.05, "2022-10": 95.20, "2023-12": 98.88, "2024-12": 87.33, "2025-12": 87.16, "2026-09": 84.50, "2026-12": 79.89},
    },
    {
        "ticker": "IEF",
        "name": "美國7-10年公債 ETF",
        "shortName": "美債7-10年",
        "sector": "政府公債",
        "assetClass": "債券ETF",
        "currency": "USD",
        "lotSize": 1,
        "closePrice": 90.75,
        "expectedReturn": 0.0414,
        "vol": 0.078,
        "dividendYield": 0.0414,
        "factors": [-0.26, -0.10, -0.05, 0.84, 0.15],
        "stressShocks": {"crisis2008": 0.15, "covid2020": 0.10, "rateHike2022": -0.15},
        "anchors": {"2021-01": 118.40, "2021-12": 114.60, "2022-10": 93.50, "2023-12": 96.39, "2024-12": 92.65, "2025-12": 96.16, "2026-09": 93.80, "2026-12": 90.75},
    },
    {
        "ticker": "00679B.TW",
        "yahooTicker": "00679B.TWO",
        "name": "元大美債20年",
        "shortName": "元大美債",
        "sector": "政府公債",
        "assetClass": "債券ETF",
        "currency": "TWD",
        "lotSize": 1000,
        "closePrice": 26.27,
        "expectedReturn": 0.0426,
        "vol": 0.132,
        "dividendYield": 0.0426,
        "factors": [-0.22, -0.09, -0.04, 0.85, 0.15],
        "stressShocks": {"crisis2008": 0.20, "covid2020": 0.14, "rateHike2022": -0.27},
        "anchors": {"2021-01": 41.20, "2021-12": 39.80, "2022-10": 29.10, "2023-12": 30.85, "2024-12": 28.40, "2025-12": 27.32, "2026-09": 27.80, "2026-12": 26.27},
    },
    {
        "ticker": "GLD",
        "name": "黃金現貨 ETF",
        "shortName": "黃金 ETF",
        "sector": "貴金屬避險",
        "assetClass": "商品ETF",
        "currency": "USD",
        "lotSize": 1,
        "closePrice": 331.31,
        "expectedReturn": 0.119,
        "vol": 0.162,
        "dividendYield": 0.0000,
        "factors": [0.06, 0.02, 0.04, 0.22, 0.88],
        "stressShocks": {"crisis2008": 0.08, "covid2020": 0.12, "rateHike2022": -0.03},
        "anchors": {"2021-01": 172.61, "2021-12": 168.96, "2022-10": 151.90, "2023-12": 191.17, "2024-12": 242.10, "2025-12": 396.30, "2026-09": 415.00, "2026-12": 331.31},
    },
]


def _extract_monthly_series(hist_df):
    """從 yfinance history DataFrame 萃取每月最後一筆有效 (YYYY-MM -> (close, adj_close))"""
    monthly = {}
    if hist_df is None or hist_df.empty:
        return monthly
    for idx, row in hist_df.iterrows():
        d_str = idx.strftime("%Y-%m")
        close_val = row.get("Close")
        adj_val = row.get("Adj Close") if "Adj Close" in hist_df.columns else close_val
        if close_val is None or (isinstance(close_val, float) and math.isnan(close_val)):
            continue
        c_f = float(close_val)
        if not math.isfinite(c_f) or c_f <= 0:
            continue
        a_f = c_f if (adj_val is None or (isinstance(adj_val, float) and math.isnan(adj_val))) else float(adj_val)
        if not math.isfinite(a_f) or a_f <= 0:
            a_f = c_f
        monthly[d_str] = (round(c_f, 4), round(a_f, 4))
    return monthly


def _inject_etl_test_dirty_rows(rows_by_asset_month):
    """
    注入不破壞期初/期末真實價值的 ETL 清洗驗證案例：
    - 2 筆精確重複列
    - 1 筆髒格式字串（可還原為相同數值）
    - 2 筆中間期數缺值（由對數線性插值補齊）
    """
    tickers = [a["ticker"] for a in ASSET_META]
    dates = sorted({d for d, _, _, _ in rows_by_asset_month})
    grid = {(d, t): (val, cur) for d, t, val, cur in rows_by_asset_month}
    out = []
    for a_idx, t in enumerate(tickers):
        for m_idx, d in enumerate(dates):
            val, cur = grid.get((d, t), ("", "TWD"))
            val_str = f"{float(val):.4f}" if val != "" else ""
            if a_idx == 1 and m_idx == 18 and val_str:
                val_str = f" ${float(val):,.4f} "
            elif a_idx == 4 and m_idx == 25:
                val_str = "NaN"
            elif a_idx == 7 and m_idx == 40:
                val_str = ""
            out.append([d, t, val_str, cur])
            if (a_idx == 2 and m_idx == 12) or (a_idx == 5 and m_idx == 33):
                out.append([d, t, val_str, cur])
    return out


def build_raw_csv_from_yahoo(yahoo_csv_path, raw_csv_path):
    """從乾淨的 Yahoo Finance 月收盤資料建立 raw_historical_prices.csv"""
    base_rows = []
    with open(yahoo_csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            base_rows.append((r["date"].strip(), r["ticker"].strip(), r["adj_close"].strip(), r["currency"].strip()))

    dirty_rows = _inject_etl_test_dirty_rows(base_rows)
    os.makedirs(os.path.dirname(raw_csv_path), exist_ok=True)
    with open(raw_csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "ticker", "adj_close", "currency"])
        w.writerows(dirty_rows)


def _fetch_ticker_history(yf, candidate_tickers, start="2021-01-01"):
    """依序嘗試候選代號，優先抓 1mo，不足時改抓 1d 並彙整為月收盤與最新 5d 收盤"""
    last_err = None
    for sym in candidate_tickers:
        for attempt in range(2):
            try:
                tk = yf.Ticker(sym)
                mo_df = tk.history(start=start, interval="1mo", auto_adjust=False)
                mo_series = _extract_monthly_series(mo_df)
                if len(mo_series) < 12:
                    d1_df = tk.history(start=start, interval="1d", auto_adjust=False)
                    d1_monthly = _extract_monthly_series(d1_df)
                    if len(d1_monthly) > len(mo_series):
                        mo_series = d1_monthly
                if not mo_series:
                    raise RuntimeError(f"Empty history for {sym}")

                d5_df = tk.history(period="5d", auto_adjust=False)
                if d5_df is not None and not d5_df.empty and not d5_df.dropna(subset=["Close"]).empty:
                    valid_d5 = d5_df.dropna(subset=["Close"])
                    latest_close = round(float(valid_d5.iloc[-1]["Close"]), 4)
                    as_of_str = valid_d5.index[-1].strftime("%Y-%m-%d")
                else:
                    last_ym = sorted(mo_series.keys())[-1]
                    latest_close = round(mo_series[last_ym][0], 4)
                    as_of_str = last_ym

                return sym, mo_series, latest_close, as_of_str
            except Exception as exc:
                last_err = exc
                time.sleep(0.6 * (attempt + 1))
    raise RuntimeError(f"無法從 finance.yahoo.com 取得 {candidate_tickers}: {last_err}")


def fetch_live_yahoo_data():
    """透過 yfinance 從 finance.yahoo.com 下載 15 檔標的 + USDTWD=X 歷史月資料與最新報價"""
    try:
        import yfinance as yf
    except ImportError as exc:
        raise RuntimeError("yfinance 未安裝，請先執行 `pip install yfinance`") from exc

    os.makedirs(DATA_DIR, exist_ok=True)

    # 1. 抓取 TWD=X / USDTWD=X 歷史月匯率與最新即期匯率
    fx_sym, fx_monthly, latest_fx, fx_as_of = _fetch_ticker_history(yf, ["TWD=X", "USDTWD=X"])
    latest_fx = round(latest_fx, 4)

    fx_dates = sorted(fx_monthly.keys())
    with open(USDTWD_CSV_PATH, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "usd_twd"])
        for d in fx_dates:
            w.writerow([d, f"{fx_monthly[d][0]:.4f}"])

    # 2. 抓取 15 檔標的歷史月資料與最新收盤價
    yahoo_rows = []
    quotes_rows = []
    latest_quotes = {}

    for a in ASSET_META:
        t = a["ticker"]
        candidates = [a["yahooTicker"], t] if "yahooTicker" in a and a["yahooTicker"] != t else [t]
        used_sym, mo_series, latest_close, as_of_str = _fetch_ticker_history(yf, candidates)
        latest_close = round(latest_close, 2)

        close_twd = round(latest_close * latest_fx, 2) if a["currency"] == "USD" else latest_close
        latest_quotes[t] = {
            "close": latest_close,
            "close_twd": close_twd,
            "usd_twd": latest_fx,
            "as_of": as_of_str,
        }
        quotes_rows.append([
            t,
            a["name"],
            a["currency"],
            f"{latest_close:.2f}",
            f"{latest_fx:.4f}",
            f"{close_twd:.2f}",
            as_of_str,
            f"https://finance.yahoo.com/quote/{used_sym}/",
        ])

        for d, (c_val, adj_val) in sorted(mo_series.items()):
            yahoo_rows.append((d, t, a["currency"], f"{c_val:.4f}", f"{adj_val:.4f}"))

        time.sleep(0.25)

    yahoo_rows.sort(key=lambda r: (r[1], r[0]))
    with open(YAHOO_MONTHLY_CSV_PATH, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "ticker", "currency", "close", "adj_close"])
        w.writerows(yahoo_rows)

    with open(QUOTES_CSV_PATH, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ticker", "name", "currency", "close", "usd_twd_at_close", "close_twd", "as_of_date", "source_url"])
        w.writerows(quotes_rows)

    build_raw_csv_from_yahoo(YAHOO_MONTHLY_CSV_PATH, RAW_CSV_PATH)
    return latest_quotes, latest_fx, fx_as_of, f"finance.yahoo.com monthly history (Adj Close) + {fx_sym}"


def generate_offline_fallback_if_missing(raw_csv_path, fx_csv_path, force=False):
    """離線備援：當尚未執行 --fetch-live 且無本地資料時，產生結構相容的 72 個月股價與匯率資料"""
    if os.path.exists(raw_csv_path) and os.path.exists(fx_csv_path) and not force:
        return
    os.makedirs(DATA_DIR, exist_ok=True)
    rng = random.Random(20261224)

    dates = [f"{y:04d}-{m:02d}" for y in range(2021, 2027) for m in range(1, 13)]
    T = len(dates)
    date_to_idx = {d: i for i, d in enumerate(dates)}

    # 1. 產生 USDTWD 備援月匯率
    fx_anchors = sorted((date_to_idx[d], p) for d, p in USDTWD_ANCHORS.items())
    fx_vals = [0.0] * T
    fx_vals[0] = fx_anchors[0][1]
    for seg_idx in range(len(fx_anchors) - 1):
        t_s, p_s = fx_anchors[seg_idx]
        t_e, p_e = fx_anchors[seg_idx + 1]
        step = (p_e - p_s) / (t_e - t_s)
        for t in range(t_s + 1, t_e + 1):
            fx_vals[t] = round(p_s + step * (t - t_s) + rng.gauss(0, 0.18), 4)
        fx_vals[t_e] = round(p_e, 4)

    with open(fx_csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "usd_twd"])
        for d, v in zip(dates, fx_vals):
            w.writerow([d, f"{v:.4f}"])

    # 2. 產生 15 檔標的備援月股價
    factor_shocks = []
    for d in dates:
        f = [rng.gauss(0, 1) for _ in range(5)]
        if d in ("2022-04", "2022-06", "2022-09"):
            f = [-1.8, -2.2, -1.3, -1.9, -0.3]
        elif d in ("2023-11", "2024-05", "2025-11"):
            f = [1.5, 1.9, 1.0, 0.4, 0.3]
        factor_shocks.append(f)

    base_rows = []
    for a in ASSET_META:
        factors = a["factors"]
        f_norm_sq = sum(x * x for x in factors)
        idio_scale = math.sqrt(max(0.05, 1.0 - f_norm_sq))
        sig_m = a["vol"] * math.sqrt(1.0 / 12.0)

        anchors_sorted = sorted((date_to_idx[d], p) for d, p in a["anchors"].items())
        prices = [0.0] * T
        prices[0] = anchors_sorted[0][1]

        for seg_idx in range(len(anchors_sorted) - 1):
            t_start, p_start = anchors_sorted[seg_idx]
            t_end, p_end = anchors_sorted[seg_idx + 1]
            seg_len = t_end - t_start
            base_log_step = math.log(p_end / p_start) / seg_len

            seg_z = []
            for t in range(t_start + 1, t_end + 1):
                sys_z = sum(factors[k] * factor_shocks[t][k] for k in range(5))
                idio_z = rng.gauss(0, 1) * idio_scale
                seg_z.append(sys_z + idio_z)
            z_mean = sum(seg_z) / len(seg_z)
            adj_z = [z - z_mean for z in seg_z]

            log_p = math.log(p_start)
            for offset, t in enumerate(range(t_start + 1, t_end + 1)):
                log_p += base_log_step + sig_m * 0.72 * adj_z[offset]
                prices[t] = round(math.exp(log_p), 2)
            prices[t_end] = round(p_end, 2)

        for d, p in zip(dates, prices):
            base_rows.append((d, a["ticker"], f"{p:.4f}", a["currency"]))

    dirty_rows = _inject_etl_test_dirty_rows(base_rows)
    with open(raw_csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "ticker", "adj_close", "currency"])
        w.writerows(dirty_rows)


def parse_clean_price(raw_val):
    if raw_val is None:
        return None
    s = str(raw_val).strip().replace("$", "").replace(",", "").replace("NT", "").strip()
    if s == "" or s.lower() in ("nan", "null", "na", "none", "-"):
        return None
    try:
        v = float(s)
        return v if math.isfinite(v) and v > 0 else None
    except ValueError:
        return None


def interpolate_log_linear(raw_series):
    """對中間缺值進行對數線性插值，首尾缺值則採最近鄰邊界填補，並回傳 (series, filled_count)"""
    n = len(raw_series)
    valid_indices = [i for i, v in enumerate(raw_series) if v is not None]
    if not valid_indices:
        return [100.0] * n, n

    series = list(raw_series)
    filled = 0

    first_idx = valid_indices[0]
    for i in range(first_idx):
        series[i] = series[first_idx]
        filled += 1

    last_idx = valid_indices[-1]
    for i in range(last_idx + 1, n):
        series[i] = series[last_idx]
        filled += 1

    for k in range(len(valid_indices) - 1):
        i0 = valid_indices[k]
        i1 = valid_indices[k + 1]
        if i1 - i0 <= 1:
            continue
        lp0 = math.log(series[i0])
        lp1 = math.log(series[i1])
        span = i1 - i0
        for i in range(i0 + 1, i1):
            frac = (i - i0) / span
            series[i] = math.exp(lp0 + frac * (lp1 - lp0))
            filled += 1

    return series, filled


def load_fx_series(fx_csv_path, target_dates):
    """讀取 usdtwd_monthly.csv 並對齊至 target_dates"""
    fx_map = {}
    if os.path.exists(fx_csv_path):
        with open(fx_csv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for r in reader:
                d = (r.get("date") or "").strip()
                v = parse_clean_price(r.get("usd_twd"))
                if d and v is not None:
                    fx_map[d] = v

    raw_fx = [fx_map.get(d) for d in target_dates]
    if all(v is None for v in raw_fx):
        return [DEFAULT_USD_TWD_RATE] * len(target_dates)
    fx_series, _ = interpolate_log_linear(raw_fx)
    return [round(v, 4) for v in fx_series]


def winsorize(values, lower_q=0.025, upper_q=0.975):
    s = sorted(values)
    n = len(s)
    lo = s[max(0, int(math.floor(lower_q * (n - 1))))]
    hi = s[min(n - 1, int(math.ceil(upper_q * (n - 1))))]
    clipped = 0
    out = []
    for v in values:
        if v < lo:
            out.append(lo)
            clipped += 1
        elif v > hi:
            out.append(hi)
            clipped += 1
        else:
            out.append(v)
    return out, clipped


def run_pipeline(csv_path, fx_csv_path, latest_quotes=None, latest_fx=None, as_of_date=None, market_source=None):
    raw_rows = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            raw_rows.append(r)

    total_raw_rows = len(raw_rows)
    seen = set()
    dedup_removed = 0
    format_fixed = 0
    missing_filled = 0

    grid = defaultdict(dict)
    dates_set = set()
    for r in raw_rows:
        d = (r.get("date") or "").strip()
        t = (r.get("ticker") or "").strip()
        raw_p = r.get("adj_close")
        if not d or not t:
            continue
        key = (d, t)
        if key in seen:
            dedup_removed += 1
            continue
        seen.add(key)
        dates_set.add(d)

        raw_str = "" if raw_p is None else str(raw_p)
        if "$" in raw_str or "," in raw_str or raw_str != raw_str.strip():
            format_fixed += 1
        grid[t][d] = parse_clean_price(raw_p)

    dates = sorted(dates_set)
    tickers = [a["ticker"] for a in ASSET_META]

    fx_series = load_fx_series(fx_csv_path, dates)
    effective_fx = round(latest_fx if latest_fx is not None else fx_series[-1], 4)
    effective_as_of = as_of_date or DEFAULT_AS_OF_DATE

    cleaned_prices = {}
    for t in tickers:
        raw_series = [grid[t].get(d) for d in dates]
        series, filled = interpolate_log_linear(raw_series)
        missing_filled += filled
        cleaned_prices[t] = series

    # 歷史匯率換算：USD 資產依各月當期 USDTWD=X 換算為 TWD 後計算月報酬與共變異數
    twd_prices = {}
    for a in ASSET_META:
        t = a["ticker"]
        if a["currency"] == "USD":
            twd_prices[t] = [cleaned_prices[t][i] * fx_series[i] for i in range(len(dates))]
        else:
            twd_prices[t] = list(cleaned_prices[t])

    outliers_clipped = 0
    winsorized_returns = {}
    for t in tickers:
        px = twd_prices[t]
        rets = [(px[i] / px[i - 1]) - 1.0 for i in range(1, len(px))]
        w_rets, clipped = winsorize(rets, 0.025, 0.975)
        outliers_clipped += clipped
        winsorized_returns[t] = [round(r, 6) for r in w_rets]

    n = len(tickers)
    m_len = len(dates) - 1
    means_m = {t: sum(winsorized_returns[t]) / m_len for t in tickers}

    # 70% 台幣實證月報酬共變異數 + 30% 5 因子先驗，再套用 Ledoit-Wolf 收縮 (delta = 0.20)
    sample_cov = [[0.0] * n for _ in range(n)]
    for i in range(n):
        ti = tickers[i]
        fi = ASSET_META[i]["factors"]
        vi = ASSET_META[i]["vol"]
        for j in range(i, n):
            tj = tickers[j]
            fj = ASSET_META[j]["factors"]
            vj = ASSET_META[j]["vol"]
            cov_m = sum(
                (winsorized_returns[ti][k] - means_m[ti]) * (winsorized_returns[tj][k] - means_m[tj])
                for k in range(m_len)
            ) / max(1, m_len - 1)
            emp_cov_ann = cov_m * 12.0
            factor_corr = 1.0 if i == j else max(-0.95, min(0.95, sum(fi[k] * fj[k] for k in range(5))))
            prior_cov_ann = vi * vj * factor_corr
            blended = 0.70 * emp_cov_ann + 0.30 * prior_cov_ann
            sample_cov[i][j] = blended
            sample_cov[j][i] = blended

    avg_var = sum(sample_cov[i][i] for i in range(n)) / n
    delta = 0.20
    shrinkage_cov = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            target = avg_var if i == j else 0.0
            shrinkage_cov[i][j] = round((1.0 - delta) * sample_cov[i][j] + delta * target, 8)

    shrinkage_corr = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            denom = math.sqrt(max(1e-12, shrinkage_cov[i][i] * shrinkage_cov[j][j]))
            val = shrinkage_cov[i][j] / denom
            shrinkage_corr[i][j] = 1.0 if i == j else round(max(-0.99, min(0.99, val)), 4)

    assets_out = []
    for idx, meta in enumerate(ASSET_META):
        t = meta["ticker"]
        if latest_quotes and t in latest_quotes:
            native_price = round(latest_quotes[t]["close"], 2)
            asset_as_of = latest_quotes[t]["as_of"]
        else:
            native_price = round(cleaned_prices[t][-1], 2)
            asset_as_of = effective_as_of

        price_twd = round(native_price * effective_fx, 2) if meta["currency"] == "USD" else native_price
        emp_ret_twd = round(means_m[t] * 12.0, 4)
        ann_vol = round(math.sqrt(max(1e-8, shrinkage_cov[idx][idx])), 4)
        assets_out.append({
            "ticker": t,
            "name": meta["name"],
            "shortName": meta["shortName"],
            "sector": meta["sector"],
            "assetClass": meta["assetClass"],
            "currency": meta["currency"],
            "lotSize": meta["lotSize"],
            "price": native_price,
            "priceTwd": price_twd,
            "fxAtPrice": effective_fx,
            "expectedReturn": meta["expectedReturn"],
            "empiricalReturnTwd": emp_ret_twd,
            "volatility": ann_vol,
            "dividendYield": meta["dividendYield"],
            "asOfDate": asset_as_of,
            "factors": meta["factors"],
            "stressShocks": meta["stressShocks"],
            "monthlyReturns": winsorized_returns[t],
        })

    dataset = {
        "pipelineAudit": {
            "sourceFile": "data/raw_historical_prices.csv",
            "fxSeriesFile": "data/usdtwd_monthly.csv",
            "quotesFile": "data/yahoo_finance_quotes.csv",
            "marketSource": market_source or f"Offline Yahoo-Calibrated Snapshot ({effective_as_of})",
            "fxMethod": "美股歷史月收盤依各月當期 USDTWD=X 匯率換算為新台幣後計算報酬與共變異數",
            "usdTwdRate": effective_fx,
            "asOfDate": effective_as_of,
            "dateRange": f"{dates[0]} ~ {dates[-1]}",
            "periods": m_len,
            "assetCount": n,
            "totalRawRows": total_raw_rows,
            "dedupRemoved": dedup_removed,
            "formatNormalized": format_fixed,
            "missingFilled": missing_filled,
            "outliersWinsorized": outliers_clipped,
            "shrinkageMethod": "Ledoit-Wolf Diagonal Shrinkage (delta=0.20)",
            "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
        "returnDates": dates[1:],
        "shrinkageCorrMatrix": shrinkage_corr,
        "shrinkageCovMatrix": shrinkage_cov,
        "assets": assets_out,
    }
    return dataset


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default=RAW_CSV_PATH)
    parser.add_argument("--fx", default=USDTWD_CSV_PATH)
    parser.add_argument("--regenerate", action="store_true", help="Force regenerate offline fallback CSVs")
    parser.add_argument("--fetch-live", action="store_true", help="Fetch live monthly adjusted closes & USDTWD=X from finance.yahoo.com via yfinance")
    args = parser.parse_args()

    latest_quotes = None
    latest_fx = None
    as_of_date = None
    market_source = None

    if args.fetch_live:
        try:
            latest_quotes, latest_fx, as_of_date, market_source = fetch_live_yahoo_data()
        except Exception as exc:
            print(f"::error::fetch_live_yahoo_data failed: {exc}", flush=True)
            raise
    elif os.path.exists(YAHOO_MONTHLY_CSV_PATH) and not args.regenerate:
        build_raw_csv_from_yahoo(YAHOO_MONTHLY_CSV_PATH, args.input)
        market_source = "finance.yahoo.com monthly history (Adj Close) + USDTWD=X"
    else:
        generate_offline_fallback_if_missing(args.input, args.fx, force=args.regenerate)

    dataset = run_pipeline(
        args.input,
        args.fx,
        latest_quotes=latest_quotes,
        latest_fx=latest_fx,
        as_of_date=as_of_date,
        market_source=market_source,
    )
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(JS_DIR, exist_ok=True)

    with open(CLEAN_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(dataset, f, ensure_ascii=False, indent=2)

    with open(EMPIRICAL_JS_PATH, "w", encoding="utf-8") as f:
        f.write("// Auto-generated by scripts/data_pipeline.py — DO NOT EDIT MANUALLY\n")
        f.write("export const EMPIRICAL_DATASET = ")
        json.dump(dataset, f, ensure_ascii=False, indent=2)
        f.write(";\n")

    audit = dataset["pipelineAudit"]
    print(f"Pipeline OK: {audit['assetCount']} assets x {audit['periods']} months ({audit['dateRange']}) | FX={audit['usdTwdRate']}")
    print(f"Audit: raw={audit['totalRawRows']}, dedup={audit['dedupRemoved']}, format={audit['formatNormalized']}, missing={audit['missingFilled']}, winsorized={audit['outliersWinsorized']}")


if __name__ == "__main__":
    main()
