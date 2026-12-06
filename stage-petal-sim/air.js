// x runs along the main stage, y is height, z runs from the stage towards the audience.
const StagePetals = (() => {
  const defaults = Object.freeze({
    front: true, middle: true, fan: true, density: 0.70, wind: 0.76, position: 0.50
  });
  const sources = ["front", "fan", "middle"];
  const frontOutlets = [-12.8, -4.5, 6.2, 14.8, 21.2];
  const fan = Object.freeze({ x: -0.9, z: 28.3 });
  const runwayLength = 31;
  const capacity = 4800;
  const rates = { front: 277, fan: 145, middle: 145 };
  const tau = Math.PI * 2;

  function outlet(source, position) {
    if (source === "fan") return fan;
    if (source === "middle") return { x: 0, z: 0.5 + position * (runwayLength - 0.5) };
    return { x: frontOutlets[3], z: 0.55 };
  }

  function amount(source, settings) {
    if (!settings[source]) return 0;
    if (source === "fan") return settings.density * settings.wind;
    return settings.density;
  }

  class PetalShow {
    constructor(random = Math.random) {
      this.random = random;
      this.reset();
    }

    reset() {
      this.petals = [];
      this.carry = { front: 0, fan: 0, middle: 0 };
      this.time = 0;
    }

    emit(source, count, settings, accent) {
      const rand = this.random;
      const base = outlet(source, settings.position);
      // Leave space for a manual cue during a dense continuous scene.
      const ceiling = accent ? capacity : capacity - 500;
      const limit = Math.min(count, ceiling - this.petals.length);
      for (let i = 0; i < limit; i++) {
        let x = base.x;
        let vx, vy, vz;
        const angle = rand() * tau;
        const speed = 1 + rand() * 3;
        if (source === "front") {
          x = frontOutlets[Math.floor(rand() * frontOutlets.length)];
          vx = -1.1 + Math.cos(angle) * (2 + speed);
          vy = 8 + rand() * 7 + accent * 3;
          vz = 2 + rand() * 6;
        } else if (source === "middle") {
          vx = Math.cos(angle) * (2 + speed * 1.6);
          vy = 4.6 + rand() * 6.8 + accent * 2.5;
          vz = 1 + Math.sin(angle) * (2 + speed);
        } else {
          // Loose paper starts at the blower intake. The air field supplies the lift.
          x += Math.cos(angle) * speed * 0.32;
          vx = Math.cos(angle) * 0.65;
          vy = rand() * 0.8;
          vz = Math.sin(angle) * 0.65;
        }
        this.petals.push({
          source, x: x + (rand() - 0.5) * 0.8, y: 0.12 + rand() * 0.26,
          z: base.z + (rand() - 0.5) * (source === "fan" ? 1.9 : 0.65),
          vx, vy, vz, age: 0, groundTime: 0, life: 12 + rand() * 7,
          drag: 0.70 + rand() * 0.53, weight: 1.35 + rand() * 1.6,
          phase: rand() * tau, roll: rand() * tau, spin: (rand() - 0.5) * 8,
          size: 0.68 + rand() ** 2.3 * 2.2, tone: Math.floor(rand() * 6)
        });
      }
    }

    burst(settings) {
      for (const source of sources) {
        const count = source === "front" ? 210 : 120;
        this.emit(source, Math.round(count * amount(source, settings)), settings, 1);
      }
    }

    step(dt, settings) {
      this.time += dt;
      const time = this.time;
      for (const source of sources) {
        const level = amount(source, settings);
        this.carry[source] = level ? this.carry[source] + rates[source] * level * dt : 0;
        const count = Math.floor(this.carry[source]);
        if (count) {
          this.emit(source, count, settings, 0);
          this.carry[source] -= count;
        }
      }

      const wind = settings.fan ? settings.wind : 0;
      let kept = 0;
      for (const p of this.petals) {
        p.age += dt;
        const eddy = Math.sin(time * 0.76 + p.z * 0.2 + p.y * 0.37);
        const flutter = Math.sin(p.phase + time * (3 + p.drag));
        let airX = -1.35 + eddy * 0.9 + flutter * 0.68;
        let airY = 0.34 * flutter + 0.32 * eddy;
        let airZ = 2.55 + 1.22 * Math.sin(p.x * 0.19 + time * 0.54) + 0.45 * flutter;

        // A tilted, widening vortex. Every petal samples it, including paper on the floor.
        let entrainment = 0;
        if (wind > 0 && Math.abs(p.z - fan.z) < 12 && p.y < 14) {
          const top = Math.max(0, p.y - 6);
          const dx = p.x - (fan.x + p.y * 0.065 + top * 0.25);
          const dz = p.z - (fan.z - p.y * 0.055 - top * 0.28);
          const radius = 3.6 + p.y * 0.27;
          const r2 = dx * dx + dz * dz;
          const inside = 1 - r2 / (radius * radius);
          if (inside > 0) {
            entrainment = inside * inside * Math.min(1, (14 - p.y) / 6) * wind;
            const steer = Math.min(1, entrainment * 1.55);
            // Hold a rotating core near the outlet and let it fan outward above the jet.
            const radial = 1.9 / Math.max(0.65, Math.sqrt(r2)) - 3.3 + top * 0.76;
            airX += (-dz * 4.5 + dx * radial + 0.55 * flutter - airX) * steer;
            airZ += ( dx * 4.5 + dz * radial + 0.48 * eddy - airZ) * steer;
            airY += (12.8 + 0.85 * Math.sin(time * 1.9)) * entrainment * (1 - p.y / 19);
          }
        }

        const response = (p.drag + 5.15 * entrainment) * dt;
        p.vx += (airX - p.vx) * response;
        p.vy += (airY - p.vy) * p.drag * (1 + 0.60 * entrainment) * dt - p.weight * dt;
        p.vz += (airZ - p.vz) * response;
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.z += p.vz * dt;
        p.roll += (p.spin + eddy * 1.1) * dt;
        if (p.y <= 0) {
          p.y = 0;
          p.vy = 0;
          const friction = Math.max(0, 1 - 8 * dt);
          p.vx *= friction;
          p.vz *= friction;
          p.groundTime += dt;
        } else {
          p.groundTime = 0;
        }
        if (p.age < p.life && p.groundTime < 1.1) this.petals[kept++] = p;
      }
      this.petals.length = kept;
    }
  }

  return { PetalShow, defaults, sources, outlet, frontOutlets, runwayLength };
})();

if (typeof module !== "undefined" && module.exports) module.exports = StagePetals;
