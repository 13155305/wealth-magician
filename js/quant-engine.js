import {
  DEFAULT_RISK_FREE_RATE,
  SHRINKAGE_CORR_MATRIX,
  SHRINKAGE_COV_MATRIX,
  TICKER_INDEX,
} from './assets-data.js';

/**
 * 將任意非負權重正規化為總和 1
 */
export function normalizeWeights(rawWeights) {
  if (!rawWeights || rawWeights.length === 0) return [];
  const cleaned = rawWeights.map((w) => Math.max(0, Number.isFinite(Number(w)) ? Number(w) : 0));
  const sum = cleaned.reduce((acc, v) => acc + v, 0);
  if (sum <= 1e-12) {
    const eq = 1 / cleaned.length;
    return cleaned.map(() => eq);
  }
  return cleaned.map((v) => v / sum);
}

/**
 * 建立 n x n 相關係數矩陣：優先採用 Python 管道產出之 Ledoit-Wolf 收縮實證矩陣，
 * 若為自訂未收錄標的則以 5 因子模型補齊。
 */
export function buildCorrelationMatrix(assets) {
  const n = assets.length;
  const matrix = Array.from({ length: n }, () => Array(n).fill(0));
  for (let i = 0; i < n; i++) {
    matrix[i][i] = 1;
    const idxI = TICKER_INDEX[assets[i].ticker];
    for (let j = i + 1; j < n; j++) {
      const idxJ = TICKER_INDEX[assets[j].ticker];
      let val;
      if (idxI !== undefined && idxJ !== undefined && SHRINKAGE_CORR_MATRIX[idxI]?.[idxJ] !== undefined) {
        val = SHRINKAGE_CORR_MATRIX[idxI][idxJ];
      } else {
        const fi = assets[i].factors || [0, 0, 0, 0, 0];
        const fj = assets[j].factors || [0, 0, 0, 0, 0];
        let dot = 0;
        for (let k = 0; k < fi.length; k++) dot += fi[k] * fj[k];
        val = Math.max(-0.95, Math.min(0.95, dot));
      }
      matrix[i][j] = val;
      matrix[j][i] = val;
    }
  }
  return matrix;
}

/**
 * 建立共變異數矩陣：優先使用 Ledoit-Wolf Shrinkage 共變異數矩陣
 */
export function buildCovarianceMatrix(assets, corrMatrix) {
  const n = assets.length;
  const cov = Array.from({ length: n }, () => Array(n).fill(0));
  for (let i = 0; i < n; i++) {
    const idxI = TICKER_INDEX[assets[i].ticker];
    for (let j = 0; j < n; j++) {
      const idxJ = TICKER_INDEX[assets[j].ticker];
      if (idxI !== undefined && idxJ !== undefined && SHRINKAGE_COV_MATRIX[idxI]?.[idxJ] !== undefined) {
        cov[i][j] = SHRINKAGE_COV_MATRIX[idxI][idxJ];
      } else {
        cov[i][j] = assets[i].volatility * assets[j].volatility * corrMatrix[i][j];
      }
    }
  }
  return cov;
}

/**
 * 依據 71 個月實證清洗報酬序列計算真實歷史淨值走勢、Sortino、MDD、Calmar
 */
export function computeEmpiricalBacktest(assets, rawWeights, riskFreeRate = DEFAULT_RISK_FREE_RATE) {
  const weights = normalizeWeights(rawWeights);
  const lengths = assets.map((a) => (a.monthlyReturns ? a.monthlyReturns.length : 0)).filter((x) => x > 0);
  const T = lengths.length === assets.length && lengths.length > 0 ? Math.min(...lengths) : 0;

  if (T === 0) {
    return { navSeries: [100], monthlyReturns: [], maxDrawdown: 0, sortinoRatio: 0, calmarRatio: 0, annualizedReturn: 0 };
  }

  const monthlyReturns = [];
  const navSeries = [100];
  let nav = 100;
  let peak = 100;
  let maxDrawdown = 0;

  for (let t = 0; t < T; t++) {
    let r = 0;
    for (let i = 0; i < assets.length; i++) {
      r += weights[i] * assets[i].monthlyReturns[t];
    }
    monthlyReturns.push(r);
    nav *= 1 + r;
    navSeries.push(nav);
    if (nav > peak) peak = nav;
    const dd = (nav - peak) / peak;
    if (dd < maxDrawdown) maxDrawdown = dd;
  }

  const meanM = monthlyReturns.reduce((s, x) => s + x, 0) / T;
  const annualizedReturn = meanM * 12;
  const rfM = riskFreeRate / 12;
  const downsideSq = monthlyReturns.reduce((s, r) => s + (r < rfM ? (r - rfM) ** 2 : 0), 0) / T;
  const downsideDevAnn = Math.sqrt(downsideSq * 12);
  const sortinoRatio = downsideDevAnn > 1e-9 ? (annualizedReturn - riskFreeRate) / downsideDevAnn : 0;
  const calmarRatio = Math.abs(maxDrawdown) > 1e-9 ? annualizedReturn / Math.abs(maxDrawdown) : 0;

  return {
    navSeries,
    monthlyReturns,
    maxDrawdown,
    sortinoRatio,
    calmarRatio,
    annualizedReturn,
  };
}

