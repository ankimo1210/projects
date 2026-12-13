import test from 'node:test';
import assert from 'node:assert/strict';
import { makeStops, cursorAt, lineTween, placeLabels, calendarOffset, releasePosition, horizontalAxis, clipFrontier } from '../src/motion.mjs';

test('a user-selected window keeps its exact limits on both scales and handles narrow spans',()=>{
  for(const choice of ['log','linear']){
    for(const [min,max] of [[.1,10],[1.22,1.23],[.000035,.000036],[5,6]]){
      const axis=horizontalAxis([.005,26.54],choice,970,{min,max});
      assert.equal(axis.position(min),0);
      assert.equal(axis.position(max),1);
      assert.deepEqual(axis.ticks.slice(0,2),[min,max]);
      assert.ok(axis.ticks.length>2&&axis.ticks.every(v=>v>=min&&v<=max));
      assert.equal(new Set(axis.ticks).size,axis.ticks.length);
      const middle=choice==='log'?Math.sqrt(min*max):(min+max)/2;
      assert.ok(Math.abs(axis.position(middle)-.5)<1e-10);
      for(const value of [min,max])assert.ok(Math.abs(axis.sliderValue(axis.sliderPosition(value))-value)<1e-10);
    }
    for(const range of [{min:1},{max:.01},{min:50},{max:1e-5}]){
      const axis=horizontalAxis([.1,10],choice,300,range);
      assert.ok(axis.min<axis.max);
      if(range.min!=null)assert.equal(axis.min,range.min);
      if(range.max!=null)assert.equal(axis.max,range.max);
    }
  }
  assert.equal(horizontalAxis([1,3],'linear',500,{min:0,max:1}).position(0),0);
});

test('clipping a frontier intersects edges and keeps only the visible polyline',()=>{
  const line=[[10,90],[30,50],[50,40],[50,40],[80,10]];
  assert.deepEqual(clipFrontier(line,20,60),[[20,70],[30,50],[50,40],[50,40],[60,30]]);
  assert.deepEqual(clipFrontier(line,32,36),[[32,49],[36,47]]);
  assert.deepEqual(clipFrontier(line,30,50),[[30,50],[50,40],[50,40]]);
  assert.deepEqual(clipFrontier(line,82,90),[]);
  assert.deepEqual(clipFrontier([],20,60),[]);
});

test('the same data can use equal distances for ratios or equal distances for differences',()=>{
  const values=[0.1,1,10,44.22];
  const log=horizontalAxis(values,'log',1080);
  const linear=horizontalAxis(values,'linear',1080);
  assert.ok(log.log && !linear.log);
  assert.ok(Math.abs(log.position(10)+log.position(.1)-2*log.position(1))<1e-12);
  assert.equal(linear.position(0),0);
  assert.equal(linear.position(10),2*linear.position(5));
  assert.ok(linear.position(44.22)<1);
  assert.ok(log.ticks.includes(.1)&&log.ticks.includes(1)&&log.ticks.includes(10));
  assert.ok(horizontalAxis(values,'linear',280).ticks.length<linear.ticks.length);
  for(const axis of [linear,log]){
    assert.ok([...axis.ticks,...values].every(v=>axis.position(v)>=0&&axis.position(v)<=1));
  }
});

test('zero costs force a linear scale and flat or empty domains have finite distinct ticks',()=>{
  for(const values of [[],[0],[0,3],[.00025],[7,7],[1.01,1.02]]){
    for(const choice of ['linear','log']){
      const axis=horizontalAxis(values,choice,330);
      assert.equal(axis.log,choice==='log'&&values.length>0&&!values.includes(0));
      assert.ok(axis.ticks.length>=2);
      assert.equal(new Set(axis.ticks).size,axis.ticks.length);
      assert.ok([...values,...axis.ticks].every(v=>Number.isFinite(axis.position(v))));
    }
  }
});

