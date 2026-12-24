#!/usr/bin/env python3
"""
理財魔術師 (Wealth Magician) — 市場資料管道與無監督機器學習分群引擎
支援從本地 Yahoo Finance CSV 或線上 (`yfinance --fetch-live`) 讀取真實月資料與 TWD=X 歷史匯率，執行：
1. 去重與格式清理 (Deduplication & Format Parsing)
2. 跨市場缺值對數線性插值 (Log-Linear Interpolation)
3. 歷史匯率換算 (USD 資產依各月當期 TWD=X 匯率換算為 TWD)
4. 極端值縮尾處理 (Winsorization at 2.5% / 97.5% quantiles)
5. Ledoit-Wolf 共變異數收縮估計 (Shrinkage Covariance, delta = 0.20)
6. 無監督階層式分群 (Agglomerative Hierarchical Clustering + Silhouette Score 最佳分群數選擇)
"""

import argparse
import csv
import json
import math
import os
import time
from collections import Counter, defaultdict
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
JS_DIR = os.path.join(BASE_DIR, "js")
YAHOO_MONTHLY_CSV_PATH = os.path.join(DATA_DIR, "yahoo_monthly_prices.csv")
USDTWD_CSV_PATH = os.path.join(DATA_DIR, "usdtwd_monthly.csv")
QUOTES_CSV_PATH = os.path.join(DATA_DIR, "yahoo_finance_quotes.csv")
EMPIRICAL_JS_PATH = os.path.join(JS_DIR, "empirical-dataset.js")

