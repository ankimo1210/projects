import test from 'node:test';
import assert from 'node:assert/strict';
import { buildReport } from '../src/build.mjs';
import { normalize, selectAt } from '../src/observations.mjs';
import { buildCoding } from '../src/agents.mjs';

const asOf='2026-12-12',version='5.0.2',start='2025-12-12';
const rows=['a','b','c','d','earlier','missing','gpt-oss-120b','late'].map((slug,i)=>({
  id:slug, slug, name:slug+' (high)', model_creator:{name:i%2?'Anthropic':'OpenAI'},
  release_date:i<4?'2026-09-03':i===7?'2026-10-08':'2025-12-01',effort:'high',
  evaluations:i===5?{}:{artificial_analysis_intelligence_index:42},
  artificial_analysis_intelligence_index_cost:i===5?null:{cost_per_task:{total_cost:1}},
}));
const sample={tier:'public-sample',asOf,version,rows};
const agents={asOf,modelVersion:version,version:'2.1',
  rows:rows.slice(0,4).map(({slug,release_date},i)=>({
    id:slug,slug,agent:i%2?'Claude Code':'Codex',label:slug+' (High)',effort:'high',
    releaseDate:release_date,indexScore:.5,costUsd:1,agentWallTimeSec:120,totalTokens:3000000,
    components:{'frontiercode-v2.0':.4,'swe-atlas-qna':.5,'terminal-bench-v4':.6},
  }))};
const read=(pool,cost,opts={})=>selectAt(pool,{metric:'coding',cost,mode:'release',day:asOf,
  imputation:'expanded',version:'2.1',...opts}).points;

test('agent axes use dollars, minutes and millions of tokens, separate from Intelligence Index',()=>{
  const html=buildReport([sample],{start,end:asOf,agents});
  const data=JSON.parse(html.match(/id="data">([^<]+)<\/script>/)[1]);
  assert.equal(data.coding.validation.count,4);
  assert.equal(data.coding.validation.models,4);
  assert.equal(data.coding.validation.mae,0);
  assert.equal(data.coding.validation.minutes.factor,1);
  const pool=data.coding.rows;
  assert.equal(pool.length,5);
  for(const [k,value] of [['agentTask',1],['minutes',2],['tokens',3]]){
    const points=read(pool,k);
    assert.equal(points.length,5);
    assert.equal(points.filter(p=>p.estimated).length,1);
    assert.ok(points.every(p=>p.score===50&&Math.abs(p.cost-value)<1e-8));
    assert.equal(read(pool,k,{day:start}).length,1);
    assert.equal(read(pool,k,{imputation:'none',day:start}).length,0);
    assert.equal(read(pool,k,{imputation:'none'}).length,4);
    assert.equal(read(pool,k,{imputation:undefined}).length,4);
    assert.equal(read(data.rows,k).length,0);
  }
  assert.equal(read(pool,'task').length,0);
  assert.equal(read(pool,'agentTask',{mode:'pair'}).length,4);
  assert.equal(pool.find(p=>p.prediction).scores.coding,undefined);
});

test('agent backcasts retain evidence of estimated inputs and never fill post-coverage gaps',()=>{
  const original=normalize([sample]);
  original[5].estimates={expanded:{score:15,cost:1,terms:3}};
  const pool=buildCoding(sample,original,agents).rows;
  const points=read(pool,'minutes',{day:start});
  assert.equal(points.length,2);
  assert.ok(points.some(p=>p.chained && p.extrapolated && p.agent==='Claude Code'));
  assert.deepEqual(read(pool,'minutes',{imputation:'direct',day:start}).map(p=>p.label),['earlier (high)']);
  assert.ok(pool.every(p=>!p.label.includes('late')&&!p.label.includes('gpt-oss')));
  assert.ok(original.every(r=>!r.prediction));
});

test('mixed versions, duplicates, invalid resources or unmatched agent setups fail closed',()=>{
  const first=agents.rows[0];
  const build=patch=>buildCoding(sample,normalize([sample]),{...agents,...patch});
  for(const patch of [{version:'1.0'},{asOf:start},{modelVersion:'3'},{rows:[...agents.rows,first]}]){
    assert.throws(()=>build(patch));
  }
  for(const patch of [{agent:'Claude Code'},{costUsd:0},{totalTokens:null},{agentWallTimeSec:-5},
    {indexScore:.9},{effort:'low'},{slug:'other'},{releaseDate:start}]){
    assert.throws(()=>build({rows:[{...first,...patch},...agents.rows.slice(1)]}));
  }
});
