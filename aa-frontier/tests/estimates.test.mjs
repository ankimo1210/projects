import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {buildReport} from '../src/build.mjs';
import {selectAt} from '../src/observations.mjs';

const index='artificial_analysis_intelligence_index';
const range={start:'2025-12-12',end:'2026-12-12'};
const rows=Array.from({length:6},(_,i)=>({
  id:'r'+i,name:'Version '+i,slug:'model'+Math.floor(i/2),effort:'high',
  release_date:'2026-04-20',model_creator:{name:'OpenAI'},releaseSample:true,
  evaluations:{hle:.25,...(i<4?{[index]:40}:{})},pricing:{price_1m_output_tokens:3},
  artificial_analysis_intelligence_index_cost:i<4?{cost_per_task:{total_cost:2}}:null
}));
const sample={tier:'public-sample',asOf:range.end,version:'5.0.2',rows};
const features={version:sample.version,asOf:sample.asOf,
  snapshotHash:createHash('sha256').update(JSON.stringify(rows)).digest('hex'),
  features:Object.fromEntries(rows.map(({id},i)=>[id,
    {hle:30,critpt:2,lcr:75,input:1,output:3,tb41:i===5?null:0,url:'https://openrouter.ai/openai/example'}]))};
const parse=html=>JSON.parse(html.match(/id="data">([^<]+)<\/script>/)[1]);
const packed=()=>parse(buildReport([sample],{...range,features}));
const setting={mode:'release',day:'2026-04-21',metric:index,cost:'task',imputation:'expanded'};

test('estimates are separate from observations, cross-validated by model and opt-in only',()=>{
  const data=packed();
  assert.equal(data.validation.models,2);
  assert.equal(data.validation.count,4);
  assert.equal(data.validation.expanded.mae,0);
  assert.equal(data.validation.expanded.factor,1);
  assert.equal(data.rows[4].scores[index],undefined);
  assert.equal(data.rows[4].prices.task,undefined);
  const points=selectAt(data.rows,setting).points;
  assert.equal(points.length,6);
  assert.deepEqual(points.map(p=>p.terms||0),[0,0,0,0,4,3]);
  assert.ok(points.every(p=>p.score===40&&p.cost===2));
  for(const imputation of [undefined,'none','invalid']){
    assert.equal(selectAt(data.rows,{...setting,imputation}).points.length,4);
  }
  assert.equal(selectAt(data.rows,{...setting,imputation:'basic'}).points[4].terms,3);
  assert.equal(selectAt(data.rows,{...setting,day:'2026-04-19'}).points.length,0);
  assert.equal(selectAt(data.rows,{...setting,metric:'hle',cost:'output'}).points.filter(p=>p.terms).length,0);
  assert.equal(selectAt(data.rows,{...setting,day:range.end,mode:'pair'}).points.length,4);
  assert.equal(selectAt(parse(buildReport([sample],range)).rows,setting).points.length,4);
});

test('features are tied to the exact source snapshot and invalid inputs are rejected',()=>{
  for(const patch of [{asOf:'2026-10-01'},{version:'4.1'},{snapshotHash:'bad'},
    {features:{...features.features,r1:{...features.features.r1,output:0}}}]){
    assert.throws(()=>buildReport([sample],{...range,features:{...features,...patch}}));
  }
});
