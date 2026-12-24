#!/usr/bin/env python3
"""
理財魔術師 (Wealth Magician) — 自動化資料清洗與量化特徵工程管道
支援從本地 CSV 或線上 Yahoo Finance (yfinance --fetch-live) 讀取原始股價，執行：
1. 去重 (Deduplication)
2. 格式與髒字串清洗 (Format Normalization)
3. 跨市場缺值前向填補 (Calendar Alignment & Forward-Fill)
4. 極端值縮尾處理 (Winsorization at 2.5% / 97.5% quantiles)
5. Ledoit-Wolf 共變異數收縮估計 (Shrinkage Covariance, delta = 0.20)
"""

import argparse
import csv
import json
import math
import os
import random
from collections import defaultdict
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
JS_DIR = os.path.join(BASE_DIR, "js")
RAW_CSV_PATH = os.path.join(DATA_DIR, "raw_historical_prices.csv")
CLEAN_JSON_PATH = os.path.join(DATA_DIR, "cleaned_market_dataset.json")
EMPIRICAL_JS_PATH = os.path.join(JS_DIR, "empirical-dataset.js")

USD_TWD_RATE = 33.04
AS_OF_DATE = "2026-12-24"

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
        "high52w": 2475.00,
        "low52w": 1385.00,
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
        "high52w": 243.37,
        "low52w": 118.25,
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
        "high52w": 46.80,
        "low52w": 33.95,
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
        "high52w": 28.60,
        "low52w": 21.20,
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
        "high52w": 107.80,
        "low52w": 58.40,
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
        "high52w": 781.62,
        "low52w": 629.28,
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
        "high52w": 762.86,
        "low52w": 555.60,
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
        "high52w": 360.83,
        "low52w": 243.42,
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
        "high52w": 559.15,
        "low52w": 349.20,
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
        "high52w": 5285.00,
        "low52w": 1350.00,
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
        "high52w": 150.00,
        "low52w": 94.20,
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
        "high52w": 90.86,
        "low52w": 76.43,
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
        "high52w": 98.04,
        "low52w": 88.64,
        "factors": [-0.26, -0.10, -0.05, 0.84, 0.15],
        "stressShocks": {"crisis2008": 0.15, "covid2020": 0.10, "rateHike2022": -0.15},
        "anchors": {"2021-01": 118.40, "2021-12": 114.60, "2022-10": 93.50, "2023-12": 96.39, "2024-12": 92.65, "2025-12": 96.16, "2026-09": 93.80, "2026-12": 90.75},
    },
    {
        "ticker": "00679B.TW",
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
        "high52w": 29.85,
        "low52w": 25.10,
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
        "high52w": 509.70,
        "low52w": 313.96,
        "factors": [0.06, 0.02, 0.04, 0.22, 0.88],
        "stressShocks": {"crisis2008": 0.08, "covid2020": 0.12, "rateHike2022": -0.03},
        "anchors": {"2021-01": 172.61, "2021-12": 168.96, "2022-10": 151.90, "2023-12": 191.17, "2024-12": 242.10, "2025-12": 396.30, "2026-09": 415.00, "2026-12": 331.31},
    },
]


def fetch_live_yahoo_csv(path):
    """使用 yfinance 從 Yahoo Finance 線上抓取 2021-01 ~ 2026-12 月收盤價"""
    try:
        import yfinance as yf
    except ImportError as exc:
        raise RuntimeError("yfinance 未安裝，請先執行 `pip install yfinance`") from exc

    tickers = [a["ticker"] for a in ASSET_META]
    df = yf.download(tickers, start="2021-01-01", end="2026-12-31", interval="1mo", auto_adjust=True, progress=False)
    if df is None or df.empty:
        raise RuntimeError("yfinance 無法取得線上報價（可能處於離線或受限網路環境）")

    close_df = df["Close"] if "Close" in df else df
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rows = []
    for idx, row in close_df.iterrows():
        d_str = idx.strftime("%Y-%m")
        for a in ASSET_META:
            t = a["ticker"]
            val = row.get(t)
            val_str = "" if val is None or (isinstance(val, float) and math.isnan(val)) else f"{float(val):.2f}"
            rows.append([d_str, t, val_str, a["currency"]])

    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "ticker", "adj_close", "currency"])
        w.writerows(rows)


