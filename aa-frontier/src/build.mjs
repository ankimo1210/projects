import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { parseArgs } from 'node:util';
import { normalize } from './observations.mjs';
import { attachEstimates } from './estimates.mjs';
import { buildCoding } from './agents.mjs';

const load = file => readFileSync(new URL(file, import.meta.url), 'utf8');
function isDay(day) {
  return /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(Date.parse(day))
    && new Date(day).toISOString().startsWith(day);
}

export function buildReport(snapshots, {start, end, features, agents}) {
  if (!isDay(start) || !isDay(end) || end <= start) throw Error('Invalid date range');
  if (!snapshots.length || snapshots.some(s => !isDay(s.asOf) || !s.rows?.length))
    throw Error('Missing or invalid snapshot');
  if (new Set(snapshots.map(s=>s.asOf)).size !== snapshots.length ||
      new Set(snapshots.map(s=>s.tier === 'public-sample')).size > 1) throw Error('Mixed or duplicate snapshots');
  const latest = snapshots.toSorted((a,b)=>a.asOf.localeCompare(b.asOf)).at(-1);
  const data = {start, end, asOf:latest.asOf, version:latest.version,
    sample:latest.tier === 'public-sample', rows:normalize(snapshots)};
  const current=data.rows.filter(r=>r.day===latest.asOf);
  if(features) data.validation=attachEstimates(latest,current,features);
  if(agents) data.coding=buildCoding(latest,current,agents);
  const safe = JSON.stringify(data).replaceAll('<','\\u003c');
  const parts = {
    STYLE:load('../../docs/templates/claude-report/tokens.css'),
    DATA:safe, CODE:['observations.mjs','frontier.mjs','motion.mjs','../web/plot.js','../web/view.js'].map(load).join('\n'),
  };
  return load('../web/report.html').replace(/<!--(STYLE|DATA|CODE)-->/g, (_,k) => parts[k]);
}

if (import.meta.main) {
  const {values} = parseArgs({options:{input:{type:'string'},start:{type:'string'},end:{type:'string'},
    features:{type:'string'},agents:{type:'string'},out:{type:'string',default:'_data/aa-frontier/report.html'}}});
  const files = readdirSync(values.input).filter(f=>/^\d{4}-\d{2}-\d{2}\.json$/.test(f));
  const snapshots = files.map(f=>JSON.parse(readFileSync(join(values.input,f),'utf8')));
  const optional=path=>path&&JSON.parse(readFileSync(path,'utf8'));
  const html = buildReport(snapshots,{...values,features:optional(values.features),agents:optional(values.agents)});
  writeFileSync(values.out,html,{mode:0o600});
  console.log('HTML',Buffer.byteLength(html),'bytes |',files.length,'snapshot(s)');
}
