import { effort, ridge } from './estimates.mjs';
import { frontier } from './frontier.mjs';

const resources=['agentTask','minutes','tokens'];
const components=['frontiercode-v2.0','terminal-bench-v4','swe-atlas-qna'];
const agentFor={OpenAI:'Codex',Anthropic:'Claude Code'};
const source='https://artificialanalysis.ai/agents/coding-agents/comparisons/claude-code-vs-codex';
const key=r=>JSON.stringify([r.slug,r.effort]);
const positive=v=>Number.isFinite(v)&&v>0;
const fraction=v=>Number.isFinite(v)&&v>=0&&v<=1;

function features(r){
  const input=r.estimates?.expanded;
  const score=r.scores.artificial_analysis_intelligence_index??input?.score;
  const cost=r.prices.task??input?.cost;
  const level=effort[r.effort];
  if(!Number.isFinite(score)||!positive(cost)||!Number.isFinite(level)||level<1)return;
  return {score,logCost:Math.log(cost),anthropic:Number(r.creator==='Anthropic'),level};
}

function fit(train){
  const columns=['score','logCost','anthropic','level'];
  const score=ridge(train,columns,r=>r.score);
  const logs=resources.map(k=>ridge(train,columns,r=>Math.log(r.prices[k])));
  return row=>({
    score:Math.max(0,Math.min(100,score(row))),
    prices:Object.fromEntries(resources.map((k,i)=>[k,Math.exp(logs[i](row))])),
  });
}

function validate(train){
  const groups=new Set(train.map(r=>r.slug));
  if(groups.size<2)throw Error('Insufficient coding agent calibration models');
  // Hold out all reasoning levels of a model together, including for standardization.
  const predicted=new Map();
  for(const g of groups){
    const predict=fit(train.filter(r=>r.slug!==g));
    for(const r of train)if(r.slug===g)predicted.set(r.id,predict(r));
  }
  const mae=train.reduce((sum,r)=>sum+Math.abs(predicted.get(r.id).score-r.score),0)/train.length;
  const result={models:groups.size,count:train.length,mae};
  for(const k of resources){
    const ratios=train.map(r=>{
      const ratio=predicted.get(r.id).prices[k]/r.prices[k];
      return Math.max(ratio,1/ratio);
    }).sort((a,b)=>a-b);
    const mid=Math.floor(ratios.length/2);
    const line=pred=>new Set(frontier(train.map(r=>{
      const row=pred?predicted.get(r.id):r;
      return {id:r.id,score:row.score,cost:row.prices[k]};
    })).map(p=>p.id));
    const observed=line(false),estimated=line(true);
    result[k]={factor:(ratios[mid]+ratios[ratios.length-1-mid])/2,large:ratios.filter(n=>n>=2).length,
      observed:observed.size,estimated:estimated.size,shared:[...observed].filter(id=>estimated.has(id)).length};
  }
  return result;
}

// The displayed calendar refers to model release dates, not benchmark or harness releases.
export function buildCoding(snapshot,normalized,agents){
  if(snapshot.tier!=='public-sample'||agents.asOf!==snapshot.asOf||agents.modelVersion!==snapshot.version||
    agents.version!=='2.1'||normalized.length!==snapshot.rows.length)throw Error('Coding snapshot mismatch');
  const refs=new Map(snapshot.rows.map((r,i)=>[key(r),normalized[i]]));
  if(refs.size!==snapshot.rows.length)throw Error('Ambiguous model and effort');
  const rows=[],train=[],seen=new Set(),ids=new Set();
  const common=r=>({id:r.id,creator:r.creator,agent:agentFor[r.creator],effort:r.effort,
    label:r.label,released:r.released,day:agents.asOf,version:agents.version});
  for(const a of agents.rows){
    const k=key(a),r=refs.get(k);
    const scores=components.map(c=>a.components?.[c]);
    const x=r&&features(r);
    if(!x||r.estimates||!a.id||seen.has(k)||ids.has(a.id)||a.agent!==agentFor[r.creator]||
       !a.releaseDate||a.releaseDate!==r.released||a.releaseDate>agents.asOf||
       !scores.every(fraction)||!fraction(a.indexScore)||
       Math.abs(scores.reduce((s,v)=>s+v,0)/3-a.indexScore)>1e-8||
       ![a.costUsd,a.agentWallTimeSec,a.totalTokens].every(positive))
      throw Error('Invalid or unmatched coding agent record: '+k);
    seen.add(k);ids.add(a.id);
    const score=a.indexScore*100;
    const prices={agentTask:a.costUsd,minutes:a.agentWallTimeSec/60,tokens:a.totalTokens/1e6};
    train.push({slug:a.slug,id:r.id,score,prices,x});
    rows.push({...common(r),label:a.label,source,scores:{coding:score},prices});
  }
  const validation=validate(train);
  const predict=fit(train);
  const first=rows.map(r=>r.released).sort()[0];
  const scores=train.map(r=>r.x.score),low=Math.min(...scores),high=Math.max(...scores);
  // Only backfill the gap before coverage starts. Do not invent extra current variants.
  for(const [i,raw] of snapshot.rows.entries()){
    const r=normalized[i];
    if(!r.released||r.released>=first||!agentFor[r.creator]||raw.slug==='gpt-oss-120b')continue;
    const x=features(r);
    if(!x)continue;
    const prediction={...predict({x}),chained:!!r.estimates,extrapolated:x.score<low||x.score>high};
    rows.push({...common(r),source:r.indexSource??r.source,scores:{},prices:{},prediction});
  }
  return {rows,version:agents.version,first,low,high,validation};
}
