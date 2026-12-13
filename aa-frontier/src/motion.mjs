// Playback advances between releases. The slider always uses elapsed calendar days.
export function makeStops(releases, start, end, trim) {
  const valid = releases.filter(d => d && d <= end).map(d => d < start ? start : d);
  return [...new Set([...(trim && valid.length ? [] : [start]), ...valid, end])].sort();
}

export function cursorAt(stops, value) {
  const pos = Math.max(0, Math.min(value, stops.length - 1));
  const index = Math.floor(pos), here = stops[index];
  if (pos === index) return {index, day:here};
  const from = Date.parse(here), span = Date.parse(stops[index+1]) - from;
  return {index, day:new Date(from + Math.round(span * (pos-index))).toISOString().slice(0,10)};
}

export function calendarOffset(stops, position) {
  const pos=Math.max(0,Math.min(position,stops.length-1));
  const i=Math.floor(pos), here=Date.parse(stops[i]);
  const span=pos===i?0:Date.parse(stops[i+1])-here;
  return (here-Date.parse(stops[0])+span*(pos-i))/86400000;
}

export function releasePosition(stops, offset) {
  const date=Date.parse(stops[0])+Math.max(0,offset)*86400000;
  const i=stops.findLastIndex(d=>Date.parse(d)<=date);
  if(i===stops.length-1) return i;
  const start=Date.parse(stops[i]);
  return i+(date-start)/(Date.parse(stops[i+1])-start);
}

// Sample both polylines at the union of their bends. Clamp past either end so the
// new frontier grows from its previous endpoints and unchanged segments stay fixed.
export function lineTween(from, to) {
  if (!from.length || !to.length) return () => to;
  const xs = [...new Set([...from,...to].map(p=>p[0]))].sort((a,b)=>a-b);
  function sample(line) {
    let i=0;
    return xs.map(x=>{
      while (i+1<line.length && line[i+1][0]<=x) i++;
      const [a,b]=line[i], next=line[i+1];
      if (!next || a>=x) return [a,b];
      return [x,b+(next[1]-b)*(x-a)/(next[0]-a)];
    });
  }
  const a=sample(from), b=sample(to);
  return progress => {
    if (progress<=0) return from;
    if (progress>=1) return to;
    return a.map(([x,y],i)=>[x+(b[i][0]-x)*progress, y+(b[i][1]-y)*progress])
      .filter(([x,y],i,arr)=>!i || x!==arr[i-1][0] || y!==arr[i-1][1]);
  };
}

function tickStep(span,width){
  const target=span/Math.min(12,Math.max(3,Math.floor(width/80)));
  const unit=10**Math.floor(Math.log10(target));
  return [1,2,2.5,5,10].map(m=>m*unit).reduce((a,b)=>Math.abs(a-target)<=Math.abs(b-target)?a:b);
}