/**
 * 計算投資組合核心量化指標
 */
export function computePortfolioMetrics(assets, rawWeights, riskFreeRate = DEFAULT_RISK_FREE_RATE) {
  const n = assets.length;
  if (n === 0) {
    return {
      weights: [],
      expectedReturn: 0,
      volatility: 0,
      sharpeRatio: 0,
      sortinoRatio: 0,
      calmarRatio: 0,
      empiricalMaxDrawdown: 0,
      corrMatrix: [],
      covMatrix: [],
      sectorBreakdown: [],
      assetClassBreakdown: [],
      avgPairwiseCorrelation: 0,
      backtest: { navSeries: [100], monthlyReturns: [], maxDrawdown: 0 },
    };
  }

  const weights = normalizeWeights(rawWeights);
  const corrMatrix = buildCorrelationMatrix(assets);
  const covMatrix = buildCovarianceMatrix(assets, corrMatrix);

  let expectedReturn = 0;
  for (let i = 0; i < n; i++) {
    expectedReturn += weights[i] * assets[i].expectedReturn;
  }

  let variance = 0;
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      variance += weights[i] * weights[j] * covMatrix[i][j];
    }
  }
  const volatility = Math.sqrt(Math.max(0, variance));
  const sharpeRatio = volatility > 1e-9 ? (expectedReturn - riskFreeRate) / volatility : 0;

  const backtest = computeEmpiricalBacktest(assets, weights, riskFreeRate);

  const sectorMap = new Map();
  const classMap = new Map();
  const clusterMap = new Map();
  for (let i = 0; i < n; i++) {
    const s = assets[i].sector;
    const c = assets[i].assetClass;
    sectorMap.set(s, (sectorMap.get(s) || 0) + weights[i]);
    classMap.set(c, (classMap.get(c) || 0) + weights[i]);
    const cid = assets[i].clusterId ?? 0;
    const clbl = assets[i].clusterLabel || '一般連動群';
    if (!clusterMap.has(cid)) {
      clusterMap.set(cid, { id: cid, label: clbl, weight: 0, memberNames: [] });
    }
    const entry = clusterMap.get(cid);
    entry.weight += weights[i];
    entry.memberNames.push(assets[i].shortName);
  }
  const sectorBreakdown = [...sectorMap.entries()]
    .map(([name, weight]) => ({ name, weight }))
    .sort((a, b) => b.weight - a.weight);
  const assetClassBreakdown = [...classMap.entries()]
    .map(([name, weight]) => ({ name, weight }))
    .sort((a, b) => b.weight - a.weight);
  const clusterBreakdown = [...clusterMap.values()].sort((a, b) => b.weight - a.weight);

  let pairWeightSum = 0;
  let weightedCorrSum = 0;
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      const pw = weights[i] * weights[j];
      pairWeightSum += pw;
      weightedCorrSum += pw * corrMatrix[i][j];
    }
  }
  const avgPairwiseCorrelation = pairWeightSum > 1e-9 ? weightedCorrSum / pairWeightSum : 1;

  return {
    weights,
    expectedReturn,
    volatility,
    sharpeRatio,
    sortinoRatio: backtest.sortinoRatio,
    calmarRatio: backtest.calmarRatio,
    empiricalMaxDrawdown: backtest.maxDrawdown,
    corrMatrix,
    covMatrix,
    sectorBreakdown,
    assetClassBreakdown,
    clusterBreakdown,
    avgPairwiseCorrelation,
    backtest,
  };
}

/**
 * 模組二核心：標的相關性分析、AI 無監督分群與隱形風險警示
 */
