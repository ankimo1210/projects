import { test } from 'node:test';
import assert from 'node:assert/strict';
import { normalize, selectAt } from '../src/observations.mjs';

const base = { id: 'same', name: 'Example (low)', model_creator: { name: 'OpenAI' }, effort: 'low',
  release_date: '2025-11-01', evaluations: { hle: 0.42, artificial_analysis_intelligence_index: 40 },
  pricing: { price_1m_input_tokens: 2, price_1m_output_tokens: 10 }, availabilityConfirmed: true };
function snapshot(rows, asOf = '2026-12-12', version = 5) { return { rows, asOf, version }; }
const settings = { day: '2025-12-12', mode: 'release', metric: 'hle', cost: 'workload' };
function select(snapshots, options = {}) { return selectAt(normalize(snapshots), { ...settings, ...options }); }

test('the same setting can cite different evidence for an index and a legacy benchmark', () => {
  const row={...base, source:'model', indexSource:'provider', pairSource:'comparison',
    artificial_analysis_intelligence_index_cost:{cost_per_task:{total_cost:1.01}}};
  const input=[snapshot([row])];
  const index={metric:'artificial_analysis_intelligence_index',cost:'task'};
  assert.equal(select(input).points[0].source,'model');
  assert.equal(select(input,index).points[0].source,'provider');
  assert.equal(select(input,{...index,mode:'pair',day:'2026-12-12'}).points[0].source,'comparison');
});

test('release uses fixed last snapshot including older releases but excludes future and undated ones', () => {
  const { points, excluded } = select([snapshot([base, { ...base, id: 'a', release_date: null },
    { ...base, id: 'b', release_date: '2025-12-13' }])]);
  assert.equal(points.length, 1);
  assert.equal(points[0].score, 42);
  assert.equal(points[0].cost, 0.03);
  assert.equal(excluded.length, 2);
});
test('unknown dates, retired models, late scoring and unverified availability do not fill observation gaps', () => {
  const s = [snapshot([base], '2025-12-12', 4), snapshot([{...base, evaluations: { hle: 0.9 }}])];
  assert.equal(select(s, { mode: 'observed' }).points[0].score, 42);
  assert.equal(select(s, { mode: 'observed', day: '2025-12-31' }).points.length, 0);
  assert.equal(select(s).points[0].score, 90);
  for (const change of [{ retired: '2025-12-12' }, { scored: '2025-12-13' },
    { priceFrom: '2025-12-13' }, { availabilityConfirmed: false }])
    assert.equal(select([snapshot([{ ...base, ...change }], '2025-12-12')], { mode: 'observed' }).points.length, 0);
});
test('never borrows a cost from another effort, version or date', () => {
  const noPrice = { ...base, pricing: { price_1m_input_tokens: 2 } };
  const high = { ...base, effort: 'high', evaluations: {} };
  assert.equal(select([snapshot([noPrice, high])]).points.length, 0);
  assert.equal(select([snapshot([base], '2026-02-01'), snapshot([noPrice])]).points.length, 0);
  assert.equal(select([snapshot([base])], { version: 4, metric: 'artificial_analysis_intelligence_index' }).points.length, 0);
  assert.equal(select([snapshot([base, { ...base, effort: 'high' }])]).points.length, 2);
});
test('conflicting inputs cannot silently win and nulls do not become zero', () => {
  assert.equal(select([snapshot([base, { ...base, evaluations: { hle: 0.01 } }])]).points.length, 0);
  assert.equal(select([snapshot([{ ...base, evaluations: { hle: null }}])]).points.length, 0);
  assert.equal(select([snapshot([{ ...base, evaluations: { hle: 0 }}])]).points[0].score, 0);
  assert.equal(select([snapshot([base])], { cost: 'task' }).points.length, 0);
});