// The slider spans the full replay. Only the chart's display window is rescaled.
export function horizontalAxis(values,choice,width,range={}){
  const supportsLog=values.length>0 && values.every(v=>v>0);
  const log=choice==='log'&&supportsLog;
  const transform=log?Math.log10:v=>v;
  let fullMin=0,fullMax;
  if(log){
    const lo=Math.log10(Math.min(...values)),hi=Math.log10(Math.max(...values));
    const pad=Math.max((hi-lo)*.045,(.5-(hi-lo))/2);
    fullMin=10**(lo-pad);
    fullMax=10**(hi+pad);
  }else{
    const cap=(Math.max(0,...values)||1)*1.04, step=tickStep(cap,width);
    fullMax=Math.ceil(cap/step)*step;
  }
  const custom=range.min!=null||range.max!=null;
  let min=range.min??fullMin, max=range.max??fullMax;
  if(range.min==null&&max<=min)min=log?max/10:0;
  if(range.max==null&&min>=max)max=min*(log?10:1.25);
  const from=transform(min),to=transform(max);
  if(!Number.isFinite(from)||!Number.isFinite(to)||min<0||to<=from)throw Error('Invalid horizontal range');
  const start=transform(Math.min(fullMin,min)),end=transform(Math.max(fullMax,max));
  const ticks=new Set([range.min,range.max].filter(v=>v!=null));
  if(log){
    // Prefer powers of ten, then 2 and 5. Use finer divisions for narrow windows.
    for(const m of [1,2,5,3,7,4,6,8,9]){
      for(let k=Math.floor(from);k<=Math.floor(to);k++){
        const value=Number((m*10**k).toPrecision(12));
        if(value>=min&&value<=max)ticks.add(value);
      }
    }
  }
  if(!log||to-from<.45){
    const step=tickStep(max-min,width),first=Math.ceil(min/step);
    for(let i=0;i<=Math.ceil((max-min)/step);i++){
      const value=Number(((first+i)*step).toPrecision(12));
      if(value>=min&&value<=max)ticks.add(value);
    }
  }
  return {log,supportsLog,min,max,custom,ticks:[...ticks],
    position:v=>(transform(v)-from)/(to-from),
    sliderPosition:v=>(transform(v)-start)/(end-start),
    sliderValue:t=>log?10**(start+t*(end-start)):start+t*(end-start)};
}

// Crop after finding the frontier so a cheaper model outside the view still dominates.
export function clipFrontier(vertices,left,right){
  const result=[];
  for(let i=0;i<vertices.length;i++){
    const [x,y]=vertices[i];
    if(i){
      const [a,b]=vertices[i-1];
      for(const edge of [left,right]){
        if(a<edge&&edge<x)result.push([edge,b+(edge-a)/(x-a)*(y-b)]);
      }
    }
    if(x>right)break;
    if(x>=left)result.push(vertices[i]);
  }
  return result;
}

// Nodes are already ordered by priority. Unplaced names remain in the tooltip and table.
export function placeLabels(nodes, {left,top,right,bottom}) {
  const occupied=nodes.map(p=>({x:p.x-7,y:p.y-7,width:14,height:14}));
  const labels=new Map();
  const height=16;
  const line=nodes.filter(n=>n.front).sort((a,b)=>a.x-b.x);
  function cutsLine(u,v,w) {
    return line.some((b,i)=>{
      if (!i) return false;
      const a=line[i-1];
      if (b.x<u || a.x>u+w) return false;
      const y=x=>a.y+(b.y-a.y)*(x-a.x)/(b.x-a.x || 1);
      return y(Math.max(a.x,u))>=v-1 && y(Math.min(b.x,u+w))<=v+height+1;
    });
  }
  for(const {x,y,key,width,hide,front} of nodes) {
    if(hide || width>right-left) continue;
    const beside=x+10, before=x-width-10, center=x-width/2;
    const candidates=front?[[before,y-18],[beside,y+2],[beside,y-18],[before,y+2],
      [center,y-26],[center,y+10],[beside,y-9],[before,y-9]]:
      [[beside,y-9],[before,y-9],[beside,y-19],[before,y-19],
        [beside,y+2],[before,y+2],[center,y-26],[center,y+10]];
    for(const dy of [-32,16,-44,28]) {
      for(const dx of [x+6,x-width-6,center]) candidates.push([dx,y+dy]);
    }
    let best;
    for(const [sx,sy] of candidates) {
      const u=Math.max(left,Math.min(sx,right-width));
      if(sy<top || sy+height>bottom || occupied.some(b=>
        u<b.x+b.width+2 && u+width+2>b.x && sy<b.y+b.height && sy+height>b.y)) continue;
      const box={x:u,y:sy,width,height};
      if (!cutsLine(u,sy,width)) { best=box; break; }
      if (front) best??=box;
    }
    if (best) {
      occupied.push(best);
      labels.set(key,best);
    }
  }
  return labels;
}
