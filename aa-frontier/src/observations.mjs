// Shared by the offline view and the coverage audit. Keys follow Data API v2.
export const metrics = {
  coding: ['Coding Agent Index', '点'],
  artificial_analysis_progress_index: ['Progress Index v1', '点'],
  artificial_analysis_intelligence_index: ['Intelligence Index', '点'],
  aa_lcr: ['AA-LCR', '%'], hle: ['HLE', '%'], critpt: ['CritPt', '%'],
  gpqa_diamond: ['GPQA Diamond', '%'], hle_diamond: ['HLE-Diamond', '%'],
  terminalbench_v4_1: ['Terminal-Bench 4.1', '%'], terminalbench_v4_0: ['Terminal-Bench 4.0', '%'],
  terminalbench_v2_1: ['Terminal-Bench 2.1', '%'], frontiercode_v2_0: ['FrontierCode-AA 2.0', '%'],
  automationbench_aa: ['AutomationBench-AA', '%'], scicode: ['SciCode', '%'],
  gdpval_aa_elo: ['GDPval-AA', 'Elo'], aa_omniscience_index: ['AA-Omniscience', '点'],
  artificial_analysis_finance_and_accounting_index: ['財務・会計', '点'],
  artificial_analysis_strategy_and_ops_index: ['戦略・業務', '点'],
  artificial_analysis_legal_index: ['法務', '点'],
  artificial_analysis_healthcare_and_medical_index: ['医療', '点'],
  artificial_analysis_engineering_index: ['工学', '点'],
  artificial_analysis_economics_index: ['経済', '点'],
};
export const costs = {
  agentTask: ['タスク単価', 'USD／タスク'], minutes: ['実行時間', '分／タスク'],
  tokens: ['消費トークン数', '100万トークン／タスク'],
  task: ['AAタスク単価', 'USD／タスク'], output: ['出力単価', 'USD／100万トークン'],
  input: ['入力単価', 'USD／100万トークン'], blended: ['混合単価 7:2:1', 'USD／100万トークン'],
  workload: ['固定利用量の試算', 'USD／回'], cache: ['キャッシュ読取', 'USD／100万トークン'],
  write: ['キャッシュ書込', 'USD／100万トークン'], total: ['AA評価総額', 'USD／評価一式'],
  reasoning: ['タスクの推論費用', 'USD／タスク'], answer: ['タスクの回答費用', 'USD／タスク'],
  taskInput: ['タスクの入力費用', 'USD／タスク'],
};

export function normalize(snapshots) {
  return snapshots.flatMap(s => s.rows.map(row => {
    const p = row.pricing ?? {}, c = row.artificial_analysis_intelligence_index_cost;
    const input = p.price_1m_input_tokens, output = p.price_1m_output_tokens;
    const valid = [input, output].every(x => Number.isFinite(x) && x >= 0);
    const scores = {};
    for (const [k, v] of Object.entries(row.evaluations ?? {})) {
      if (!Object.hasOwn(metrics, k) || !Number.isFinite(v)) continue;
      if (metrics[k][1] === '%' && (v < 0 || v > 1)) continue;
      scores[k] = metrics[k][1] === '%' ? Number((v * 100).toPrecision(15)) : v;
    }
    const effort = row.effort ?? row.name.match(/\(([^()]*)\)$/)?.[1] ?? '';
    return {
      id: JSON.stringify([row.model_creator.name, row.id, effort]), label: row.name, effort,
      creator: row.model_creator.name, released: row.release_date, day: s.asOf, version: s.version,
      retired: row.retired, scored: row.scored, priceFrom: row.priceFrom, priceUntil: row.priceUntil,
      confirmed: row.availabilityConfirmed === true, releaseSample: row.releaseSample, pairSample: row.pairSample,
      source: row.source ?? ('https://artificialanalysis.ai/models/' + encodeURIComponent(row.slug)),
      pairSource: row.pairSource, indexSource: row.indexSource, scores,
      prices: { input, output, blended: p.price_1m_blended_7_to_2_to_1, cache: p.price_1m_cache_hit_tokens,
        write: p.price_1m_cache_write_tokens, workload: valid ? (10000 * input + 1000 * output) / 1e6 : null,
        total: c?.total_cost, task: c?.cost_per_task?.total_cost, reasoning: c?.cost_per_task?.reasoning_cost,
        answer: c?.cost_per_task?.answer_cost, taskInput: c?.cost_per_task?.input_cost },
    };
  }));
}

export function selectAt(rows, { day, mode, metric, cost, version, snapshotDay, imputation }) {
  const target = mode === 'release' ? (snapshotDay ?? rows.reduce((d, r) => r.day > d ? r.day : d, '')) : day;
  const dated = rows.filter(r => r.day === target);
  const selectedVersion = version ?? dated[0]?.version;
  const kept = new Map(), excluded = [], conflicts = new Set();
  for (const r of dated) {
    const estimate = mode==='release' && metric==='artificial_analysis_intelligence_index' && cost==='task'
      && r.scores[metric]==null && r.prices[cost]==null && ['basic','expanded'].includes(imputation)
      ? r.estimates?.[imputation] : undefined;
    const prediction = mode==='release' && metric==='coding' && ['agentTask','minutes','tokens'].includes(cost)
      && r.scores.coding==null && r.prices[cost]==null && (imputation==='expanded' ||
        (imputation==='direct' && !r.prediction?.chained)) ? r.prediction : undefined;
    const score = estimate?.score ?? prediction?.score ?? r.scores[metric];
    const price = estimate?.cost ?? prediction?.prices[cost] ?? r.prices[cost];
    let reason;
    if (r.version !== selectedVersion) reason = '評価版の相違';
    else if (mode === 'release' && (!r.released || r.released > day)) reason = r.released ? '公開前' : '公開日不明';
    else if (mode === 'observed' && (!r.confirmed || r.released > day || r.retired <= day
      || r.scored > day || r.priceFrom > day || r.priceUntil <= day)) reason = '当時の提供・評価・価格を確認できず';
    else if (!Number.isFinite(score)) reason = '評価なし';
    else if (!Number.isFinite(price) || price < 0) reason = '費用なし';
    if (reason) { excluded.push({ label: r.label, reason }); continue; }
    const prev = kept.get(r.id);
    if (prev && (prev.score !== score || prev.cost !== price || prev.label !== r.label)) conflicts.add(r.id);
    kept.set(r.id, { id: r.id, creator: r.creator, label: r.label, effort: r.effort, score, cost: price,
      released: r.released, ...(r.agent ? {agent:r.agent} : {}),
      ...(estimate ? {estimated:true,terms:estimate.terms,featureSource:r.estimates.source} : {}),
      ...(prediction ? {estimated:true,chained:prediction.chained,extrapolated:prediction.extrapolated} : {}),
      source: mode === 'pair' ? r.pairSource ?? r.source :
        (cost === 'task' || metric === 'artificial_analysis_intelligence_index') ? r.indexSource ?? r.source : r.source });
  }
  for (const id of conflicts) {
    excluded.push({ label: kept.get(id).label, reason: '重複・値の矛盾' });
    kept.delete(id);
  }
  return { points: [...kept.values()], excluded };
}
