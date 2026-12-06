const StageScene = (() => {
  const tau = Math.PI * 2;
  const tile = 28;
  const angles = 16;
  const tilts = 5;
  const planAspect = 1672 / 941;
  const colors = [
    ["#fff8ea", "#ebccd1"], ["#ffe4ed", "#ebb7cd"], ["#ffb7cf", "#d581a6"],
    ["#f593b8", "#ac577e"], ["#eee0ff", "#b29bc3"], ["#f6d2c2", "#c7909b"]
  ];
  const labels = { front: "ステージ前", fan: "送風口", middle: "中央" };

  // Calibrated to the stage front, runway junction, and near platform of the background.
  function project(x, y, z, plan, point) {
    if (plan) {
      point.u = 0.50 + x * 0.0168 / planAspect;
      point.v = 0.292 + z * 0.0168;
      point.scale = 1;
    } else {
      const scale = 1 / Math.max(0.38, 1 - 0.0115 * z - 0.004 * x);
      point.u = 0.613 + (0.0138 * x - 0.00985 * z) * scale;
      point.v = 0.684 + (0.00112 * x + 0.00294 * z - 0.0218 * y) * scale;
      point.scale = scale;
    }
    return point;
  }

  function petalAtlas() {
    const sheet = document.createElement("canvas");
    sheet.width = angles * tile;
    sheet.height = colors.length * 2 * tilts * tile;
    const g = sheet.getContext("2d");
    for (let tone = 0; tone < colors.length; tone++) {
      for (let face = 0; face < 2; face++) {
        for (let tilt = 0; tilt < tilts; tilt++) {
          const row = (tone * 2 + face) * tilts + tilt;
          for (let angle = 0; angle < angles; angle++) {
            g.save();
            g.translate((angle + 0.5) * tile, (row + 0.5) * tile);
            g.rotate(angle * tau / angles);
            g.scale(0.16 + tilt * 0.21, 1);
            g.fillStyle = colors[tone][face];
            g.beginPath();
            g.moveTo(-1, 10.5);
            g.bezierCurveTo(-5, 6, -10.2, 2.1, -7.7, -5.3);
            g.quadraticCurveTo(-6.6, -10.2, -1.3, -9.6);
            g.lineTo(0.3, -7.3);
            g.quadraticCurveTo(6, -12, 8.1, -5.8);
            g.bezierCurveTo(10.8, 0.7, 4.4, 8.6, -1, 10.5);
            g.fill();
            g.restore();
          }
        }
      }
    }
    return sheet;
  }

  function drawFloorplan(g, width, height) {
    const w = 1000, h = w / planAspect;
    const unit = w / width;
    g.save();
    g.scale(width / w, height / h);
    g.fillStyle = "#1c1922";
    g.fillRect(0, 0, w, h);
    g.lineWidth = Math.max(1, unit * 0.55);
    g.strokeStyle = "#ffffff08";
    for (let x = 0; x <= w; x += 28) {
      g.beginPath(); g.moveTo(x, 0); g.lineTo(x, h); g.stroke();
    }
    for (let y = 0; y <= h; y += 28) {
      g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke();
    }
    g.strokeStyle = "#473f4d";
    for (let i = 0; i < 5; i++) {
      const inset = i * 17;
      g.beginPath();
      g.moveTo(53 + inset, 60);
      g.bezierCurveTo(38 + inset, 233, 33 + inset, 395 - inset, 110 + inset, 469 - inset);
      g.quadraticCurveTo(145 + inset, 504 - inset, 280, 521 - inset);
      g.moveTo(947 - inset, 60);
      g.bezierCurveTo(962 - inset, 233, 967 - inset, 395 - inset, 890 - inset, 469 - inset);
      g.quadraticCurveTo(855 - inset, 504 - inset, 720, 521 - inset);
      g.stroke();
    }
    const deck = new Path2D();
    deck.moveTo(318, 64); deck.lineTo(734, 64); deck.lineTo(752, 95); deck.lineTo(752, 164);
    deck.lineTo(521, 164); deck.lineTo(521, 424); deck.lineTo(573, 424);
    deck.lineTo(594, 445); deck.lineTo(594, 471); deck.lineTo(572, 491);
    deck.lineTo(428, 491); deck.lineTo(406, 471); deck.lineTo(406, 445);
    deck.lineTo(427, 424); deck.lineTo(479, 424); deck.lineTo(479, 164);
    deck.lineTo(300, 164); deck.lineTo(300, 95); deck.closePath();
    g.fillStyle = "#352a39"; g.fill(deck);
    g.strokeStyle = "#a27a91"; g.lineWidth = Math.max(1.5, unit * 0.85); g.stroke(deck);
    g.fillStyle = "#6e5368";
    for (let i = 0; i < 7; i++) g.fillRect(330 + i * 57, 75, 50, 3);
    g.setLineDash([4, 8]); g.strokeStyle = "#c498b166"; g.lineWidth = Math.max(1, unit * 0.55);
    g.beginPath(); g.moveTo(500, 176); g.lineTo(500, 416); g.stroke(); g.setLineDash([]);
    g.textAlign = "center"; g.textBaseline = "middle";
    g.font = Math.max(16, 11.5 * unit) + 'px "Yu Gothic UI", "Hiragino Sans", sans-serif';
    g.fillStyle = "#e0d0dc"; g.fillText("メインステージ", 526, 120);
    g.strokeStyle = "#776575";
    g.beginPath(); g.moveTo(523, 313); g.lineTo(598, 313);
    g.moveTo(596, 458); g.lineTo(628, 458); g.stroke();
    g.fillStyle = "#c3b5c5"; g.font = Math.max(14, 11 * unit) + 'px "Yu Gothic UI", sans-serif';
    g.textAlign = "left"; g.fillText("花道", 605, 313); g.fillText("サブステージ", 636, 458);
    g.restore();
  }

  class Renderer {
    constructor(screen, canvas, map, markerLayer) {
      this.screen = screen;
      this.canvas = canvas;
      this.map = map;
      this.markerLayer = markerLayer;
      this.ctx = canvas.getContext("2d");
      this.mapCtx = map.getContext("2d");
      this.atlas = petalAtlas();
      this.point = {};
      this.plan = false;
      this.pins = [];
      for (const source of StagePetals.sources) {
        const pin = document.createElement("div");
        pin.className = "pin";
        pin.dataset.source = source;
        const label = document.createElement("span");
        label.textContent = labels[source];
        pin.append(label);
        markerLayer.append(pin);
        this.pins.push({ pin, source });
      }
      for (const x of StagePetals.frontOutlets) {
        if (x === StagePetals.outlet("front", 0).x) continue;
        const pin = document.createElement("div");
        pin.className = "pin minor";
        pin.dataset.source = "front";
        markerLayer.append(pin);
        this.pins.push({ pin, source: "front", x });
      }
    }

    resize() {
      const rect = this.screen.getBoundingClientRect();
      this.width = rect.width;
      this.height = rect.height;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      for (const canvas of [this.canvas, this.map]) {
        canvas.width = Math.max(1, Math.round(rect.width * dpr));
        canvas.height = Math.max(1, Math.round(rect.height * dpr));
      }
      if (!rect.width || !rect.height) return;
      const sx = this.canvas.width / rect.width, sy = this.canvas.height / rect.height;
      this.ctx.setTransform(sx, 0, 0, sy, 0, 0);
      this.mapCtx.setTransform(sx, 0, 0, sy, 0, 0);
      drawFloorplan(this.mapCtx, this.width, this.height);
    }

    guides(settings, visible) {
      this.markerLayer.hidden = !visible;
      for (const { pin, source, x } of this.pins) {
        const base = StagePetals.outlet(source, settings.position);
        const p = project(x ?? base.x, 0, base.z, this.plan, this.point);
        pin.style.left = (p.u * 100) + "%";
        pin.style.top = (p.v * 100) + "%";
        pin.classList.toggle("inactive", !settings[source] || (source === "fan" && !settings.wind));
        pin.classList.toggle("above", source === "middle" && settings.position > 0.70);
      }
    }

    draw(show) {
      const g = this.ctx, w = this.width, h = this.height;
      if (!w || !h) return;
      g.clearRect(0, 0, w, h);
      for (const p of show.petals) {
        const point = project(p.x, p.y, p.z, this.plan, this.point);
        if (point.u < -0.02 || point.u > 1.02 || point.v < -0.02 || point.v > 1.02) continue;
        const x = point.u * w, y = point.v * h;
        const fade = Math.min(1, (p.life - p.age) * 2, 1 - p.groundTime / 1.1);
        if (this.plan) {
          const size = Math.max(1.1, (1.2 + p.y * 0.1) * w / 960);
          g.globalAlpha = fade * (0.33 + Math.min(0.6, p.y * 0.055));
          g.fillStyle = colors[p.tone][0];
          g.fillRect(x - size / 2, y - size / 2, size, size);
        } else {
          const face = Math.cos(p.roll);
          const tilt = Math.round(Math.abs(face) * (tilts - 1));
          const row = (p.tone * 2 + (face < 0 ? 1 : 0)) * tilts + tilt;
          const angle = Math.round((p.phase + p.roll * 0.47 + Math.sin(p.age * 2 + p.phase) * 0.48) * angles / tau);
          const col = (angle % angles + angles) % angles;
          const size = Math.max(1.25, (1.55 + p.size * 1.58) * point.scale * w / 1320);
          g.globalAlpha = fade * (p.groundTime ? 0.55 : 0.91);
          g.drawImage(this.atlas, col * tile, row * tile, tile, tile, x - size / 2, y - size / 2, size, size);
        }
      }
      g.globalAlpha = 1;
    }
  }

  return { Renderer };
})();