ASSET_META = [
    {"ticker": "2330.TW", "name": "台積電", "shortName": "台積電", "sector": "半導體", "assetClass": "台股", "currency": "TWD", "lotSize": 1000, "expectedReturn": 0.248, "vol": 0.295, "dividendYield": 0.0180, "factors": [0.58, 0.65, 0.30, -0.08, 0.04], "stressShocks": {"crisis2008": -0.44, "covid2020": -0.25, "rateHike2022": -0.34}},
    {"ticker": "NVDA", "name": "輝達 NVIDIA", "shortName": "輝達", "sector": "半導體", "assetClass": "美股", "currency": "USD", "lotSize": 1, "expectedReturn": 0.316, "vol": 0.485, "dividendYield": 0.0003, "factors": [0.60, 0.70, 0.05, -0.10, 0.03], "stressShocks": {"crisis2008": -0.62, "covid2020": -0.32, "rateHike2022": -0.50}},
    {"ticker": "0056.TW", "name": "元大高股息", "shortName": "元大高股息", "sector": "高股息綜合", "assetClass": "台股ETF", "currency": "TWD", "lotSize": 1000, "expectedReturn": 0.125, "vol": 0.185, "dividendYield": 0.1114, "factors": [0.42, 0.12, 0.68, -0.05, 0.05], "stressShocks": {"crisis2008": -0.36, "covid2020": -0.22, "rateHike2022": -0.16}},
    {"ticker": "00878.TW", "name": "國泰永續高股息", "shortName": "國泰高股息", "sector": "高股息綜合", "assetClass": "台股ETF", "currency": "TWD", "lotSize": 1000, "expectedReturn": 0.128, "vol": 0.172, "dividendYield": 0.1217, "factors": [0.40, 0.14, 0.66, -0.04, 0.06], "stressShocks": {"crisis2008": -0.34, "covid2020": -0.20, "rateHike2022": -0.14}},
    {"ticker": "0050.TW", "name": "元大台灣50", "shortName": "台灣50", "sector": "台股大盤", "assetClass": "台股ETF", "currency": "TWD", "lotSize": 1000, "expectedReturn": 0.168, "vol": 0.234, "dividendYield": 0.0184, "factors": [0.55, 0.40, 0.58, -0.06, 0.04], "stressShocks": {"crisis2008": -0.45, "covid2020": -0.26, "rateHike2022": -0.26}},
    {"ticker": "SPY", "name": "S&P 500 指數 ETF", "shortName": "S&P 500", "sector": "美股大盤", "assetClass": "美股ETF", "currency": "USD", "lotSize": 1, "expectedReturn": 0.115, "vol": 0.172, "dividendYield": 0.0109, "factors": [0.84, 0.28, 0.06, -0.12, 0.05], "stressShocks": {"crisis2008": -0.50, "covid2020": -0.34, "rateHike2022": -0.25}},
    {"ticker": "QQQ", "name": "那斯達克100 ETF", "shortName": "那斯達克100", "sector": "科技股", "assetClass": "美股ETF", "currency": "USD", "lotSize": 1, "expectedReturn": 0.156, "vol": 0.238, "dividendYield": 0.0052, "factors": [0.74, 0.55, 0.04, -0.14, 0.04], "stressShocks": {"crisis2008": -0.52, "covid2020": -0.29, "rateHike2022": -0.33}},
    {"ticker": "AAPL", "name": "蘋果 Apple", "shortName": "蘋果", "sector": "科技股", "assetClass": "美股", "currency": "USD", "lotSize": 1, "expectedReturn": 0.165, "vol": 0.258, "dividendYield": 0.0031, "factors": [0.68, 0.50, 0.04, -0.10, 0.05], "stressShocks": {"crisis2008": -0.54, "covid2020": -0.31, "rateHike2022": -0.28}},
    {"ticker": "MSFT", "name": "微軟 Microsoft", "shortName": "微軟", "sector": "科技股", "assetClass": "美股", "currency": "USD", "lotSize": 1, "expectedReturn": 0.166, "vol": 0.245, "dividendYield": 0.0081, "factors": [0.70, 0.52, 0.04, -0.11, 0.04], "stressShocks": {"crisis2008": -0.45, "covid2020": -0.28, "rateHike2022": -0.29}},
    {"ticker": "2454.TW", "name": "聯發科", "shortName": "聯發科", "sector": "半導體", "assetClass": "台股", "currency": "TWD", "lotSize": 1000, "expectedReturn": 0.225, "vol": 0.355, "dividendYield": 0.0260, "factors": [0.52, 0.60, 0.34, -0.07, 0.03], "stressShocks": {"crisis2008": -0.52, "covid2020": -0.29, "rateHike2022": -0.40}},
    {"ticker": "2881.TW", "name": "富邦金", "shortName": "富邦金", "sector": "金融", "assetClass": "台股", "currency": "TWD", "lotSize": 1000, "expectedReturn": 0.122, "vol": 0.205, "dividendYield": 0.0385, "factors": [0.46, 0.06, 0.64, -0.02, 0.04], "stressShocks": {"crisis2008": -0.56, "covid2020": -0.26, "rateHike2022": -0.22}},
    {"ticker": "TLT", "name": "美國20年公債 ETF", "shortName": "美債20年", "sector": "政府公債", "assetClass": "債券ETF", "currency": "USD", "lotSize": 1, "expectedReturn": 0.0488, "vol": 0.152, "dividendYield": 0.0488, "factors": [-0.24, -0.10, -0.05, 0.86, 0.16], "stressShocks": {"crisis2008": 0.22, "covid2020": 0.16, "rateHike2022": -0.31}},
    {"ticker": "IEF", "name": "美國7-10年公債 ETF", "shortName": "美債7-10年", "sector": "政府公債", "assetClass": "債券ETF", "currency": "USD", "lotSize": 1, "expectedReturn": 0.0414, "vol": 0.078, "dividendYield": 0.0414, "factors": [-0.26, -0.10, -0.05, 0.84, 0.15], "stressShocks": {"crisis2008": 0.15, "covid2020": 0.10, "rateHike2022": -0.15}},
    {"ticker": "00679B.TW", "yahooTicker": "00679B.TWO", "name": "元大美債20年", "shortName": "元大美債", "sector": "政府公債", "assetClass": "債券ETF", "currency": "TWD", "lotSize": 1000, "expectedReturn": 0.0426, "vol": 0.132, "dividendYield": 0.0426, "factors": [-0.22, -0.09, -0.04, 0.85, 0.15], "stressShocks": {"crisis2008": 0.20, "covid2020": 0.14, "rateHike2022": -0.27}},
    {"ticker": "GLD", "name": "黃金現貨 ETF", "shortName": "黃金 ETF", "sector": "貴金屬避險", "assetClass": "商品ETF", "currency": "USD", "lotSize": 1, "expectedReturn": 0.119, "vol": 0.162, "dividendYield": 0.0000, "factors": [0.06, 0.02, 0.04, 0.22, 0.88], "stressShocks": {"crisis2008": 0.08, "covid2020": 0.12, "rateHike2022": -0.03}},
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
    """透過 yfinance 從 finance.yahoo.com 下載 15 檔標的 + TWD=X 歷史月資料與最新報價"""
    try:
        import yfinance as yf
    except ImportError as exc:
        raise RuntimeError("yfinance 未安裝，請先執行 `pip install yfinance`") from exc

    os.makedirs(DATA_DIR, exist_ok=True)
    fx_sym, fx_monthly, latest_fx, fx_as_of = _fetch_ticker_history(yf, ["TWD=X", "USDTWD=X"])
    latest_fx = round(latest_fx, 4)

    fx_dates = sorted(fx_monthly.keys())
    with open(USDTWD_CSV_PATH, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "usd_twd"])
        for d in fx_dates:
            w.writerow([d, f"{fx_monthly[d][0]:.4f}"])

    yahoo_rows = []
    quotes_rows = []
    for a in ASSET_META:
        t = a["ticker"]
        candidates = [a["yahooTicker"], t] if "yahooTicker" in a and a["yahooTicker"] != t else [t]
        used_sym, mo_series, latest_close, as_of_str = _fetch_ticker_history(yf, candidates)
        latest_close = round(latest_close, 2)
        close_twd = round(latest_close * latest_fx, 2) if a["currency"] == "USD" else latest_close

        quotes_rows.append([
            t, a["name"], a["currency"], f"{latest_close:.2f}",
            f"{latest_fx:.4f}", f"{close_twd:.2f}", as_of_str,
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

    return f"finance.yahoo.com monthly history (Adj Close) + {fx_sym}"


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
    """對中間缺值進行對數線性插值，首尾缺值則採最近鄰邊界填補"""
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
        i0, i1 = valid_indices[k], valid_indices[k + 1]
        if i1 - i0 <= 1:
            continue
        lp0, lp1 = math.log(series[i0]), math.log(series[i1])
        span = i1 - i0
        for i in range(i0 + 1, i1):
            series[i] = math.exp(lp0 + ((i - i0) / span) * (lp1 - lp0))
            filled += 1
    return series, filled


def load_fx_series(fx_csv_path, target_dates):
    fx_map = {}
    with open(fx_csv_path, "r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = (r.get("date") or "").strip()
            v = parse_clean_price(r.get("usd_twd"))
            if d and v is not None:
                fx_map[d] = v
    raw_fx = [fx_map.get(d) for d in target_dates]
    fx_series, _ = interpolate_log_linear(raw_fx)
    return [round(v, 4) for v in fx_series]


def load_latest_quotes(quotes_csv_path):
    quotes = {}
    latest_fx = None
    latest_as_of = None
    if not os.path.exists(quotes_csv_path):
        return quotes, latest_fx, latest_as_of
    with open(quotes_csv_path, "r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            t = (r.get("ticker") or "").strip()
            c = parse_clean_price(r.get("close"))
            fx = parse_clean_price(r.get("usd_twd_at_close"))
            as_of = (r.get("as_of_date") or "").strip()
            if t and c is not None:
                quotes[t] = {"close": c, "as_of": as_of}
            if fx is not None:
                latest_fx = fx
            if as_of and (latest_as_of is None or as_of > latest_as_of):
                latest_as_of = as_of
    return quotes, latest_fx, latest_as_of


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


def _label_cluster(members):
    """依據群內成員之資產類別與產業自動生成顧客易懂的群組名稱"""
    classes = Counter(m["assetClass"] for m in members)
    sectors = Counter(m["sector"] for m in members)
    n = len(members)
    if classes.get("債券ETF", 0) > n / 2:
        return "公債利率連動群"
    if classes.get("商品ETF", 0) > n / 2:
        return "貴金屬避險群"
    has_tw = any(m["assetClass"] in ("台股", "台股ETF") for m in members)
    has_us = any(m["assetClass"] in ("美股", "美股ETF") for m in members)
    if has_tw and has_us:
        return "跨市場科技／成長連動群"
    if sectors.get("高股息綜合", 0) + sectors.get("金融", 0) > n / 2:
        return "台股配息／金融連動群"
    if has_us:
        return "美股核心成長群"
    return "台股核心連動群"


def run_hierarchical_clustering(assets_meta, corr_matrix, k_candidates=(3, 4, 5)):
    """
    無監督凝聚型階層式分群 (Agglomerative Hierarchical Clustering, Average Linkage)
    距離定義：d_ij = sqrt((1 - r_ij) / 2)，並以輪廓係數 (Silhouette Score) 自動挑選最佳分群數 k
    """
    n = len(assets_meta)
    dist = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i != j:
                dist[i][j] = math.sqrt(max(0.0, 0.5 * (1.0 - corr_matrix[i][j])))

    clusters = [[i] for i in range(n)]
    partitions = {}

    while len(clusters) > 1:
        k_cur = len(clusters)
        if k_cur in k_candidates:
            partitions[k_cur] = [list(c) for c in clusters]

        best_pair = (0, 1)
        best_d = float("inf")
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                ci, cj = clusters[i], clusters[j]
                avg_d = sum(dist[a][b] for a in ci for b in cj) / (len(ci) * len(cj))
                if avg_d < best_d:
                    best_d = avg_d
                    best_pair = (i, j)

        i_m, j_m = best_pair
        merged = clusters[i_m] + clusters[j_m]
        clusters = [c for idx, c in enumerate(clusters) if idx not in (i_m, j_m)]
        clusters.append(merged)

    best_k = None
    best_sil = -1.0
    for k, part in sorted(partitions.items()):
        sil_scores = []
        for c_idx, c_members in enumerate(part):
            for i in c_members:
                if len(c_members) == 1:
                    sil_scores.append(0.0)
                    continue
                a_i = sum(dist[i][j] for j in c_members if j != i) / (len(c_members) - 1)
                b_i = min(
                    sum(dist[i][j] for j in other) / len(other)
                    for o_idx, other in enumerate(part)
                    if o_idx != c_idx
                )
                denom = max(a_i, b_i)
                sil_scores.append((b_i - a_i) / denom if denom > 1e-12 else 0.0)
        mean_sil = sum(sil_scores) / len(sil_scores)
        if mean_sil > best_sil:
            best_sil = mean_sil
            best_k = k

    winning_part = partitions[best_k]
    winning_part.sort(key=lambda c: (-len(c), min(c)))

    raw_labels = [_label_cluster([assets_meta[i] for i in c]) for c in winning_part]
    label_counts = Counter(raw_labels)
    seen_labels = defaultdict(int)
    suffixes = [" A", " B", " C", " D"]

    cluster_info = []
    ticker_to_cluster = {}
    for cid, c_members in enumerate(winning_part):
        base_lbl = raw_labels[cid]
        if label_counts[base_lbl] > 1:
            lbl = f"{base_lbl}{suffixes[seen_labels[base_lbl]]}"
            seen_labels[base_lbl] += 1
        else:
            lbl = base_lbl

        if len(c_members) >= 2:
            pairs = [corr_matrix[a][b] for idx_a, a in enumerate(c_members) for b in c_members[idx_a + 1:]]
            avg_corr = round(sum(pairs) / len(pairs), 4)
        else:
            avg_corr = 1.0

        tickers_in_c = [assets_meta[i]["ticker"] for i in c_members]
        cluster_info.append({
            "id": cid,
            "label": lbl,
            "avgIntraCorr": avg_corr,
            "tickers": tickers_in_c,
        })
        for t in tickers_in_c:
            ticker_to_cluster[t] = (cid, lbl)

    ai_summary = {
        "algorithm": "Agglomerative Hierarchical Clustering (Average Linkage, Correlation Distance)",
        "optimalK": best_k,
        "silhouetteScore": round(best_sil, 4),
        "clusters": cluster_info,
    }
    return ai_summary, ticker_to_cluster


def run_pipeline(yahoo_csv_path, fx_csv_path, quotes_csv_path, market_source=None):
    seen = set()
    dedup_removed = 0
    format_fixed = 0
    missing_filled = 0
    grid = defaultdict(dict)
    dates_set = set()
    total_raw_rows = 0

    with open(yahoo_csv_path, "r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            total_raw_rows += 1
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
    latest_quotes, quotes_fx, quotes_as_of = load_latest_quotes(quotes_csv_path)
    effective_fx = round(quotes_fx if quotes_fx is not None else fx_series[-1], 4)
    effective_as_of = quotes_as_of or dates[-1]

    cleaned_prices = {}
    for t in tickers:
        series, filled = interpolate_log_linear([grid[t].get(d) for d in dates])
        missing_filled += filled
        cleaned_prices[t] = series

    # 歷史匯率換算：USD 資產依各月當期 TWD=X 換算為 TWD 後計算報酬與共變異數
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

    sample_cov = [[0.0] * n for _ in range(n)]
    for i in range(n):
        ti, fi, vi = tickers[i], ASSET_META[i]["factors"], ASSET_META[i]["vol"]
        for j in range(i, n):
            tj, fj, vj = tickers[j], ASSET_META[j]["factors"], ASSET_META[j]["vol"]
            cov_m = sum(
                (winsorized_returns[ti][k] - means_m[ti]) * (winsorized_returns[tj][k] - means_m[tj])
                for k in range(m_len)
            ) / max(1, m_len - 1)
            emp_cov_ann = cov_m * 12.0
            factor_corr = 1.0 if i == j else max(-0.95, min(0.95, sum(fi[k] * fj[k] for k in range(5))))
            blended = 0.70 * emp_cov_ann + 0.30 * (vi * vj * factor_corr)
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

    ai_clustering, ticker_to_cluster = run_hierarchical_clustering(ASSET_META, shrinkage_corr)

    assets_out = []
    for idx, meta in enumerate(ASSET_META):
        t = meta["ticker"]
        native_price = round(latest_quotes[t]["close"], 2) if t in latest_quotes else round(cleaned_prices[t][-1], 2)
        asset_as_of = latest_quotes[t]["as_of"] if t in latest_quotes and latest_quotes[t]["as_of"] else effective_as_of
        price_twd = round(native_price * effective_fx, 2) if meta["currency"] == "USD" else native_price
        cid, clbl = ticker_to_cluster[t]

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
            "empiricalReturnTwd": round(means_m[t] * 12.0, 4),
            "volatility": round(math.sqrt(max(1e-8, shrinkage_cov[idx][idx])), 4),
            "dividendYield": meta["dividendYield"],
            "asOfDate": asset_as_of,
            "clusterId": cid,
            "clusterLabel": clbl,
            "factors": meta["factors"],
            "stressShocks": meta["stressShocks"],
            "monthlyReturns": winsorized_returns[t],
        })

    return {
        "pipelineAudit": {
            "sourceFile": "data/yahoo_monthly_prices.csv",
            "fxSeriesFile": "data/usdtwd_monthly.csv",
            "quotesFile": "data/yahoo_finance_quotes.csv",
            "marketSource": market_source or "finance.yahoo.com monthly history (Adj Close) + TWD=X",
            "fxMethod": "美股歷史月收盤依各月當期 TWD=X 匯率換算為新台幣後計算報酬與共變異數",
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
        "aiClustering": ai_clustering,
        "returnDates": dates[1:],
        "shrinkageCorrMatrix": shrinkage_corr,
        "shrinkageCovMatrix": shrinkage_cov,
        "assets": assets_out,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--yahoo-csv", default=YAHOO_MONTHLY_CSV_PATH)
    parser.add_argument("--fx", default=USDTWD_CSV_PATH)
    parser.add_argument("--quotes", default=QUOTES_CSV_PATH)
    parser.add_argument("--fetch-live", action="store_true", help="Fetch live monthly adjusted closes & TWD=X from finance.yahoo.com via yfinance")
    args = parser.parse_args()

    market_source = None
    if args.fetch_live:
        try:
            market_source = fetch_live_yahoo_data()
        except Exception as exc:
            print(f"::error::fetch_live_yahoo_data failed: {exc}", flush=True)
            raise

    dataset = run_pipeline(args.yahoo_csv, args.fx, args.quotes, market_source=market_source)
    os.makedirs(JS_DIR, exist_ok=True)
    with open(EMPIRICAL_JS_PATH, "w", encoding="utf-8") as f:
        f.write("// Auto-generated by scripts/data_pipeline.py — DO NOT EDIT MANUALLY\n")
        f.write("export const EMPIRICAL_DATASET = ")
        json.dump(dataset, f, ensure_ascii=False, indent=2)
        f.write(";\n")

    audit = dataset["pipelineAudit"]
    ai = dataset["aiClustering"]
    print(f"Pipeline OK: {audit['assetCount']} assets x {audit['periods']} months ({audit['dateRange']}) | FX={audit['usdTwdRate']}")
    print(f"AI Clustering: k={ai['optimalK']}, silhouette={ai['silhouetteScore']}")
    for c in ai["clusters"]:
        print(f"  Cluster {c['id']} ({c['label']}, avgCorr={c['avgIntraCorr']}): {', '.join(c['tickers'])}")


if __name__ == "__main__":
    main()
