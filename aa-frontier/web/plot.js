// Reuse the SVG scene throughout a replay. Axes never rescale between releases.
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
let scene, animationFrame;
let preferredScale='log';
const xRanges=new Map();

function costName() {
  if(cost==='minutes')return 'Time per Task';
  if(cost==='tokens')return 'Tokens per Task';
  return cost==='task'||cost==='agentTask'?'Cost per Task':costs[cost][0];
}

function createScene() {
  const root=id('plot');
  const small=root.clientWidth<650;
  const height=small?365:Math.round(Math.max(320,Math.min(innerHeight*.53,550)));
  const width=graph(root,height);
  const left=small?47:66, right=width-(small?13:23), top=16, bottom=height-51;
  const bounds={left,top,right,bottom};
  const domain=codingView?allPoints(end,'expanded').points:timeline.at(-1).points;
  const saved=xRanges.get(cost)??{};
  const range=preferredScale==='log'&&saved.min===0?{...saved,min:null}:saved;
  const axis=horizontalAxis(domain.map(p=>p.cost),preferredScale,right-left,range);
  const {log,supportsLog,ticks,position}=axis;
  syncRange(axis,range);
  id('scaleLog').disabled=!supportsLog;
  id('scaleLog').checked=log;
  id('scaleLinear').checked=!log;
  id('logChoice').title=supportsLog?'等しい倍率を同じ間隔で表示':'すべての値が正のときに選択できます';
  const scores=domain.length?domain.map(p=>p.score):[0,1];
  const lo=Math.min(...scores), hi=Math.max(...scores);
  const coarse=(hi-lo || Math.max(hi/5,1))/(small?7:10);
  const scale=10**Math.floor(Math.log10(coarse));
  const step=[1,2,2.5,5,10].find(n=>n*scale>=coarse)*scale;
  const low=lo>=0 && lo<step?0:Math.floor((lo-step*.35)/step)*step;
  const high=Math.ceil((hi+step*.48)/step)*step;
  const x=n=>left+(right-left)*position(n);
  const y=n=>bottom-(bottom-top)*(n-low)/(high-low);
  const tick=(xx,yy,v,anchor='middle',cls='')=>svg(root,'text',{x:xx,y:yy,'text-anchor':anchor,class:cls},v);
  const mark=d=>svg(root,'path',{d,stroke:'var(--rule-2)',fill:'none'});
  const midX=(left+right)/2, midY=(top+bottom)/2;
  svg(root,'rect',{x:left,y:top,width:midX-left,height:midY-top,fill:'var(--favorable)'});
  svg(root,'rect',{x:midX,y:midY,width:right-midX,height:bottom-midY,fill:'var(--opposite)'});
  const grid=svg(root,'g',{class:'grid','aria-hidden':'true'});
  for(let i=0;i<=Math.round((high-low)/step);i++) {
    const v=low+i*step, yy=y(v);
    svg(grid,'line',{x1:left,x2:right,y1:yy,y2:yy,class:i===0?'axis':'','data-y':fmt(v)});
    mark('M'+(left-4)+' '+yy+'h4');
    tick(left-12,yy+4,fmt(v),'end');
  }
  const placed=[];
  for(const v of ticks) {
    const value=Number(v.toPrecision(axis.custom?10:4));
    const xx=x(v), text=cost==='minutes'?value+'分':cost==='tokens'?value+'M':'$'+value, half=text.length*3.7;
    const tx=Math.max(half+2,Math.min(xx,width-half-2));
    if(placed.some(([u,w])=>Math.abs(tx-u)<w+half+13)) continue;
    const major=log&&Number.isInteger(Math.log10(value));
    svg(grid,'line',{x1:xx,x2:xx,y1:top,y2:bottom,class:value===0?'axis':major?'major':'','data-x':value});
    mark('M'+xx+' '+bottom+'v4');
    tick(tx,bottom+20,text);
    placed.push([tx,half]);
  }
  const scoreLabel=(small?'':metric==='artificial_analysis_intelligence_index'?'Artificial Analysis ':'')+title(metric)+(unit==='点'?'':' ('+unit+')');
  tick(0,0,scoreLabel,'middle','axisLabel').setAttribute('transform','translate(13 '+midY+') rotate(-90)');
  const axisUnit=cost==='minutes'?'分':cost==='tokens'?'M = 100万':cost==='task'||cost==='agentTask'?'USD':costs[cost][1];
  tick(midX,bottom+44,costName()+' ('+axisUnit+(log?', 対数軸':', 線形軸')+')','middle','axisLabel');
  const lines=['all','OpenAI','Anthropic'].map((name,i)=>({
    name, vertices:[],
    node:svg(root,'polyline',{class:'frontier',stroke:i?hue({creator:name}):'var(--ink-2)',fill:'none',
      'stroke-width':i?1.7:2.35,'stroke-linecap':'round','stroke-linejoin':'round','stroke-dasharray':i?'5 5':'0.1 6'})
  }));
  const leaders=svg(root,'g',{'pointer-events':'none',stroke:'var(--rule-2)','stroke-width':.85});
  const dots=svg(root,'g',{}), labels=svg(root,'g',{'pointer-events':'none'});
  const empty=svg(root,'text',{x:midX,y:midY,'text-anchor':'middle',class:'empty'});
  const ctx=document.createElement('canvas').getContext('2d');
  ctx.font=(small?'500 11px ':'500 12px ')+getComputedStyle(root).fontFamily;
  text('caption',(axis.custom?'前線と集計には表示範囲外の設定も含みます。':paired?'':'公開間隔の長い期間は早送りします。')+'点線はパレート最適な点を結びます。'+
    (mixed?'推定を含む前線は参考値です。':'')+'緑は両軸の中央から左上の領域です。'+
    (cost==='agentTask'?'単価はAPI従量課金の平均で、月額料金は含みません。':
      cost==='minutes'?'時間は1タスクの実行にかかった平均の分数です。':
      cost==='tokens'?'入出力の合計はキャッシュ読取を含み、1Mは100万トークンです。':
      cost==='workload'?'費用は通常入力1万＋課金対象出力1,000トークンで試算。':
      cost==='task'?'費用はAA総合評価の1タスクあたり加重平均です。':
      cost==='blended'?'混合比率はキャッシュ読取7・通常入力2・出力1です。':''));
  return {x,y,axis,small,bounds,ctx,lines,leaders,dots,labels,empty,marks:new Map()};
}

