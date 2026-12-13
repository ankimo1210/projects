function measured(p) {
  return Number.isFinite(p.score) && Number.isFinite(p.cost) && p.cost >= 0;
}

export function frontier(points) {
  const sorted = points.filter(measured).sort((a,b) =>
    a.cost - b.cost || b.score - a.score || a.id.localeCompare(b.id));
  const line = [];
  for (const p of sorted) {
    const last = line.at(-1);
    if (!last || p.score > last.score || (p.score === last.score && p.cost === last.cost)) line.push(p);
  }
  return line;
}

export function summarize(points, { budget, target }) {
  const pool = points.filter(measured);
  const line = frontier(pool);
  const top = line.findLast(p => p.cost <= budget);
  const low = line.find(p => p.score >= target);
  const count = name => pool.filter(p => p.creator === name).length;
  const OpenAI = count('OpenAI'), Anthropic = count('Anthropic');
  // A dominated model can still meet the same single-objective optimum.
  return { best: top ? pool.filter(p => p.cost <= budget && p.score === top.score) : [],
    cheapest: low ? pool.filter(p => p.score >= target && p.cost === low.cost) : [],
    coverage: {OpenAI, Anthropic, both: OpenAI > 0 && Anthropic > 0} };
}

export function changes(before, after) {
  const a = frontier(before), b = frontier(after);
  const oldIds = new Set(a.map(p => p.id)), newIds = new Set(b.map(p => p.id));
  return { entered: b.filter(p => !oldIds.has(p.id)), left: a.filter(p => !newIds.has(p.id)),
    retained: b.filter(p => oldIds.has(p.id)) };
}
