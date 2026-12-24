import { USD_TWD_RATE } from './assets-data.js';
import { normalizeWeights } from './quant-engine.js';

/**
 * 落地執行 Step 1：個人化風險體適能測驗 (RiskFit Check)
 */
export function evaluateRiskFit(answers, portfolioVol, portfolioMdd2008) {
  // answers: { horizon: 1..3, drawdownTolerance: 1..3, goal: 1..3 }
  const score = (answers.horizon || 2) + (answers.drawdownTolerance || 2) + (answers.goal || 2);

  let profile;
  if (score <= 4) {
    profile = {
      level: 'conservative',
      label: '保守防禦型',
      maxVol: 0.14,
      maxMdd: -0.22,
      description: '優先保護本金與降低帳面波動，適合股債黃金均衡或高股息防禦配置。',
      recommendedPresetId: 'balanced_defense',
    };
  } else if (score <= 7) {
    profile = {
      level: 'balanced',
      label: '穩健成長型',
      maxVol: 0.22,
      maxMdd: -0.35,
      description: '兼顧長期資本增值與股災抗跌力，建議以大盤核心搭配 20%–35% 債券緩衝。',
      recommendedPresetId: 'tw_core_income',
    };
  } else {
    profile = {
      level: 'growth',
      label: '積極成長型',
      maxVol: 0.34,
      maxMdd: -0.48,
      description: '能承受較大短期回撤以換取長期高複利，仍建議透過馬可維茲分散單一產業風險。',
      recommendedPresetId: 'default_pdf',
    };
  }

  const volOk = portfolioVol <= profile.maxVol;
  const mddOk = portfolioMdd2008 >= profile.maxMdd;
  const matched = volOk && mddOk;

  let matchMessage = '';
  if (matched) {
    matchMessage = `✓ 目前配方完全符合您的「${profile.label}」風險體適能（組合波動 ${(portfolioVol * 100).toFixed(1)}% ≤ ${(profile.maxVol * 100).toFixed(0)}%）。`;
  } else {
    const issues = [];
    if (!volOk) issues.push(`組合波動 ${(portfolioVol * 100).toFixed(1)}% 高於上限 ${(profile.maxVol * 100).toFixed(0)}%`);
    if (!mddOk) issues.push(`2008 壓力回撤 ${(portfolioMdd2008 * 100).toFixed(1)}% 深於容忍底線 ${(profile.maxMdd * 100).toFixed(0)}%`);
    matchMessage = `⚠ 風險超標提醒：${issues.join('，')}。建議一鍵套用馬可維茲最低風險配比或防禦範例。`;
  }

  return { score, profile, matched, volOk, mddOk, matchMessage };
}

/**
 * 落地執行 Step 2：產出具體進場建議清單 (台股張數/零股 + 美股整股 + 預估手續費)
 */
export function buildActionableOrderSheet(assets, rawWeights, budgetTwd, usdTwdRate = USD_TWD_RATE) {
  const weights = normalizeWeights(rawWeights);
  let totalAllocatedTwd = 0;
  let totalFeeTwd = 0;

  const items = assets.map((asset, i) => {
    const targetTwd = budgetTwd * weights[i];
    const isTw = asset.currency === 'TWD';
    const priceTwd = isTw ? asset.price : asset.price * usdTwdRate;

    let displayOrder = '';
    let exactShares = 0;
    let actualTwd = 0;

    if (isTw) {
      exactShares = Math.floor(targetTwd / priceTwd);
      const lots = Math.floor(exactShares / 1000);
      const oddShares = exactShares % 1000;
      actualTwd = exactShares * priceTwd;
      displayOrder = lots > 0 ? `${lots} 張 ${oddShares > 0 ? `+ ${oddShares} 股` : ''}`.trim() : `${oddShares} 股 (零股)`;
    } else {
      exactShares = Math.floor(targetTwd / priceTwd);
      actualTwd = exactShares * priceTwd;
      displayOrder = `${exactShares} 股 (US)`;
    }

    // 台股電子下單 6 折約 0.0855% (低消 20 元)；美股複委託/券商估算 0.10%
    const estFeeTwd = exactShares > 0 ? Math.max(isTw ? 20 : 30, Math.round(actualTwd * (isTw ? 0.000855 : 0.001))) : 0;
    totalAllocatedTwd += actualTwd;
    totalFeeTwd += estFeeTwd;

    return {
      ticker: asset.ticker,
      shortName: asset.shortName,
      currency: asset.currency,
      price: asset.price,
      priceTwd,
      weight: weights[i],
      targetTwd,
      exactShares,
      displayOrder,
      actualTwd,
      estFeeTwd,
    };
  });

  const residualCashTwd = Math.max(0, budgetTwd - totalAllocatedTwd - totalFeeTwd);
  return {
    items,
    totalAllocatedTwd,
    totalFeeTwd,
    residualCashTwd,
    usdTwdRate,
  };
}

export function formatOrderSheetCsv(orderSheet, privacyMode = false) {
  const header = '代號,名稱,幣別,參考價,目標權重,建議下單數量,預估成交金額(TWD),預估手續費(TWD)\n';
  const rows = orderSheet.items
    .map((it) => {
      const amt = privacyMode ? '***' : Math.round(it.actualTwd);
      const fee = privacyMode ? '***' : it.estFeeTwd;
      const qty = privacyMode ? '***' : it.displayOrder;
      return `${it.ticker},${it.shortName},${it.currency},${it.price},${(it.weight * 100).toFixed(1)}%,${qty},${amt},${fee}`;
    })
    .join('\n');
  return header + rows;
}

export function formatDesensitizedShareSummary(assets, weights, metrics, stress2008, privacyMode = true) {
  const lines = [
    '【理財魔術師｜我的量化投資配方報告】',
    `配置比例：${assets.map((a, i) => `${a.shortName} ${(weights[i] * 100).toFixed(1)}%`).join(' / ')}`,
    `預期年化報酬：${(metrics.expectedReturn * 100).toFixed(1)}%｜年化波動：${(metrics.volatility * 100).toFixed(1)}%｜夏普值：${metrics.sharpeRatio.toFixed(2)}`,
    `歷史壓力測試 (2008 金融海嘯)：組合最大回撤 ${(stress2008.portfolioMaxDrawdown * 100).toFixed(1)}%（大盤 -50.0%）`,
    privacyMode ? '隱私保護：已開啟個人本金與下單張數脫敏遮罩' : '附註：含完整資金試算',
    '※ 本報告僅供學術研究與量化教育試算，不構成任何投資建議。',
  ];
  return lines.join('\n');
}