function diamond(parent,x,y,r,color){
  return svg(parent,'path',{d:'M0 -1L1 0L0 1L-1 0Z',fill:'var(--surface)',stroke:color,
    'stroke-width':1.8,'vector-effect':'non-scaling-stroke',transform:'translate('+x+' '+y+') scale('+r*1.2+')'});
}

function newMark(group) {
  const {x,y,points,key}=group;
  const p=points[0],color=hue(p),estimated=!!p.estimated;
  const g=svg(scene.dots,'g',{class:'model',transform:'translate('+x+' '+y+')'});
  if(indexView||codingView)g.dataset.kind=estimated?'estimated':'observed';
  const pulse=svg(g,'circle',{r:0,fill:color,'pointer-events':'none',opacity:0});
  const dot=estimated?diamond(g,0,0,0,color):svg(g,'circle',{r:0,fill:color,stroke:'var(--surface)','stroke-width':1.2});
  const hit=svg(g,'circle',{r:8,fill:color,'fill-opacity':0});
  const message=(indexView||codingView?originLabel(p)+'　':'')+(p.agent?p.agent+' · ':'')+
    points.map(label).join('  /  ')+'\n'+score(p.score,p)+'  ·  '+amount(p.cost,p)+
    (codingView?' / タスク':'  ·  '+costs[cost][1])+(p.extrapolated?'　※ 学習範囲外':'');
  const mark={key,g,pulse,dot,hit,message,estimated,radius:0,opacity:0,lx:0,ly:0,alpha:0,
    tag:svg(scene.labels,'text',{class:'direct',opacity:0}),
    leader:svg(scene.leaders,'line',{x1:x,y1:y,opacity:0})};
  setTip(hit,message,()=>text('reading',hit.getAttribute('aria-label')));
  hit.addEventListener('click',stopPlay);
  return mark;
}

