const id = name => document.getElementById(name);
const report = JSON.parse(id('data').textContent);
const {start, end, asOf, sample, version, coding} = report;
const agentAxes=['agentTask','minutes','tokens'];
const agentBudgets={agentTask:2,minutes:20,tokens:3};
function amount(x,p){
  if(cost==='minutes')return x.toFixed(1)+'分';
  if(cost==='tokens')return x.toFixed(2)+'M';
  return '$' + x.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:p?.estimated||codingView?2:6});
}
const minimum=()=>cost==='minutes'?'最短時間':cost==='tokens'?'最少トークン数':'最小費用';
const limitLabel=()=>cost==='minutes'?'制限時間':cost==='tokens'?'上限':'予算';
const fmt = n => +n.toFixed(5);
const ink = 'var(--ink-2)';
const hue = p => p.creator === 'OpenAI' ? 'var(--openai)' : 'var(--anthropic)';
const dateValue = date => Date.parse(date) / 86400000;
const intelligence = 'artificial_analysis_intelligence_index';
const text = (k,v) => { id(k).textContent = v; };
const options = (k, entries) => id(k).replaceChildren(...entries.map(([v,l])=>new Option(l,v)));
const title = k => sample && k === 'aa_lcr' ? 'AA-LCR v1.1' : metrics[k][0];
const label = p => p.label.replace(/, default fallback/i,'').replace(/\([A-Z]/,s=>s.toLowerCase());
const qualified = p => (p.estimated?'［推定］':'')+label(p);
const names = pts => pts.map(qualified).join('、') || '—';
const compactName = p => label(p).replace('Claude ','').replace(' (',' ').replace(')','')
  .replace('medium','med').replace('persistent','pers.');
const formatDate = d => d.slice(2,7).replace('-','/');
let pool, metric, cost, paired, indexView, codingView, currentDay, firstDay, timeline, stops, unit, sparseStart;
let incomplete=[],imputation='none',mixed=false;
let position=0, selected=-1, playing=false, clockFrame, lastFrame, shownDate;
const score = (n,p) => (p?.estimated?n.toFixed(1):codingView?n.toFixed(2):fmt(n)) + unit;
const originLabel = p => p.terms?'独自推定（'+p.terms+'指標）':!p.estimated?'AA実測':
  (p.chained?'推定（入力も推定）':'推定（実測から）')+(p.extrapolated?' ※':'');
function allPoints(day,method=imputation) {
  const rows=codingView?pool.filter(r=>!r.prediction||method==='expanded'||(method==='direct'&&!r.prediction.chained)):pool;
  const state=selectAt(rows,{day, mode:paired?'pair':'release',metric,cost,
    version:codingView?coding.version:version,snapshotDay:asOf,imputation:method});
  if(indexView && id('zoom').checked) {
    for (const p of state.points) if (p.score<50) state.excluded.push({label:label(p),reason:'50点未満'});
    state.points=state.points.filter(p=>p.score>=50);
  }
  return state;
}
const setTip = (node, message, onSelect) => {
  node.setAttribute('tabindex','0');
  node.setAttribute('aria-label',message);
  const tip = id('tip');
  function show(e) {
    const rect = node.getBoundingClientRect();
    tip.textContent = node.getAttribute('aria-label');
    tip.style.opacity = 1;
    const x = e.clientX || rect.left, y = e.clientY || rect.top;
    tip.style.left = Math.max(8,Math.min(x+10,innerWidth-tip.offsetWidth-10))+'px';
    tip.style.top = (y>tip.offsetHeight+25 ? y-tip.offsetHeight-12 : y+18)+'px';
    if (onSelect) onSelect();
  }
  for (const evt of ['pointerenter','focus','click']) node.addEventListener(evt,show);
  for (const evt of ['pointerleave','blur']) node.addEventListener(evt,()=>{tip.style.opacity=0;});
  node.addEventListener('keydown', e=>{if (e.key==='Enter') show(e);if(e.key==='Escape') tip.style.opacity=0;});
};
function svg(parent,kind,attr,content) {
  const node=document.createElementNS('http://www.w3.org/2000/svg',kind);
  for (const [k,v] of Object.entries(attr)) {
    if (['fill','stroke'].includes(k)) node.style[k]=v;
    else node.setAttribute(k,v);
  }
  if (content !== undefined) node.textContent=content;
  parent.append(node);
  return node;
}
function graph(root, height) {
  const width=Math.max(220,Math.floor(root.getBoundingClientRect().width));
  root.setAttribute('viewBox',[0,0,width,height].join(' '));
  root.replaceChildren();
  return width;
}
function extent(list,pad) {
  const lo=Math.min(...list), hi=Math.max(...list);
  const margin=lo===hi?Math.max(Math.abs(lo)*0.06,0.1):(hi-lo)*pad;
  return [lo-margin,hi+margin];
}
function trend(root, series, format, key) {
  root.toggleAttribute('hidden',paired);
  if(paired)return;
  const values=series.flatMap(s=>s.value==null?[]:[s.value]);
  const w=graph(root,135);
  if (!values.length) {svg(root,'text',{x:4,y:60},'期間中の達成なし');return;}
  const [low,high]=extent(values,0.12);
  const x=d=>12+(w-24)*(dateValue(d)-dateValue(firstDay))/Math.max(1,dateValue(end)-dateValue(firstDay));
  const y=v=>97-80*(v-low)/(high-low);
  let path='',prev;
  for(const s of series){
    const xx=x(s.day);
    if(prev!=null) path+='H'+xx;
    if(s.value!=null) path+=prev==null?'M'+xx+' '+y(s.value):'V'+y(s.value);
    prev=s.value;
  }
  svg(root,'path',{d:path,fill:'none',stroke:ink,'stroke-width':2.1});
  const ticks=firstDay===end?[end]:[0,1,2,3].map(i=>new Date(Date.parse(firstDay)+(Date.parse(end)-Date.parse(firstDay))*i/3).toISOString().slice(0,10));
  for(const date of ticks){
    svg(root,'text',{x:x(date),y:127,'text-anchor':date===firstDay?'start':date===end?'end':'middle'},dateValue(end)-dateValue(firstDay)<130?date.slice(5).replace('-','/'):formatDate(date));
  }
  svg(root,'path',{class:'historyCursor',d:'M'+x(shownDate??currentDay)+' 5V105',fill:'none',stroke:'var(--accent)','stroke-dasharray':'3 3'});
  for(const s of series) if(s.value!=null) {
    const tied=s.points.some(p=>p.creator!==s.points[0].creator);
    const p=s.points[0], color=tied?ink:hue(p), radius=s.day===currentDay?5:3.3;
    const c=p.estimated?diamond(root,x(s.day),y(s.value),radius,color):
      svg(root,'circle',{cx:x(s.day),cy:y(s.value),r:radius,fill:color});
    setTip(c,s.day+'　'+key+' '+format(s.value,p)+'　'+names(s.points));
  }
}
function stats() {
  const limits={budget:id('budget').valueAsNumber,target:id('target').valueAsNumber};
  const series=timeline.map(d=>({day:d.day,...summarize(d.points,limits)}));
  const here=series.find(s=>s.day===currentDay);
  const origin=series.find(s=>s.day===firstDay);
  const comparable=origin?.coverage.both && here.coverage.both && !paired && !sparseStart && !mixed;
  for(const [key,attr,field,delta,format] of [['best','score','bestHistory','scoreChange',score],['cheapest','cost','costHistory','costChange',amount]]) {
    const result=here[key], value=result[0]?.[attr], base=origin?.[key][0]?.[attr];
    const valid=Number.isFinite(attr==='score'?limits.budget:limits.target);
    text(key,value==null?(valid?(here.coverage.OpenAI+here.coverage.Anthropic?'未達':'欠測'):'入力待ち'):format(value,result[0]));
    text(key+'Name',names(result));
    let diff='';
    if(comparable && valid && value!=null) {
      if(base==null)diff='期初は未達';
      else if(attr==='score')diff='期初比 '+(value>base?'+':'')+fmt(value-base)+(unit==='%'?' pt':' '+unit);
      else if(base>0)diff='期初比 '+(value>base?'+':'')+Number(((value/base-1)*100).toFixed(1))+'%';
    }
    text(delta,diff);
    trend(id(field),series.map(s=>({day:s.day,value:s[key][0]?.[attr],points:s[key]})),format,attr==='score'?'最高点':minimum());
  }
  text('units',limitLabel()+'は '+costs[cost][1]+'、目標は '+title(metric)+'（'+unit+'）で入力してください。');
  text('trendNote',paired?'表示中の2モデルの設定内での比較です。':
    (mixed?'● はAA実測、◇ は独自推定です。':'')+'縦線は比較日です。点を選ぶと同率の設定も確認できます。未達の区間には線を引きません。');
}
function cell(row,value,cls='') {
  const td=row.insertCell();
  td.className=cls;
  if(value instanceof Node)td.append(value);else td.textContent=value;
}
function sourceLink(name,url){
  const a=document.createElement('a');
  a.textContent=name;
  if(/^https:\/\/(artificialanalysis|openrouter)\.ai\//.test(url)){
    a.href=url;a.target='_blank';a.rel='noreferrer';
  }
  return a;
}
function showEstimates(){
  const v=report.validation;
  const rows=report.rows.filter(r=>r.day===asOf&&r.estimates).sort((a,b)=>a.released.localeCompare(b.released));
  const four=rows.filter(r=>r.estimates.expanded.terms===4).length;
  text('estimateScope','AA v'+version+' の総合指数とタスク単価が両方とも欠けた'+rows.length+
    '設定を補いました。「最大4指標」では、'+four+'設定に4指標、残り'+(rows.length-four)+
    '設定に3指標を使います。公開後に得られたデータも使った推定で、当時の価格や評価を復元したものではありません。');
  text('validationScope','実測が揃う'+v.models+'モデル・'+v.count+
    '設定で検証しました。各モデルの全設定をまとめて学習から外し、残りのモデルから予測した値と実測との差を集計しています。');
  for(const [key,n] of [['expanded',4],['basic',3]]){
    const row=id('validation').insertRow(), r=v[key];
    cell(row,n+'指標');cell(row,r.mae.toFixed(2)+'点');cell(row,r.factor.toFixed(2)+'倍');
    cell(row,r.large+' / '+v.count+'設定');
  }
  const describe=p=>p.score.toFixed(1)+'点 / '+amount(p.cost,p);
  for(const p of rows){
    const row=id('estimates').insertRow(), {expanded,basic,source}=p.estimates;
    cell(row,sourceLink(label(p),p.source));
    cell(row,describe(expanded));cell(row,describe(basic));
    cell(row,sourceLink(expanded.terms===4?'4指標あり':'3指標のみ',source));
  }
  const day=rows.at(-1).released;
  text('compareDay',Number(day.slice(5,7))+'月'+Number(day.slice(8))+'日で比較');
  id('compareDay').title='推定対象の全設定が出揃った日へ移動し、再生を止めます';
  id('compareDay').onclick=()=>{
    stopPlay();
    if(id('zoom').checked){id('zoom').checked=false;configure({keepDay:true});}
    seek(releasePosition(stops,dateValue(day)-dateValue(firstDay)));
  };
}
function showAgentNotes(){
  const {rows,validation:v,low,high,first}=coding;
  const observed=rows.filter(r=>!r.prediction),predicted=rows.filter(r=>r.prediction).map(r=>r.prediction);
  const count=agent=>observed.filter(r=>r.agent===agent).length;
  text('agentScope',asOf+' 時点のAA実測は Codex × OpenAI が'+count('Codex')+'設定、Claude Code × Anthropic が'+
    count('Claude Code')+'設定です。対象モデルの公開日は '+first+' 以降です。それ以前の'+predicted.length+
    '設定は、各社のモデルを自社エージェントで使ったと仮定して推定しました。');
  text('agentFit','AA総合指数、そのタスク単価の対数、提供会社、推論水準から、Coding Agent Index と各横軸の対数を別々にリッジ回帰で推定しました。'+
    v.models+'モデル・'+v.count+'設定を使い、モデルごとに全設定を学習から外して検証したところ、指数の平均絶対誤差は'+v.mae.toFixed(2)+'点でした。');
  for(const k of agentAxes){
    const row=id('agentValidation').insertRow(),axis=v[k];
    cell(row,costs[k][0]);cell(row,axis.factor.toFixed(2)+'倍');
    cell(row,axis.large+' / '+v.count+'設定');cell(row,axis.shared+' / '+axis.observed+'設定');
  }
  text('agentLimits','推定のうち'+predicted.filter(r=>r.chained).length+'設定では、入力する総合指数と単価も推定しています。'+
    '「二段階の推定を除外」でこの分を外せます。入力には「総合指数とタスク単価」の最大4指標で求めた値を使い、推論水準の reasoning は high として扱いました。'+
    '表で ※ を付けた'+predicted.filter(r=>r.extrapolated).length+'設定では、入力した総合指数が学習範囲（'+low+'〜'+high+'点）の外にあります。'+
    'gpt-oss-120b は同条件での利用を確認できず除外しました。');
  const both=['OpenAI','Anthropic'].map(name=>observed.filter(r=>r.creator===name).map(r=>r.released).sort()[0]).sort().at(-1);
  text('agentJump',both.slice(5).replace('-','/')+' 両社の実測へ');
  id('agentJump').onclick=()=>{
    stopPlay();
    seek(releasePosition(stops,dateValue(both)-dateValue(firstDay)));
  };
}
function showEvents() {
  id('turns').hidden=paired;
  const events=id('events');
  events.replaceChildren();
  if(paired) return;
  for(let i=indexView||codingView||firstDay>start?0:1;i<timeline.length;i++){
    const {entered,left}=changes(timeline[i-1]?.points??[],timeline[i].points);
    if(!entered.length&&!left.length) continue;
    const tr=events.insertRow(), button=document.createElement('button');
    button.textContent=timeline[i].day+(i===0 && firstDay===start?'（期初）':'');
    button.onclick=()=>{stopPlay(); seek(i); id('stage').scrollIntoView({block:'start'});};
    cell(tr,button);cell(tr,names(entered),'wrapCell');cell(tr,names(left),'wrapCell');
  }
  if(!events.rows.length) cell(events.insertRow(),'対象期間内の交代なし');
}

function explain(points,line){
  const reading=id('reading');
  if(!line.length){
    reading.textContent=codingView?'実測がある最初のモデルは '+coding.first+' 公開です。':'この日に比較できる組はありません。';
    return;
  }
  const best=line.at(-1);
  const arrivals=points.filter(p=>p.released===currentDay);
  const releases=[...new Set(arrivals.map(p=>p.label.replace(/ \(.+\)$/,'')))];
  const tag=document.createElement('strong');
  tag.textContent=paired?'設定比較':releases.length?currentDay.slice(5).replace('-','/')+' 公開　'+releases.join('・'):
    selected===0?'期初':currentDay===end?'期間末':'比較日';
  const change=changes(timeline[selected-1]?.points??[],points);
  const info=selected>0&&arrivals.length?'前線入り '+change.entered.length+'設定　｜　':'';
  const lead=xRanges.has(cost)?'全体の最高点':'最高点';
  reading.replaceChildren(tag,info+lead+'　'+qualified(best)+'　'+score(best.score,best)+' / '+amount(best.cost,best));
}

function draw(reset=false,instant=false){
  id('tip').style.opacity=0;
  const current=timeline[selected];
  currentDay=current.day;
  const {points,excluded}=current;
  id('early').classList.toggle('active',sparseStart && selected===0);
  const status=summarize(points,{}).coverage;
  const line=frontier(points);
  const n=points.filter(p=>p.estimated).length;
  text('count',(mixed?'実測 '+(points.length-n)+'　推定 '+n:points.length+'設定')+'　前線 '+line.length+'設定');
  if(mixed){
    const estimated=line.filter(p=>p.estimated).length;
    text('coverageNote',!line.length?'':estimated===0?'前線の全'+line.length+'設定が実測です。':
      estimated===line.length?'前線の全'+line.length+'設定が推定です。':
      '前線の'+line.length+'設定中'+estimated+'設定が推定です。');
  }
  id('count').title='OpenAI '+status.OpenAI+'設定、Anthropic '+status.Anthropic+'設定';
  text('plotTitle',title(metric)+' vs. '+costName());
  explain(points,line);
  text('mHead',codingView?'指数（点）':title(metric));text('cHead',costs[cost][0]+'（'+costs[cost][1]+'）');
  const missing=excluded.filter(e=>!['公開前','50点未満'].includes(e.reason));
  const notYet=excluded.filter(e=>e.reason==='公開前').length;
  const below=excluded.length-missing.length-notYet;
  text('missing','OpenAI '+status.OpenAI+'設定、Anthropic '+status.Anthropic+'設定を採用。'+(status.both?'':'この時点では両社の比較はできません。')+
    (n?' このうち'+n+'設定は両軸ともに独自推定です。':'')+
    (missing.length?' 除外　'+missing.map(e=>e.label+'［'+e.reason+'］').join('、'):incomplete.length||n||codingView?'':' 選択した範囲に欠測なし。')+
    (notYet?' 公開前の'+notYet+'設定は表示していません。':'')+(below?' 50点未満の'+below+'設定を除外。':'')+
    (incomplete.length?' 年間ベンチマークのうち、現行版の総合指数とタスク単価が揃わず全期間で除外した設定は、'+names(incomplete)+'です。':''));
  const tbody=id('details');tbody.replaceChildren();
  for (const p of points.toSorted((a,b)=>a.cost-b.cost||b.score-a.score)){
    const tr=tbody.insertRow();
    cell(tr,sourceLink((p.agent?p.agent+' · ':'')+p.label,p.source),p.agent?'agentLabel':'');cell(tr,p.released??'不明');
    if(indexView||codingView)cell(tr,p.terms?sourceLink(originLabel(p),p.featureSource):originLabel(p));
    cell(tr,score(p.score,p));cell(tr,amount(p.cost,p));
    cell(tr,line.includes(p)?'前線':'—');
    if(line.includes(p))tr.className='hl';
  }
  plot(points,{reset,instant});
  stats();
}

function updateControls(){
  const atEnd=position>=stops.length-1;
  id('prev').disabled=position<=0;
  id('next').disabled=atEnd;
  const action=playing?'一時停止':atEnd?'最初から再生':'再生';
  id('play').title=action;
  id('play').setAttribute('aria-label',action);
  id('playIcon').setAttribute('d',playing?'M4 3h4v14H4zM12 3h4v14h-4z':'M5 2 18 10 5 18Z');
}
function seek(value,reset=false,instant=false) {
  const wasAtStart=position===0;
  position=Math.max(0,Math.min(value,stops.length-1));
  const {index,day}=cursorAt(stops,position);
  const days=calendarOffset(stops,position);
  id('day').value=days;
  id('progress').style.transform='scaleX('+days/Math.max(Number(id('day').max),1)+')';
  if(index!==selected||reset){
    selected=index;
    draw(reset,instant);
    [...id('marks').children].forEach((e,i)=>e.classList.toggle('past',i<=index));
  }
  if(day!==shownDate||reset||wasAtStart!==(position===0)){
    shownDate=day;
    text('date',day);
    id('day').setAttribute('aria-valuetext',day);
    updateControls();
    for (const node of document.querySelectorAll('.historyCursor')) {
      const w=node.ownerSVGElement.viewBox.baseVal.width;
      const x=12+(w-24)*(dateValue(day)-dateValue(firstDay))/Math.max(1,dateValue(end)-dateValue(firstDay));
      node.setAttribute('d','M'+x+' 5V105');
    }
  }
  if(position>=stops.length-1) stopPlay();
}
function stopPlay(){
  playing=false;
  cancelAnimationFrame(clockFrame);
  updateControls();
}
function play(){
  if(paired || stops.length<2) return;
  if(position>=stops.length-1) seek(0,true);
  playing=true;
  updateControls();
  lastFrame=performance.now();
  function advance(now) {
    if(!playing) return;
    const elapsed=Math.min(90,Math.max(0,now-lastFrame));
    lastFrame=now;
    const interval=sparseStart && selected===0?3300:1650;
    seek(position+elapsed*Number(id('speed').value)/interval);
    if(playing) clockFrame=requestAnimationFrame(advance);
  }
  clockFrame=requestAnimationFrame(advance);
}

function configure({autoplay=false,keepDay=false}={}) {
  const resume=keepDay && playing;
  const previousStops=stops;
  const previousPosition=position;
  if(stops) stopPlay();
  const previousCost=cost;
  metric=id('metric').value; cost=id('cost').value; unit=metrics[metric][1];
  const oldDay=shownDate;
  const available=allPoints(end).points;
  mixed=available.some(p=>p.estimated);
  text('limitsTitle',limitLabel()+'と目標を変えてみる');
  text('limitLabel',limitLabel());
  text('bestTitle',limitLabel()+'内での最高点');
  text('minTitle','目標を満たす'+minimum());
  text('quadKey',cost==='minutes'?'短時間・高性能':cost==='tokens'?'少ないトークン・高性能':'低コスト・高性能');
  id('plot').setAttribute('aria-label',costs[cost][0]+'と'+title(metric)+'の散布図');
  id('legend').classList.toggle('mixed',mixed);
  id('observedKey').hidden=id('estimatedKey').hidden=!mixed;
  if(codingView){
    text('summary',(cost==='agentTask'?'APIの従量料金':'1タスクあたりの'+costs[cost][0])+'で比較します。'+
      (mixed?'この集計にも推定値を含みます。ひし形は推定値です。':'実測のあるモデルが登場する前の区間は空白です。'));
  }else if(indexView){
    text('summary',mixed?'この集計にも推定値を含みます。上の表示を「実測のみ」にすると、同じ比較日・予算・目標で再計算します。':
      '現行版で総合指数とタスク単価の両方を確認できた設定が対象です。欠測のため比較に加えられなかったモデルがあります。');
  }
  stops=paired?[asOf]:makeStops(available.map(p=>p.released),start,end,indexView);
  timeline=stops.map(day=>({day,...allPoints(day)}));
  firstDay=stops[0];
  sparseStart=indexView && firstDay===start && stops.length>2 &&
    dateValue(stops[1])-dateValue(start)>90 && timeline[0].points.length<=2;
  let coverage='';
  if(sparseStart) {
    const n=timeline[0].points.length;
    const through=new Date(Date.parse(stops[1])-86400000).toISOString().slice(0,10);
    coverage=through+' までは期初の'+n+'設定のみ。';
    text('earlyCount','比較できるのは期初の'+n+'設定');
    text('nextDate','次の追加は '+stops[1]+' 公開のモデルです。');
  } else if(indexView && id('zoom').checked) {
    coverage='50点以上の設定に限定。';
  }
  text('coverageNote',coverage);
  text('period',paired?asOf:firstDay+' — '+end);
  const first=timeline.find(d=>d.points.length);
  const pts=frontier(first?.points??[]);
  const base=pts[Math.floor((pts.length-1)/2)];
  if(codingView){
    if(!keepDay||previousCost!==cost)id('budget').value=agentBudgets[cost];
    if(!keepDay)id('target').value=50;
  }else if(!keepDay||!indexView){
    id('budget').value=indexView?2:base?.cost??'';
    id('target').value=indexView?55:base?.score??'';
  }
  const span=calendarOffset(stops,stops.length-1);
  id('day').max=span;
  text('from',firstDay);text('until',stops.at(-1));
  id('quarters').replaceChildren(...(span>=340?[3,6,9]:[]).map(months=>{
    const day=new Date(firstDay);
    day.setUTCMonth(day.getUTCMonth()+months);
    const tick=document.createElement('span');
    if(codingView&&months===9){
      day.setTime(Date.parse(coding.first));
      tick.className='boundary';
    }
    tick.textContent=day.toISOString().slice(5,10).replace('-','/')+(tick.className?' 実測対象':'');
    tick.style.left=((day-Date.parse(firstDay))/86400000/span*100)+'%';
    return tick;
  }));
  for(const e of document.querySelectorAll('.transport,#slider,#speed')) e.hidden=stops.length<2;
  id('marks').replaceChildren(...stops.map((d,i)=>{
    const tick=document.createElement('i');
    if(codingView&&d===coding.first)tick.className='boundary';
    tick.style.left=(calendarOffset(stops,i)*100/Math.max(span,1))+'%';
    tick.title=d;
    return tick;
  }));
  const run=autoplay && !reducedMotion.matches && stops.length>1;
  let pos=run?0:stops.length-1;
  if(keepDay && previousStops.join()===stops.join()) {
    pos=previousPosition;
  } else if(keepDay && oldDay){
    pos=releasePosition(stops,dateValue(oldDay)-dateValue(firstDay));
  }
  showEvents();
  seek(pos,true,true);
  if(run || (resume && pos<stops.length-1)) play();
}
function setupPool(){
  imputation=codingView||indexView&&report.validation?id('method').value:'none';
  if(codingView){pool=coding.rows;incomplete=[];return;}
  pool=report.rows.filter(r=>r.day===asOf && (!sample || (paired?r.pairSample:indexView?
    r.indexSource||r.releaseSample||r.pairSample:r.releaseSample)));
  incomplete=indexView?pool.filter(r=>(!Number.isFinite(r.scores[intelligence])||!Number.isFinite(r.prices.task)) &&
    !r.estimates?.[imputation]):[];
  if(incomplete.length) pool=pool.filter(r=>!incomplete.includes(r));
}

function redrawRange(){
  id('tip').style.opacity=0;
  const points=timeline[selected].points;
  explain(points,frontier(points));
  plot(points,{reset:true,instant:true});
}

function syncRange(axis,range){
  const unit=cost==='minutes'?'分':cost==='tokens'?'M':'USD';
  text('rangeUnit',unit);
  id('rangeUnit').title=costs[cost][1];
  id('xError').hidden=true;
  for(const [k,key] of [['Min','min'],['Max','max']]){
    const field=id('x'+k),slider=id('x'+k+'Slider');
    field.removeAttribute('aria-invalid');
    if(field!==document.activeElement||field.valueAsNumber!==range[key])field.value=range[key]??'';
    field.placeholder=String(Number(axis[key].toPrecision(4)));
    slider.value=Math.round(1000*axis.sliderPosition(axis[key]));
    slider.setAttribute('aria-valuetext',(field.value||field.placeholder)+' '+unit);
  }
  id('xFill').style.left=(id('xMinSlider').valueAsNumber/10)+'%';
  id('xFill').style.right=(100-id('xMaxSlider').valueAsNumber/10)+'%';
}

function setRange(range){
  if(range.min==null&&range.max==null)xRanges.delete(cost);
  else xRanges.set(cost,range);
  redrawRange();
}

function inputRange(e){
  const lower=id('xMin'),upper=id('xMax');
  const min=lower.value===''?null:lower.valueAsNumber;
  const max=upper.value===''?null:upper.valueAsNumber;
  let error='';
  if(lower.validity.badInput||upper.validity.badInput)error='数値を入力してください。';
  else if(min!=null&&min<0)error='下限は0以上で指定してください。';
  else if(scene.axis.log&&min===0)error='対数軸の下限には0より大きい値を指定するか、線形を選んでください。';
  else if(max!=null&&max<=(min??0))error='上限は下限より大きくしてください。';
  else if([min,max].some(v=>v>0&&(v<1e-100||v>1e100))||
    (min!=null&&max!=null&&max-min<max*1e-9))error='目盛りを表示できません。範囲を調整してください。';
  if(error){
    text('xError',error);
    id('xError').hidden=false;
    e.target.setAttribute('aria-invalid','true');
    return;
  }
  setRange({min,max});
}

function dragRange(e){
  const lower=e.target===id('xMinSlider');
  const other=id(lower?'xMaxSlider':'xMinSlider').valueAsNumber;
  const step=lower?Math.min(e.target.valueAsNumber,other-1):Math.max(e.target.valueAsNumber,other+1);
  const value=Number(scene.axis.sliderValue(step/1000).toPrecision(5));
  const range={...xRanges.get(cost)};
  if(lower)range.min=step<=0?null:value;
  else range.max=step>=1000?null:value;
  if(range.min!=null&&range.max!=null&&range.min>=range.max)return syncRange(scene.axis,xRanges.get(cost));
  setRange(range);
}

function chooseMode(autoplay=false){
  paired=id('mode').value==='pair';
  indexView=id('mode').value==='index';
  codingView=id('mode').value==='coding';
  options('method',codingView?[['expanded','実測＋推定'],['direct','二段階の推定を除外'],['none','実測のみ']]:
    [['expanded','実測＋推定（最大4指標）'],['basic','実測＋推定（3指標）'],['none','実測のみ']]);
  setupPool();
  id('estimateNotes').hidden=id('compareDay').hidden=!indexView||!report.validation;
  id('methodBox').hidden=!codingView&&id('estimateNotes').hidden;
  id('agentNotes').hidden=id('agentJump').hidden=!codingView;
  id('audit').hidden=!sample||codingView;
  id('originHead').hidden=!indexView&&!codingView;
  text('openaiKey',codingView?'Codex':'OpenAI');
  text('anthropicKey',codingView?'Claude Code':'Anthropic');
  text('companyLabel',codingView?'エージェント別の前線':'会社別の前線');
  const metricKeys=codingView?['coding']:sample?(indexView?[intelligence]:paired?[intelligence,'terminalbench_v4_1','frontiercode_v2_0','automationbench_aa','hle_diamond']:['hle','aa_lcr','critpt','gpqa_diamond']):Object.keys(metrics);
  const costKeys=codingView?agentAxes:sample?(indexView?['task']:paired?['task','output','input','blended','cache','write','workload']:['output','input','blended','workload']):Object.keys(costs);
  const available=metricKeys.filter(k=>pool.some(p=>Number.isFinite(p.scores[k])));
  const usable=costKeys.filter(k=>pool.some(p=>Number.isFinite(p.prices[k])));
  if(!available.length||!usable.length) throw Error('No matching AA columns');
  options('metric',available.map(k=>[k,title(k)]));
  options('cost',usable.map(k=>[k,costs[k][0]]));
  id('metricBox').hidden=available.length===1;
  id('costBox').hidden=usable.length===1;
  id('zoomBox').hidden=!indexView;
  text('scope',codingView?'AA v'+coding.version+'（2026年11月版）　'+asOf+' 時点の評価でモデル公開順に再現。'+coding.first+' より前は推定のみ。':
    paired?'AA v'+version+'　GPT-6.3 Astra と Claude Fable 5.2 の推論設定別比較。Fable は標準のフォールバックを含みます。':
    (indexView?'AA v'+version+'　':'')+asOf+' 時点の評価と単価で公開順に再現。過去の値下げや提供終了は反映していません。');
  if(!indexView)text('summary',paired?'直近2モデルの推論設定に限定した比較です。':'上の図で選んだ評価と単価で、期間中の公開モデルを比べます。');
  text('pairSource',codingView?'実測のリンクはAAのエージェント比較表、推定のリンクは基礎データの出典です。※ は入力した総合指数が学習範囲外の設定です。価格やエージェントの版は公開日当時と異なる場合があります。判定には丸め前の値を使っています。':
    indexView?'モデル名からAAの出典を開けます。gpt-oss-120b は公開ウェイトのモデルで、AAのモデルページにある推論費用を採用しています。同じ費用・同じ得点の設定は図でまとめ、表には個別に掲載しています。':
    paired?'出典リンクはAAの比較表です。再訪時に選択モデルや測定値が更新されている場合があります。':'出典リンクはAAの個別モデルページです。空欄はゼロとして扱いません。');
  configure({autoplay});
}
text('stamp',sample?'Artificial Analysis　公開資料の一部を集計':'AA API  ·  評価版 v'+version);
if(report.validation){
  document.title='性能とコストの最前線｜実測と推定｜OpenAI・Anthropic';
  showEstimates();
}
const modes=[];
if(coding){
  document.title='Coding Agent Index｜Codex・Claude Code｜性能とコストの最前線';
  showAgentNotes();
  modes.push(['coding','Coding Agent Index']);
}
if(sample&&report.rows.some(r=>r.indexSource)) modes.push(['index','総合指数とタスク単価']);
modes.push(['release',sample?'過去1年のベンチマーク':'公開順で比較']);
if(sample&&report.rows.some(r=>r.pairSample)) modes.push(['pair','直近2モデルの推論設定']);
options('mode',modes);
id('mode').onchange=()=>chooseMode(true);
id('xScale').onchange=e=>{
  preferredScale=e.target.value;
  redrawRange();
};
for(const field of [id('xMin'),id('xMax')]){
  field.oninput=inputRange;
  field.onkeydown=e=>{
    if(e.key==='Escape')syncRange(scene.axis,xRanges.get(cost)??{});
    if(e.key==='Enter')field.blur();
  };
}
id('xMinSlider').oninput=id('xMaxSlider').oninput=dragRange;
id('xReset').onclick=()=>setRange({});
id('method').onchange=()=>{stopPlay();setupPool();configure({keepDay:true});};
id('metric').onchange=id('cost').onchange=id('zoom').onchange=()=>configure({keepDay:true});
id('day').onpointerdown=stopPlay;
id('day').oninput=()=>{
  stopPlay();
  seek(releasePosition(stops,Math.round(id('day').valueAsNumber)));
};
id('day').onkeydown=e=>{
  if(['ArrowLeft','ArrowDown','ArrowRight','ArrowUp'].includes(e.key)){
    e.preventDefault();
    stopPlay();
    const step=['ArrowLeft','ArrowDown'].includes(e.key)?-1:1;
    seek(releasePosition(stops,dateValue(shownDate)-dateValue(firstDay)+step));
  }
};
id('play').onclick=()=>playing?stopPlay():play();
id('prev').onclick=()=>{stopPlay();seek(Math.ceil(position)-1);};
id('next').onclick=()=>{stopPlay();seek(Math.floor(position)+1);};
id('byCompany').onchange=id('labels').onchange=()=>plot(timeline[selected].points,{instant:true});
id('budget').oninput=id('target').oninput=stats;
reducedMotion.addEventListener('change',()=>{if(reducedMotion.matches)stopPlay();});
let resizeFrame;
window.addEventListener('resize',()=>{
  cancelAnimationFrame(resizeFrame);
  resizeFrame=requestAnimationFrame(()=>seek(position,true,true));
});
chooseMode(true);