test('a calendar-year slider preserves every day including gaps and adjacent releases', () => {
  const stops=makeStops(['2025-08-05','2025-10-15','2026-07-09','2026-09-28','2026-09-29','2026-12-11'],
    '2025-12-12','2026-12-12',true);
  assert.equal(stops[0],'2025-12-12');
  assert.equal(calendarOffset(stops,1),209);
  assert.equal(calendarOffset(stops,stops.length-1),365);
  for(let day=0;day<=365;day++) {
    const position=releasePosition(stops,day);
    assert.ok(Math.abs(calendarOffset(stops,position)-day)<1e-8);
    const date=new Date(Date.parse(stops[0])+day*86400000).toISOString().slice(0,10);
    assert.equal(cursorAt(stops,position).day,date);
    assert.equal(cursorAt(stops,position).index,stops.findLastIndex(s=>s<=date));
  }
  assert.equal(releasePosition(stops,-1),0);
  assert.equal(releasePosition(stops,400),stops.length-1);
  assert.equal(releasePosition(['2026-12-12'],0),0);
  assert.equal(calendarOffset(['2026-12-12'],0),0);
});

test('replay the observed releases, no movement before a launch', () => {
  const days=makeStops(['2026-09-22','2026-09-03','2026-09-22','2026-12-30',null],
    '2025-12-12','2026-12-12',true);
  assert.deepEqual(days,['2026-09-03','2026-09-22','2026-12-12']);
  assert.deepEqual(cursorAt(days,0.999), {index:0, day:'2026-09-21'});
  assert.deepEqual(cursorAt(days,1), {index:1, day:'2026-09-22'});
  assert.deepEqual(cursorAt(days,4), {index:2, day:'2026-12-12'});
  assert.deepEqual(cursorAt(['2026-12-12'],0), {index:0, day:'2026-12-12'});
  assert.deepEqual(makeStops(['2025-10-01','2026-03-11'],'2025-12-12','2026-12-12',false),
    ['2025-12-12','2026-03-11','2026-12-12']);
});

test('line morph preserves the vertices, including stationary regions and equal coordinates', () => {
  const from=[[10,10],[30,5],[50,1]], to=[[0,15],[10,10],[10,10],[20,5],[50,1]];
  const interpolate=lineTween(from,to);
  assert.deepEqual(interpolate(0),from);
  assert.deepEqual(interpolate(1),to);
  const mid=interpolate(0.5);
  assert.deepEqual(mid[0],[5,12.5]);
  assert.ok(mid.some(([x,y])=>x===10 && y===10));
  assert.deepEqual(mid.at(-1),[50,1]);
  assert.ok(mid.flat().every(Number.isFinite));
  assert.deepEqual(lineTween([],to)(0.7),to);
  assert.deepEqual(lineTween([[2,9]],[[4,1]])(0.5),[[3,5]]);
});

test('dense labels stay in bounds and do not cover dots or other names', () => {
  const nodes=Array.from({length:15},(_,i)=>({x:80+i*3,y:50,width:55,key:i}));
  const boxes=placeLabels(nodes,{left:2,top:0,right:212,bottom:100});
  assert.ok(boxes.size>2 && boxes.has(0));
  for(const b of boxes.values()){
    assert.ok(b.x>=2 && b.x+b.width<=212 && b.y>=0 && b.y+b.height<=100);
    for(const a of boxes.values()) if(a!==b)
      assert.ok(a.x>=b.x+b.width||a.x+a.width<=b.x||a.y>=b.y+b.height||a.y+a.height<=b.y);
    for(const p of nodes) assert.ok(p.x<b.x||p.x>b.x+b.width||p.y<b.y||p.y>b.y+b.height);
  }
});

test('frontier labels sit clear of the connecting line when space permits', () => {
  const nodes=[{key:0,x:22,y:48,width:65,front:true},{key:1,x:190,y:48,width:65,front:true}];
  const labels=placeLabels(nodes,{left:0,top:0,right:220,bottom:96});
  assert.equal(labels.size,2);
  for (const b of labels.values()) assert.ok(b.y>48 || b.y+b.height<48);
});