function plot(points,{reset=false,instant=false}={}) {
  cancelAnimationFrame(animationFrame);
  if(reset || !scene) scene=createScene();
  const {x,y,axis,small,ctx,bounds,lines,marks}=scene;
  const visible=points.filter(p=>p.cost>=axis.min&&p.cost<=axis.max);
  text('xShown','表示 '+visible.length+' / '+points.length+' 設定');
  scene.empty.style.display=visible.length?'none':'';
  if(!visible.length)scene.empty.textContent=points.length?'指定範囲に該当する設定はありません':
    codingView?'この日は実測の対象モデルがありません':'この日の対象設定はありません';
  const line=frontier(points), front=new Set(line);
  for(const series of lines) {
    const pts=series.name==='all'?line:id('byCompany').checked?frontier(points.filter(p=>p.creator===series.name)):[];
    const next=clipFrontier(pts.map(p=>[x(p.cost),y(p.score)]),bounds.left,bounds.right);
    series.tween=lineTween(series.vertices,next);
    series.entering=!series.vertices.length;
  }
  const groups=new Map();
  for(const p of visible){
    const key=p.cost+'/'+p.score;
    if(!groups.has(key)) groups.set(key,{x:x(p.cost),y:y(p.score),points:[],key,front:front.has(p)});
    groups.get(key).points.push(p);
  }
  const nodes=[...groups.values()].sort((a,b)=>Number(b.front)-Number(a.front)||a.y-b.y);
  for(const [key,m] of marks) {
    const group=groups.get(key);
    if(group && group.points.length===m.size) continue;
    m.g.remove(); m.tag.remove(); m.leader.remove(); marks.delete(key);
  }
  const labelMode=id('labels').value;
  for(const node of nodes){
    const p=node.points[0];
    const name=small?compactName(p):label(p);
    node.name=name+(node.points.length>1?' +'+(node.points.length-1):'');
    node.width=Math.ceil(ctx.measureText(node.name).width)+7;
    node.hide=labelMode==='none'||(!node.front && (labelMode==='front'||(small&&nodes.length>12)));
  }
  const boxes=placeLabels(nodes,bounds);
  const moves=[];
  for(const node of nodes.toReversed()) {
    const {key,points:members,front:onLine,x:cx,y:cy}=node;
    const entered=!marks.has(key);
    const m=marks.get(key)??newMark(node);
    m.size=members.length;
    marks.set(key,m);
    const box=boxes.get(key);
    const destX=box?box.x+3:m.lx, destY=box?box.y+12:m.ly;
    const prevX=m.alpha?m.lx:destX, prevY=m.alpha?m.ly:destY;
    const prevAlpha=m.alpha, prevR=m.radius, prevO=m.opacity;
    const r=small?(onLine?5:4):(onLine?6.4:5.4), o=onLine||m.estimated?1:.81;
    m.tag.textContent=node.name;
    m.tag.style.fontWeight=onLine?'500':'400';
    m.g.dataset.front=String(onLine);
    m.hit.setAttribute('aria-label',m.message+(onLine?'  ·  前線':''));
    m.dot.setAttribute('stroke-width',m.estimated?2.1:onLine?1.25:1);
    if(onLine||m.estimated) scene.dots.append(m.g);
    const connector=box && Math.abs(destY-4-cy)>18;
    if(connector){
      m.leader.setAttribute('x2',Math.min(box.x+box.width-3,Math.max(box.x+3,cx)));
      m.leader.setAttribute('y2',destY+(destY<cy?3:-13));
    }
    if(!entered) m.pulse.setAttribute('opacity',0);
    const stationary=prevX===destX && prevY===destY && Boolean(box)===Boolean(prevAlpha) &&
      (prevAlpha===0 || prevAlpha===1);
    if(!entered && stationary && prevR===r && prevO===o) continue;
    moves.push((t,u)=>{
      m.radius=prevR+(r-prevR)*t;
      m.opacity=prevO+(o-prevO)*t;
      if(m.estimated)m.dot.setAttribute('transform','scale('+m.radius*1.2+')');
      else m.dot.setAttribute('r',m.radius);
      m.dot.setAttribute('opacity',m.opacity);
      if(entered) {
        m.pulse.setAttribute('r',r+u*20);
        m.pulse.setAttribute('opacity',.24*(1-u)**2);
      }
      m.alpha=prevAlpha+(Number(Boolean(box))-prevAlpha)*t;
      m.lx=prevX+(destX-prevX)*t;
      m.ly=prevY+(destY-prevY)*t;
      m.tag.setAttribute('opacity',m.alpha);
      m.tag.setAttribute('x',m.lx);
      m.tag.setAttribute('y',m.ly);
      m.leader.setAttribute('opacity',connector ? .65*t : 0);
    });
  }
  const startTime=performance.now();
  const duration=instant||reducedMotion.matches?0:Math.min(1250,940/Number(id('speed').value));
  function paint(now) {
    const u=duration?Math.max(0,Math.min(1,(now-startTime)/duration)):1;
    const t=u*u*(3-2*u);
    for(const series of lines) {
      series.vertices=series.tween(t);
      series.node.setAttribute('points',series.vertices.map(v=>v.join(',')).join(' '));
      series.node.setAttribute('opacity',series.entering?t:1);
    }
    for(const move of moves) move(t,u);
    if(u<1) animationFrame=requestAnimationFrame(paint);
  }
  paint(startTime);
}
