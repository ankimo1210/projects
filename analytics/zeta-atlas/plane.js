/* The mesh retains source and target coordinates. Animation only interpolates them. */
class ComplexPlane {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.panes = [];
  }

  static camera(scene, t) {
    const views = {
      continuation: [[0.65, 0, 6.2], [0.62, 0, 5.8]],
      series: [[2.55, 0, 6.2], [1.85, 0, 5.8]],
      critical: [[0.5, ZetaGrid.firstZero, 3.45], [0.18, 0, 2.65]],
      angles: [[1.5, 0.8, 3.5], [1.18, -0.84, 3.5]],
      derivative: [[0.65, 0, 6.2], [0, 0, 5.8]]
    };
    const [a, b] = views[scene];
    return a.map((v, i) => v + (b[i] - v) * t);
  }

  render(state) {
    const { canvas, ctx } = this;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (w < 2 || h < 2) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2.5);
    const width = Math.round(w * dpr), height = Math.round(h * dpr);
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    ctx.setTransform(width / w, 0, 0, height / h, 0, 0);
    ctx.fillStyle = '#0b1115';
    ctx.fillRect(0, 0, w, h);
    const stacked = state.split && window.matchMedia('(max-width: 730px)').matches;
    const pw = state.split && !stacked ? w / 2 : w;
    const ph = stacked ? h / 2 : h;
    this.panes = (state.split ? ['source', 'image'] : ['image']).map((role, index) => {
      const phase = role === 'source' ? 0 : state.t;
      const [cx, cy, span] = ComplexPlane.camera(state.scene, phase);
      const scale = ph / span * state.zoom;
      const x = stacked ? 0 : index * pw, y = stacked ? index * ph : 0;
      const pan = state.pan[role];
      const pane = { x, y, w: pw, h: ph, role, phase, scale,
        ox: x + pw / 2 - (cx + pan.x) * scale, oy: y + ph / 2 + (cy + pan.y) * scale };
      ctx.save();
      ctx.beginPath();
      ctx.rect(x, y, pw, ph);
      ctx.clip();
      this.background(pane, state.scene);
      this.mesh(pane, state);
      this.axesLabels(pane);
      this.markers(pane, state);
      ctx.restore();
      return pane;
    });
    if (state.split) {
      ctx.fillStyle = '#485257';
      ctx.fillRect(stacked ? 0 : pw - 0.5, stacked ? ph - 0.5 : 0, stacked ? w : 1, stacked ? 1 : h);
    }
  }

  ticks(p) {
    const target = 71 / p.scale;
    const decade = 10 ** Math.floor(Math.log10(target));
    const steps = [1, 2, 5, 10].map(k => k * decade);
    const step = steps.reduce((a, b) => Math.abs(Math.log(a / target)) < Math.abs(Math.log(b / target)) ? a : b);
    return { step, left: (p.x - p.ox) / p.scale, right: (p.x + p.w - p.ox) / p.scale,
      bottom: (p.oy - p.y - p.h) / p.scale, top: (p.oy - p.y) / p.scale };
  }

  background(p, scene) {
    const ctx = this.ctx, { step, left, right, bottom, top } = this.ticks(p);
    if (p.phase === 0 && (scene === 'critical' || scene === 'series')) {
      const critical = scene === 'critical';
      ctx.fillStyle = critical ? 'rgba(220,181,97,.10)' : 'rgba(220,181,97,.065)';
      const xmin = critical ? 0 : 1, xmax = critical ? 1 : Math.max(1, right);
      ctx.fillRect(p.ox + xmin * p.scale, p.y, (xmax - xmin) * p.scale, p.h);
    }
    const lattice = (interval, color) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (let n = Math.ceil(left / interval); n <= Math.floor(right / interval); n++) {
        const x = p.ox + n * interval * p.scale;
        ctx.moveTo(x, p.y); ctx.lineTo(x, p.y + p.h);
      }
      for (let n = Math.ceil(bottom / interval); n <= Math.floor(top / interval); n++) {
        const y = p.oy - n * interval * p.scale;
        ctx.moveTo(p.x, y); ctx.lineTo(p.x + p.w, y);
      }
      ctx.stroke();
    };
    lattice(step / 2, '#17232b');
    lattice(step, '#253942');
    ctx.strokeStyle = '#627178'; ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(p.x, p.oy); ctx.lineTo(p.x + p.w, p.oy);
    ctx.moveTo(p.ox, p.y); ctx.lineTo(p.ox, p.y + p.h);
    ctx.stroke();
  }

  axesLabels(p) {
    const ctx = this.ctx, { left, right, top, bottom, step } = this.ticks(p);
    const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
    const text = n => String(Number(n.toFixed(3))).replace('-', '−');
    ctx.font = '13px Georgia, "Times New Roman", serif';
    ctx.lineWidth = 3.2; ctx.strokeStyle = '#0b1115'; ctx.fillStyle = '#a1afb4';
    ctx.lineJoin = 'round'; ctx.textAlign = 'center';
    const ty = clamp(p.oy + 17, p.y + 20, p.y + p.h - 7);
    for (let n = Math.ceil(left / step); n <= Math.floor(right / step); n++) {
      const x = p.ox + n * step * p.scale - (n === 0 ? 8 : 0);
      if (x < p.x + 12 || x > p.x + p.w - 30) continue;
      ctx.strokeText(text(n * step), x, ty); ctx.fillText(text(n * step), x, ty);
    }
    const tx = clamp(p.ox - 8, p.x + 32, p.x + p.w - 6);
    ctx.textAlign = 'right';
    for (let n = Math.ceil(bottom / step); n <= Math.floor(top / step); n++) {
      const y = p.oy - n * step * p.scale + 4;
      if (n === 0 || y < p.y + 24 || y > p.y + p.h - 15) continue;
      const val = n * step, label = val === 1 ? 'i' : val === -1 ? '−i' : text(val) + 'i';
      ctx.strokeText(label, tx, y); ctx.fillText(label, tx, y);
    }
    ctx.font = 'italic 14px Georgia, serif'; ctx.fillStyle = '#aebcbe';
    const reX = p.x + p.w - 9, reY = clamp(p.oy - 7, p.y + 18, p.y + p.h - 8);
    ctx.strokeText('Re', reX, reY); ctx.fillText('Re', reX, reY);
    const imX = clamp(p.ox + 26, p.x + 25, p.x + p.w - 5);
    ctx.strokeText('Im', imX, p.y + 17); ctx.fillText('Im', imX, p.y + 17);
    ctx.textAlign = 'left';
  }

  curve(p, line) {
    const ctx = this.ctx, data = line.points, t = p.phase;
    ctx.beginPath();
    let connected = false;
    for (let i = 0; i < data.length; i += 4) {
      const x = t === 0 ? data[i] : (1 - t) * data[i] + t * data[i + 2];
      const y = t === 0 ? data[i + 1] : (1 - t) * data[i + 1] + t * data[i + 3];
      const px = p.ox + x * p.scale, py = p.oy - y * p.scale;
      if (!Number.isFinite(px) || !Number.isFinite(py) || Math.abs(px) + Math.abs(py) > 1e6) {
        connected = false;
        continue;
      }
      if (connected) ctx.lineTo(px, py);
      else ctx.moveTo(px, py);
      connected = true;
    }
    ctx.stroke();
  }

  mesh(p, state) {
    const ctx = this.ctx;
    const colors = { warm: { vertical: '#e8a18e', horizontal: '#dac189' },
      cool: { vertical: '#a5a1dc', horizontal: '#82b7c8' } };
    ctx.lineWidth = 1; ctx.lineJoin = 'round';
    for (const line of state.grid) {
      if (line.family === 'critical') continue;
      ctx.globalAlpha = state.scene === 'angles' ? 0.31 : 0.78;
      ctx.strokeStyle = colors[line.region][line.family];
      this.curve(p, line);
    }
    ctx.globalAlpha = 1;
    if (state.scene === 'critical') {
      ctx.lineWidth = 2;
      ctx.strokeStyle = '#edc17b';
      this.curve(p, state.grid.find(line => line.family === 'critical'));
    }
    if (state.angleLines) {
      ctx.lineWidth = 1.9; ctx.strokeStyle = '#f5efde';
      for (const line of state.angleLines) this.curve(p, line);
    }
  }

  label(label, x, y, color) {
    const ctx = this.ctx;
    ctx.font = 'italic 15px Georgia, serif'; ctx.textAlign = 'left';
    ctx.lineWidth = 4; ctx.strokeStyle = '#0b1115'; ctx.lineJoin = 'round';
    ctx.strokeText(label, x, y); ctx.fillStyle = color; ctx.fillText(label, x, y);
  }

  point(p, re, im, color, label, hollow = false) {
    const ctx = this.ctx;
    const px = p.ox + re * p.scale, py = p.oy - im * p.scale;
    if (px < p.x - 5 || px > p.x + p.w + 5 || py < p.y - 5 || py > p.y + p.h + 5) return;
    ctx.beginPath(); ctx.arc(px, py, 8, 0, 2 * Math.PI);
    ctx.fillStyle = color; ctx.globalAlpha = 0.14; ctx.fill(); ctx.globalAlpha = 1;
    ctx.beginPath(); ctx.arc(px, py, 4.3, 0, 2 * Math.PI);
    ctx.fillStyle = hollow ? '#0b1115' : color; ctx.fill();
    ctx.lineWidth = 1.7; ctx.strokeStyle = hollow ? color : '#102126'; ctx.stroke();
    this.label(label, px + 8, py - 9, color);
  }

  markers(p, state) {
    if (!state.valid) return;
    const ctx = this.ctx, { re, im, value } = state, t = p.phase;
    const isRoot = state.scene === 'critical' && re === 0.5 && im === ZetaGrid.firstZero;
    const sourceLabel = isRoot ? 'ρ₁' : 's';
    const symbol = state.scene === 'derivative' ? 'ζ′' : 'ζ';
    const showSource = t === 0 || !state.split;
    if (state.partial && t > 0) {
      ctx.save();
      ctx.strokeStyle = '#a6d5c8'; ctx.lineWidth = 1.8; ctx.globalAlpha = t;
      ctx.beginPath();
      for (const [i, point] of state.partial.entries()) {
        const px = p.ox + point.re * p.scale, py = p.oy - point.im * p.scale;
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.stroke();
      const end = state.partial.at(-1);
      this.label('S₃₂', p.ox + end.re * p.scale + 8, p.oy - end.im * p.scale + 18, '#a6d5c8');
      ctx.restore();
    }
    if (value && t > 0) {
      const x = (1 - t) * re + t * value.re, y = (1 - t) * im + t * value.im;
      if (!Number.isFinite(x) || !Number.isFinite(y)) return;
      if (showSource && Math.abs(x) + Math.abs(y) < 1e4) {
        ctx.save(); ctx.setLineDash([3, 5]);
        ctx.strokeStyle = '#9faaa5'; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(p.ox + re * p.scale, p.oy - im * p.scale);
        ctx.lineTo(p.ox + x * p.scale, p.oy - y * p.scale); ctx.stroke(); ctx.restore();
      }
      this.point(p, x, y, '#a6e0cf', t === 1 ? symbol + '(' + sourceLabel + ')' : 'wₜ');
    }
    if (showSource) this.point(p, re, im, '#e8bf7a', sourceLabel, true);
    if (state.angleLines) this.angle(p, state);
  }

  angle(p, state) {
    const ctx = this.ctx, t = p.phase, { re, im, value, slope } = state;
    const dx = 1 - t + t * slope.re, dy = t * slope.im;
    if (Math.hypot(dx, dy) < 1e-8) return;
    const x = p.ox + ((1 - t) * re + t * value.re) * p.scale;
    const y = p.oy - ((1 - t) * im + t * value.im) * p.scale;
    if (x < p.x - 50 || x > p.x + p.w + 50 || y < p.y - 50 || y > p.y + p.h + 50) return;
    const rotation = Math.atan2(dy, dx);
    const [a, b] = ZetaGrid.angles.map(v => v + rotation);
    ctx.strokeStyle = '#e9c078'; ctx.lineWidth = 2.2;
    ctx.beginPath(); ctx.arc(x, y, 22, -b, -a); ctx.stroke();
    this.label('45°', x + 39 * Math.cos((a + b) / 2) - 8, y - 36 * Math.sin((a + b) / 2) + 4, '#edc17b');
  }

  paneAt(x, y) {
    return this.panes.find(p => x >= p.x && y >= p.y && x <= p.x + p.w && y <= p.y + p.h);
  }

  pick(p, x, y, state) {
    if (p.phase === 0) return { re: (x - p.ox) / p.scale, im: (p.oy - y) / p.scale };
    let best = 23 ** 2, point = null;
    const t = p.phase;
    for (const { points } of [...state.grid, ...(state.angleLines || [])]) {
      for (let i = 0; i < points.length; i += 4) {
        const px = p.ox + ((1 - t) * points[i] + t * points[i + 2]) * p.scale;
        const py = p.oy - ((1 - t) * points[i + 1] + t * points[i + 3]) * p.scale;
        const d = (px - x) ** 2 + (py - y) ** 2;
        if (d < best) { best = d; point = { re: points[i], im: points[i + 1] }; }
      }
    }
    return point;
  }
}