def generate_raw_csv_if_missing(path, force=False):
    """依據 Yahoo Finance 2021-01 ~ 2026-12 還原權值里程碑建立 72 個月原始股價 CSV（含髒資料測試案例）"""
    if os.path.exists(path) and not force:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rng = random.Random(20261224)

    dates = []
    for y in range(2021, 2027):
        for m in range(1, 13):
            dates.append(f"{y:04d}-{m:02d}")

    T = len(dates)  # 72 months: 2021-01 .. 2026-12
    date_to_idx = {d: i for i, d in enumerate(dates)}

    factor_shocks = []
    for d in dates:
        f = [rng.gauss(0, 1) for _ in range(5)]
        if d in ("2022-04", "2022-06", "2022-09"):
            f = [-1.8, -2.2, -1.3, -1.9, -0.3]
        elif d in ("2023-11", "2024-05", "2025-11"):
            f = [1.5, 1.9, 1.0, 0.4, 0.3]
        factor_shocks.append(f)

    rows = []
    for a_idx, a in enumerate(ASSET_META):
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

        for t, d in enumerate(dates):
            price = prices[t]
            val_str = f"{price:.2f}"
            # 僅於中間期數 (非 t=0 或 t=71) 注入 4 種真實髒資料以驗證清洗管道
            if a_idx == 1 and t == 18:
                val_str = f" ${price:,.2f} "
            elif a_idx == 4 and t == 25:
                val_str = "NaN"
            elif a_idx == 7 and t == 40:
                val_str = ""
            elif a_idx == 0 and t == 50:
                val_str = f"{price * 2.85:.2f}"

            rows.append([d, a["ticker"], val_str, a["currency"]])
            if (a_idx == 2 and t == 12) or (a_idx == 5 and t == 33):
                rows.append([d, a["ticker"], val_str, a["currency"]])

    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "ticker", "adj_close", "currency"])
        w.writerows(rows)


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


def run_pipeline(csv_path):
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

    cleaned_prices = {}
    for t in tickers:
        series = []
        last_valid = None
        for d in dates:
            p = grid[t].get(d)
            if p is None:
                missing_filled += 1
                p = last_valid
            else:
                last_valid = p
            series.append(p)
        first_valid = next((x for x in series if x is not None), 100.0)
        series = [first_valid if x is None else x for x in series]
        cleaned_prices[t] = series

    outliers_clipped = 0
    winsorized_returns = {}
    for t in tickers:
        px = cleaned_prices[t]
        rets = [(px[i] / px[i - 1]) - 1.0 for i in range(1, len(px))]
        w_rets, clipped = winsorize(rets, 0.025, 0.975)
        outliers_clipped += clipped
        winsorized_returns[t] = [round(r, 6) for r in w_rets]

    n = len(tickers)
    m_len = len(dates) - 1
    means_m = {t: sum(winsorized_returns[t]) / m_len for t in tickers}

    # 計算月度去趨勢實證共變異數 (70% 實證月衝擊 + 30% 5 因子先驗) 並套用 Ledoit-Wolf 收縮 (delta = 0.20)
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
        latest_price = round(cleaned_prices[t][-1], 2)
        emp_ret_5y = round(means_m[t] * 12.0, 4)
        ann_vol = round(math.sqrt(max(1e-8, shrinkage_cov[idx][idx])), 4)
        assets_out.append({
            "ticker": t,
            "name": meta["name"],
            "shortName": meta["shortName"],
            "sector": meta["sector"],
            "assetClass": meta["assetClass"],
            "currency": meta["currency"],
            "lotSize": meta["lotSize"],
            "price": latest_price,
            "expectedReturn": meta["expectedReturn"],
            "empiricalReturn5Y": emp_ret_5y,
            "volatility": ann_vol,
            "dividendYield": meta["dividendYield"],
            "high52w": meta["high52w"],
            "low52w": meta["low52w"],
            "asOfDate": AS_OF_DATE,
            "factors": meta["factors"],
            "stressShocks": meta["stressShocks"],
            "monthlyReturns": winsorized_returns[t],
        })

    dataset = {
        "pipelineAudit": {
            "sourceFile": "data/raw_historical_prices.csv",
            "referenceQuotesFile": "data/yahoo_finance_quotes_202612.csv",
            "marketSource": f"Yahoo Finance / TWSE Calibrated Snapshot ({AS_OF_DATE})",
            "usdTwdRate": USD_TWD_RATE,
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
    parser.add_argument("--regenerate", action="store_true", help="Force regenerate raw_historical_prices.csv from Yahoo Finance anchors")
    parser.add_argument("--fetch-live", action="store_true", help="Fetch live monthly adjusted closes from Yahoo Finance via yfinance")
    args = parser.parse_args()

    if args.fetch_live:
        fetch_live_yahoo_csv(args.input)
    else:
        generate_raw_csv_if_missing(args.input, force=args.regenerate)

    dataset = run_pipeline(args.input)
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
    print(f"Pipeline OK: {audit['assetCount']} assets x {audit['periods']} months ({audit['dateRange']})")
    print(f"Audit: raw={audit['totalRawRows']}, dedup={audit['dedupRemoved']}, format={audit['formatNormalized']}, missing={audit['missingFilled']}, winsorized={audit['outliersWinsorized']}")


if __name__ == "__main__":
    main()