export function detectRiskWarnings(assets, rawWeights, corrMatrix) {
  const n = assets.length;
  if (n === 0) return [];
  const weights = normalizeWeights(rawWeights);
  const warnings = [];

  const sectorTotals = new Map();
  const clusterTotals = new Map();
  for (let i = 0; i < n; i++) {
    const s = assets[i].sector;
    sectorTotals.set(s, (sectorTotals.get(s) || 0) + weights[i]);
    const cid = assets[i].clusterId ?? 0;
    const clbl = assets[i].clusterLabel || '一般連動群';
    if (!clusterTotals.has(cid)) {
      clusterTotals.set(cid, { id: cid, label: clbl, weight: 0, memberNames: [] });
    }
    const cEntry = clusterTotals.get(cid);
    cEntry.weight += weights[i];
    cEntry.memberNames.push(assets[i].shortName);
  }

  for (const [sector, totalW] of sectorTotals.entries()) {
    if (totalW >= 0.6) {
      warnings.push({
        id: `sector-high-${sector}`,
        severity: 'high',
        title: `單一產業過度集中：${sector} (${Math.round(totalW * 100)}%)`,
        detail: `您的配方有 ${Math.round(totalW * 100)}% 集中在「${sector}」產業，若該產業遭遇逆風，整體資產將同步大幅回撤。`,
        suggestion: '建議將單一產業比重降至 50% 以下，並適度納入大盤 ETF、公債或黃金等低相關資產。',
      });
    } else if (totalW >= 0.5) {
      warnings.push({
        id: `sector-med-${sector}`,
        severity: 'medium',
        title: `產業比重偏高：${sector} (${Math.round(totalW * 100)}%)`,
        detail: `「${sector}」占比達 ${Math.round(totalW * 100)}%，已接近風險集中警戒線。`,
        suggestion: '可透過馬可維茲最佳化或加入跨產業標的進一步分散風險。',
      });
    }
  }

  for (const c of clusterTotals.values()) {
    if (c.memberNames.length >= 2 && c.weight >= 0.6) {
      warnings.push({
        id: `ai-cluster-${c.id}`,
        severity: c.weight >= 0.7 ? 'high' : 'medium',
        title: `AI 分群偵測隱形集中：${c.label} (${Math.round(c.weight * 100)}%)`,
        detail: `AI 無監督階層式分群依真實台幣月報酬分析，您持有的「${c.memberNames.join('、')}」屬於同一連動群組（合計佔比 ${Math.round(c.weight * 100)}%），市場震盪時容易同步波動。`,
        suggestion: '建議搭配不同 AI 分群的資產（例如公債利率連動群或貴金屬避險群），達成跨群組實質分散。',
      });
    }
  }

  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      const corr = corrMatrix[i][j];
      if (weights[i] >= 0.1 && weights[j] >= 0.1 && weights[i] + weights[j] >= 0.35 && corr >= 0.55) {
        warnings.push({
          id: `corr-${assets[i].ticker}-${assets[j].ticker}`,
          severity: corr >= 0.7 ? 'high' : 'medium',
          title: `標的間相關性過高：${assets[i].shortName} × ${assets[j].shortName} (r = ${corr.toFixed(2)})`,
          detail: `這兩檔標的合計佔比 ${Math.round((weights[i] + weights[j]) * 100)}%，但實證相關係數高達 ${corr.toFixed(2)}，分散風險效果有限。`,
          suggestion: '建議降低其中一檔比重，或加入負相關的美國公債 (TLT/IEF) 與黃金 (GLD) 平衡波動。',
        });
      }
    }
  }

  for (let i = 0; i < n; i++) {
    if (weights[i] >= 0.5 && n > 1) {
      warnings.push({
        id: `single-${assets[i].ticker}`,
        severity: weights[i] >= 0.65 ? 'high' : 'medium',
        title: `單一標的權重過高：${assets[i].shortName} (${Math.round(weights[i] * 100)}%)`,
        detail: `單押 ${assets[i].shortName} 超過半數資金，個別公司或單一事件風險將主導整個投資組合。`,
        suggestion: '建議將單一標的權重控制在 40% 以內，避免單點故障風險。',
      });
    }
  }

  if (n >= 2) {
    let pairWeightSum = 0;
    let weightedCorrSum = 0;
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        const pw = weights[i] * weights[j];
        pairWeightSum += pw;
        weightedCorrSum += pw * corrMatrix[i][j];
      }
    }
    const avgCorr = pairWeightSum > 1e-9 ? weightedCorrSum / pairWeightSum : 1;
    if (avgCorr >= 0.6) {
      warnings.push({
        id: 'low-diversification',
        severity: 'medium',
        title: `整體分散度不足 (平均相關係數 ${avgCorr.toFixed(2)})`,
        detail: `組合內標的整體同向波動度偏高，遇到系統性大跌時缺乏避險緩衝。`,
        suggestion: '建議納入低相關或負相關資產 (如公債 ETF 或黃金 ETF) 以顯著降低組合波動度。',
      });
    }
  }

  return warnings;
}
