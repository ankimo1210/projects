import { createHash, randomUUID } from 'node:crypto';
import { mkdir, readFile, rename, unlink, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { parseArgs } from 'node:util';

const api = 'https://artificialanalysis.ai/api/v2/language/models';
const creators = new Set(['OpenAI', 'Anthropic']);
const tiers = new Set(['free', 'pro', 'commercial']);
const digest = data => createHash('sha256').update(JSON.stringify(data)).digest('hex');

function resolveDate(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || !Number.isFinite(Date.parse(value))
      || new Date(value).toISOString().slice(0, 10) !== value) throw Error('Invalid asOf date');
  return value;
}

function validatePage(result, n, head) {
  const p = result?.pagination;
  if (!p || p.page !== n || !Number.isSafeInteger(p.total_pages) || p.total_pages < n
      || p.has_more !== (n < p.total_pages) || p.total_pages !== head.pagination.total_pages
      || !Number.isSafeInteger(p.page_size) || p.page_size < 1 || p.page_size !== head.pagination.page_size)
    throw Error('Missing or inconsistent page ' + n);
  if (!Array.isArray(result.data) || !result.data.length) throw Error('Invalid or empty page ' + n);
  if (result.data.length > p.page_size || (p.has_more && result.data.length < p.page_size))
    throw Error('Incomplete page ' + n);
  if (result.tier !== head.tier || !tiers.has(result.tier)) throw Error('Unexpected API tier');
  if (!Number.isFinite(result.intelligence_index_version)
      || result.intelligence_index_version !== head.intelligence_index_version)
    throw Error('Missing or mixed index versions');
}

function snapshot(pages, source, asOf, fetchedAt) {
  const first = pages[0];
  if (!first || pages.length !== first.pagination?.total_pages) throw Error('Missing page(s)');
  const seen = new Set(), rows = [];
  for (const [i, page] of pages.entries()) {
    validatePage(page, i + 1, first);
    for (const row of page.data) {
      const { id, slug, name, model_creator, release_date, evaluations, pricing,
        artificial_analysis_intelligence_index_cost } = row;
      if (!id || !model_creator?.name || !name) throw Error('Invalid model identity');
      if (seen.has(id)) throw Error('Unexpected duplicate model ID');
      seen.add(id);
      if (!creators.has(model_creator.name) || row.trusted_access) continue;
      rows.push({ id, slug, name, model_creator: { name: model_creator.name },
        release_date, evaluations, pricing, artificial_analysis_intelligence_index_cost });
    }
  }
  if (!rows.length) throw Error('No target models in response');
  return { source, asOf: resolveDate(asOf), fetchedAt, tier: first.tier,
    version: first.intelligence_index_version, components: first.intelligence_index_evaluations,
    sha256: digest(pages), rows };
}

export async function fetchAA({ apiKey, fetchImpl = fetch }) {
  if (!apiKey?.trim()) throw Error('AA_API_KEY が未設定です。既存の公式応答は --export で指定できます。');
  async function get(endpoint, page) {
    const res = await fetchImpl(endpoint + '?page=' + page, {
      headers: { 'x-api-key': apiKey.trim(), Accept: 'application/json' },
      redirect: 'error', signal: AbortSignal.timeout(30000),
    });
    if (!res.ok) {
      const reason = { 401: '認証エラー', 403: '契約範囲外', 429: '利用上限' }[res.status];
      throw Error('AA HTTP ' + res.status + ' ' + (reason ?? '取得失敗'));
    }
    try { return await res.json(); } catch { throw Error('Invalid AA JSON'); }
  }
  const probe = await get(api + '/free', 1);
  validatePage(probe, 1, probe);
  const url = probe.tier === 'free' ? api + '/free' : api;
  const first = probe.tier === 'free' ? probe : await get(url, 1);
  validatePage(first, 1, first);
  if (first.tier !== probe.tier) throw Error('Changed API tier');
  const pages = [first];
  while (pages.at(-1).pagination.has_more) {
    const n = pages.length + 1, page = await get(url, n);
    validatePage(page, n, first);
    pages.push(page);
  }
  const now = new Date();
  return snapshot(pages, url, now.toLocaleDateString('sv-SE', { timeZone: 'Asia/Tokyo' }), now.toISOString());
}

export async function readExport(path) {
  let input;
  try { input = JSON.parse(await readFile(path, 'utf8')); }
  catch { throw Error('Cannot read AA JSON export'); }
  if (!Array.isArray(input?.pages)) throw Error('Expected dated export with pages[]');
  return snapshot(input.pages, 'AA v2 JSON export', input.asOf, new Date().toISOString());
}

export async function saveSnapshot(data, dir) {
  await mkdir(dir, { recursive: true, mode: 0o700 });
  const dest = join(dir, resolveDate(data.asOf) + '.json');
  const tmp = join(dir, '.' + randomUUID() + '.tmp');
  try {
    await writeFile(tmp, JSON.stringify(data) + '\n', { flag: 'wx', mode: 0o600 });
    await rename(tmp, dest);
  } finally {
    await unlink(tmp).catch(e => { if (e.code !== 'ENOENT') throw e; });
  }
  return dest;
}

if (import.meta.main) {
  try {
    const { values } = parseArgs({ options: { out: { type: 'string' }, export: { type: 'string' } } });
    if (!values.out) throw Error('--out が必要です。');
    const data = values.export ? await readExport(values.export) : await fetchAA({ apiKey: process.env.AA_API_KEY });
    await saveSnapshot(data, values.out);
    console.log(data.asOf, data.tier, data.rows.length, 'rows', data.sha256);
  } catch (err) {
    console.error(err.code ? 'AA input/output error ' + err.code : err.message);
    process.exitCode = 1;
  }
}
