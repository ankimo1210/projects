import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fetchAA, readExport, saveSnapshot } from '../src/source.mjs';

function model(id, name) {
  return { id, name: 'Test (high)', slug: id, release_date: '2026-04-01',
    model_creator: { name }, evaluations: { artificial_analysis_intelligence_index: 42 },
    pricing: { price_1m_output_tokens: 0, price_1m_input_tokens: null },
    artificial_analysis_intelligence_index_cost: { total_cost: null, cost_per_task: { total_cost: 0.08 } } };
}
function page(data, n = 1, total = 1, tier = 'free') {
  return { tier, intelligence_index_version: 5, data,
    pagination: { page: n, page_size: 2, total_pages: total, has_more: n < total } };
}
const one = model('x', 'OpenAI');
const two = model('y', 'Anthropic');
const first = page([one, model('z', 'Other')], 1, 2);
const last = page([two], 2, 2);
const request = (...pages) => fetchAA({ apiKey: 'test-only',
  fetchImpl: async () => Response.json(pages.shift()) });

test('joins all pages and filters by creator, preserving a zero price and nulls', async () => {
  const result = await request(first, last);
  assert.deepEqual(result.rows.map(r => r.id), ['x', 'y']);
  assert.deepEqual(result.rows[0].pricing, one.pricing);
  assert.equal(result.rows[0].artificial_analysis_intelligence_index_cost.cost_per_task.total_cost, 0.08);
  assert.match(result.sha256, /^[a-f0-9]{64}$/);
  assert.doesNotMatch(JSON.stringify(result), /test-only/);
});
test('Pro uses the full API for the entire snapshot; free probe values stay out', async () => {
  const result = await fetchAA({ apiKey: 'test-only', fetchImpl: async (url, options) => {
    if (options.headers['x-api-key'] !== 'test-only') return new Response(null, { status: 401 });
    const u = new URL(url);
    if (u.pathname.endsWith('/free')) return Response.json(page([one], 1, 1, 'pro'));
    if (u.pathname !== '/api/v2/language/models') return new Response(null, { status: 404 });
    const row = { ...two, evaluations: { gpqa_diamond: 0.9 } };
    return Response.json(page([row, { ...one, trusted_access: true }], 1, 1, 'pro'));
  }});
  assert.deepEqual(result.rows.map(r => r.id), ['y']);
  assert.equal(result.rows[0].evaluations.gpqa_diamond, 0.9);
});
for (const status of [401, 403, 429]) {
  test('distinguishes HTTP ' + status + ' without printing server content', async () => {
    await assert.rejects(fetchAA({ apiKey: 'test-only', fetchImpl: async () =>
      new Response('test-only', { status }) }), e => e.message.includes(String(status)) && !e.message.includes('test-only'));
  });
}
test('missing key stops before access', async () => {
  await assert.rejects(fetchAA({ apiKey: '', fetchImpl: assert.fail }), /AA_API_KEY/);
});
test('incomplete or unstable pagination must not produce a snapshot', async () => {
  await assert.rejects(request({ ...first, pagination: { ...first.pagination, has_more: false } }), /page/);
  await assert.rejects(request(first, first), /page/);
  await assert.rejects(request(first, { ...last, intelligence_index_version: 4.2 }), /version/);
  await assert.rejects(request(first, { ...last, data: [one] }), /duplicate/);
  await assert.rejects(request(first, { ...last, data: [] }), /empty/);
});
test('imports complete, dated response sets and leaves previous output untouched on failure', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'aa-test-'));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const input = join(dir, 'example.json');
  const out = join(dir, 'output');
  const store = pages => writeFile(input, JSON.stringify({ asOf: '2026-06-30', pages }));
  await store([first, last]);
  const data = await readExport(input);
  assert.equal(data.asOf, '2026-06-30');
  assert.equal(data.rows.length, 2);
  const file = await saveSnapshot(data, out);
  const previous = await readFile(file, 'utf8');
  await store([first]);
  await assert.rejects(readExport(input).then(x => saveSnapshot(x, out)), /page/);
  assert.equal(await readFile(file, 'utf8'), previous);
  assert.equal((await readdir(out)).length, 1);
});
