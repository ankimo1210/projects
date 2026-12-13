import { test } from 'node:test';
import assert from 'node:assert/strict';
import { frontier, summarize, changes } from '../src/frontier.mjs';

const points = [[2,60],[4,75],[1,60],[3,80],[1,60],[3,70]].map(([cost,score],i) =>
  ({id: 'ABCDEF'[i], creator: i % 2 ? 'Anthropic' : 'OpenAI', cost, score}));
const initial = points.slice(0,2);
const ids = entries => entries.map(p => p.id).join('');
const limits = {budget:3, target:75};
test('keeps both identical non-dominated points and shows 20 points gained and 25% saved', () => {
  assert.equal(ids(frontier(initial)), 'AB');
  assert.equal(ids(frontier(points)), 'CED');
  const a = summarize(initial,limits), b = summarize(points,limits);
  assert.equal(b.best[0].score - a.best[0].score,20);
  assert.equal(1 - b.cheapest[0].cost / a.cheapest[0].cost,0.25);
  assert.equal(ids(summarize(points,{budget:1,target:60}).cheapest),'CE');
  const diff = changes(initial,points);
  assert.equal(ids(diff.entered),'CED');
  assert.equal(ids(diff.left),'AB');
  assert.deepEqual(diff.retained,[]);
});
test('zero, missing, unreachable and one creator are distinct', () => {
  const set = [{...points[0],cost:null},{...points[1],cost:0,score:0},{...points[2],score:NaN}];
  const s = summarize(set,{budget:0,target:1});
  assert.equal(ids(s.best),'B');
  assert.deepEqual(s.cheapest,[]);
  assert.equal(s.coverage.both,false);
  assert.deepEqual(frontier([]),[]);
});
test('budget and target retain all ties even when the frontier removes a dominated choice', () => {
  const s = summarize(points,{budget:2,target:70});
  assert.deepEqual(s.best.map(p=>p.id).sort(), ['A','C','E']);
  assert.deepEqual(s.cheapest.map(p=>p.id).sort(), ['D','F']);
  const pair = [{...points[0], score:65,cost:40}, {...points[1],score:62,cost:40}];
  assert.equal(ids(frontier(pair)), 'A');
  assert.equal(ids(summarize(pair,{budget:40,target:62}).cheapest), 'AB');
});
test('all subsets match pairwise dominance, independent of input order', () => {
  for (let mask = 0; mask < 64; ++mask) {
    const subset = points.filter((_,i) => mask & 1 << i);
    const expected = subset.filter(a => !subset.some(b =>
      (a.cost>b.cost && a.score<=b.score) || (a.cost>=b.cost && a.score<b.score)));
    assert.equal(ids(frontier(subset)).split('').sort().join(''),ids(expected));
    assert.equal(ids(frontier(subset)),ids(frontier(subset.toReversed())));
  }
});
