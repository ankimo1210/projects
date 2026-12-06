const test = require("node:test");
const assert = require("node:assert/strict");
const { PetalShow, defaults, outlet } = require("../air.js");

function newShow() {
  let seed = 410;
  return new PetalShow(() => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  });
}

const off = { ...defaults, front: false, middle: false, fan: false };

function run(show, seconds, settings) {
  for (let i = 0; i < Math.round(seconds * 60); i++) show.step(1 / 60, settings);
}

test("each source works in isolation and stopping it leaves the airborne paper to fall", () => {
  for (const source of ["front", "middle", "fan"]) {
    const show = newShow();
    run(show, 1, { ...off, [source]: true });
    assert.ok(show.petals.length > 5);
    assert.ok(show.petals.every(p => p.source === source));
    const survivor = show.petals.at(-1);
    show.step(1 / 60, off);
    assert.ok(show.petals.includes(survivor));
    run(show, 31, off);
    assert.equal(show.petals.length, 0);
  }
});

test("the blower lifts paper emitted by the middle source when it reaches the blower", () => {
  const settings = { ...off, middle: true, position: 0.8 };
  const point = outlet("fan", settings.position);
  function track(withFan, offset) {
    const show = newShow();
    show.burst(settings);
    const paper = show.petals[0];
    Object.assign(paper, { x: point.x + offset, y: 0.1, z: point.z, vx: 0, vy: 0, vz: 0 });
    run(show, 0.6, { ...off, fan: withFan, wind: 1, density: 0 });
    assert.equal(paper.source, "middle");
    return paper.y;
  }
  assert.ok(track(true, 0) > track(false, 0) + 0.9);
  assert.equal(track(true, 15), track(false, 15));
});

test("moving the middle outlet only changes new paper and spans the runway", () => {
  const show = newShow();
  show.burst({ ...off, middle: true, position: 0 });
  const first = [...show.petals];
  const oldZ = first.map(p => p.z);
  show.burst({ ...off, middle: true, position: 1 });
  assert.deepEqual(first.map(p => p.z), oldZ);
  assert.ok(first.every(p => p.z < 2));
  assert.ok(show.petals.slice(first.length).every(p => p.z > 25));
});

test("a blower cue circulates above the outlet before drifting away", () => {
  const show = newShow();
  const settings = { ...off, fan: true };
  show.burst(settings);
  const center = outlet("fan", settings.position);
  const tracks = show.petals.map(p => ({ p, last: Math.atan2(p.z - center.z, p.x - center.x), angle: 0 }));
  for (let i = 0; i < 180; i++) {
    show.step(1 / 60, { ...settings, density: 0 });
    for (const track of tracks) {
      const angle = Math.atan2(track.p.z - center.z, track.p.x - center.x);
      const delta = angle - track.last;
      track.angle += Math.atan2(Math.sin(delta), Math.cos(delta));
      track.last = angle;
    }
  }
  const circulating = tracks.filter(track => track.angle > Math.PI * 1.5 && track.p.y > 2);
  assert.ok(circulating.length > tracks.length / 2, "most paper should circle at least three quarters of a turn");
});

test("zero paper or an idle blower emits nothing, even for a burst", () => {
  for (const settings of [{ ...defaults, density: 0 }, { ...off, fan: true, wind: 0 }, off]) {
    const show = newShow();
    show.burst(settings);
    run(show, 1, settings);
    assert.equal(show.petals.length, 0);
  }
});

test("ordinary and repeated burst cues stay bounded, finite and resettable", () => {
  const show = newShow();
  const settings = { ...defaults, density: 1, wind: 1 };
  for (let i = 0; i < 100; i++) show.burst(settings);
  assert.ok(show.petals.length > 100 && show.petals.length <= 5000);
  run(show, 4, settings);
  assert.ok(show.petals.every(p => [p.x, p.y, p.z].every(Number.isFinite) && p.y >= 0));
  show.reset();
  assert.equal(show.petals.length, 0);
  assert.equal(show.time, 0);
});
