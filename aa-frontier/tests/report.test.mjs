import test from 'node:test';
import assert from 'node:assert/strict';
import { buildReport } from '../src/build.mjs';

const dates = {start:'2025-12-12', end:'2026-12-12'};
const row = { id:'x', slug:'sample', name:'</script><img src=x>', model_creator:{name:'OpenAI'},
  evaluations:{hle:0.3}, pricing:{price_1m_input_tokens:2,price_1m_output_tokens:3}, release_date:'2026-01-01' };
const sample = {asOf:dates.end, version:5, tier:'free', apiKey:'secret-test', rows:[row]};
test('offline, properly escaped report carries dates, methodology and attribution', () => {
  const html = buildReport([sample], dates);
  for (const v of [dates.start,dates.end,'公開順','Artificial Analysis','USD','欠測','評価版','\\u003c/script>'])
    assert.ok(html.includes(v), v);
  // The shared CSS contains a commented-out example stylesheet link.
  assert.doesNotMatch(html.replace(/\/\*[\s\S]*?\*\//g, ''), /secret-test|<img src=x>|<script[^>]+src=|<link[^>]+stylesheet|https:\/\/fonts\.googleapis/);
});
test('incomplete or incompatible records cannot be mislabeled as one dataset', () => {
  assert.throws(() => buildReport([],dates), /snapshot/);
  assert.throws(() => buildReport([sample,{...sample, tier:'public-sample'}],dates), /mix|duplicate/);
  assert.throws(() => buildReport([sample],{...dates,end:'2024-12-12'}), /date/);
});
