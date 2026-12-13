import {createHash} from 'node:crypto';

const mean = a => a.reduce((s,x)=>s+x,0)/a.length;
export const effort = {'non-reasoning':0,low:1,medium:2,high:3,reasoning:3,xhigh:4,max:5};
const dot = (a,b) => a.reduce((s,x,i)=>s+x*b[i],0);

// Ridge on standardized columns with an unpenalized intercept. The small
// normal matrix is positive definite because the penalty is the identity.
export function ridge(rows,columns,target) {
  const means=columns.map(k=>mean(rows.map(r=>r.x[k])));
  const sd=columns.map((k,j)=>Math.max(1e-6,Math.sqrt(mean(rows.map(r=>(r.x[k]-means[j])**2)))));
  const transform=r=>columns.map((k,j)=>(r.x[k]-means[j])/sd[j]);
  const z=rows.map(transform);
  const base=mean(rows.map(target));
  const y=rows.map(r=>target(r)-base);
  const cols=columns.map((_,j)=>z.map(row=>row[j]));
  const a=cols.map((u,i)=>[...cols.map((v,j)=>dot(u,v)+Number(i===j)),dot(u,y)]);
  for(let i=0;i<a.length;i++){
    const pivot=a[i][i];
    a[i]=a[i].map(v=>v/pivot);
    for(let j=0;j<a.length;j++){
      if(j===i)continue;
      const scale=a[j][i];
      a[j]=a[j].map((v,k)=>v-scale*a[i][k]);
    }
  }
  const weights=a.map(row=>row.at(-1));
  return r=>base+dot(weights,transform(r));
}

function fit(train,expanded) {
  const metrics=expanded?['hle','critpt','lcr','tb41']:['hle','critpt','lcr'];
  const score=ridge(train,metrics,r=>r.score);
  const cost=ridge(train,[...metrics,'input','output','level','anthropic'],r=>Math.log(r.cost));
  return r=>({score:Math.min(100,Math.max(0,score(r))),cost:Math.exp(cost(r)),terms:metrics.length});
}

function validate(train,groups,expanded) {
  const abs=[],ratios=[];
  for(const g of groups){
    const predict=fit(train.filter(r=>r.group!==g),expanded);
    for(const r of train.filter(r=>r.group===g)){
      const p=predict(r);
      abs.push(Math.abs(p.score-r.score));
      ratios.push(Math.max(p.cost/r.cost,r.cost/p.cost));
    }
  }
  ratios.sort((a,b)=>a-b);
  const mid=Math.floor(ratios.length/2);
  return {mae:mean(abs),factor:(ratios[mid]+ratios[ratios.length-1-mid])/2,
    large:ratios.filter(x=>x>=2).length};
}

// Only the explicitly supplied public sample is eligible. Never fill AA data fields.
export function attachEstimates(snapshot,normalized,features) {
  const hash=createHash('sha256').update(JSON.stringify(snapshot.rows)).digest('hex');
  if(snapshot.tier!=='public-sample'||features.asOf!==snapshot.asOf||features.version!==snapshot.version||
     features.snapshotHash!==hash||snapshot.rows.length!==normalized.length) throw Error('Estimate snapshot mismatch');
  const train=[],unknown=[];
  for(const [i,row] of snapshot.rows.entries()){
    if(!Object.hasOwn(features.features,row.id))continue;
    const f=features.features[row.id], ref=normalized[i];
    const validPct=v=>Number.isFinite(v)&&v>=0&&v<=100;
    if(![f.hle,f.critpt,f.lcr].every(validPct)||(f.tb41!=null&&!validPct(f.tb41))||
       ![f.input,f.output].every(v=>Number.isFinite(v)&&v>0)||!Object.hasOwn(effort,ref.effort)||
       !row.slug||!/^https:\/\/openrouter\.ai\//.test(f.url)) throw Error('Invalid estimate features for '+row.id);
    const x={hle:f.hle,critpt:f.critpt,lcr:f.lcr,tb41:f.tb41,input:Math.log(f.input),
      output:Math.log(f.output),level:effort[ref.effort],anthropic:Number(ref.creator==='Anthropic')};
    const score=ref.scores.artificial_analysis_intelligence_index,cost=ref.prices.task;
    if(Number.isFinite(score)&&cost>0&&f.tb41!=null)train.push({group:row.slug,x,score,cost});
    else if(score==null&&cost==null)unknown.push({ref,x,url:f.url});
  }
  const groups=new Set(train.map(r=>r.group));
  if(groups.size<2||!unknown.length)throw Error('Insufficient calibration data');
  const basic=fit(train,false), expanded=fit(train,true);
  for(const r of unknown){
    const estimate=basic(r);
    r.ref.estimates={basic:estimate,expanded:r.x.tb41==null?estimate:expanded(r),source:r.url};
  }
  return {models:groups.size,count:train.length,basic:validate(train,groups,false),
    expanded:validate(train,groups,true)};
}
