/*
 * Orbit camera around the origin (the Sun's current position), z up.
 * Drag (mouse / one finger) rotates, wheel and two-finger pinch zoom.
 * Zoom is multiplicative, so the same gesture covers the same share of the
 * way at any scale; the app widens maxDist (setLimits) to reach the atlas.
 */
(function (root) {
  'use strict';
  const isNode = typeof module === 'object' && module.exports;

  const LIMITS = Object.freeze({ minDist: 2.6, maxDist: 420, maxPitch: 1.5 });
  const ROTATE_RAD_PER_PX = 0.0055;
  const WHEEL_ZOOM_PER_PX = 0.0022; // one mouse notch (100 px) is about x1.25

  function clamp(v, lo, hi) {
    return Math.min(hi, Math.max(lo, v));
  }

  function easeInOut(t) {
    return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  }

  function shortestAngle(from, to) {
    let d = (to - from) % (2 * Math.PI);
    if (d > Math.PI) d -= 2 * Math.PI;
    if (d < -Math.PI) d += 2 * Math.PI;
    return d;
  }

  class OrbitCamera {
    constructor(initial) {
      this.limits = LIMITS;
      this.yaw = initial.yaw;
      this.pitch = initial.pitch;
      this.dist = initial.dist;
      this.tween = null;
      this.onUserInput = null;
    }

    get() {
      return { yaw: this.yaw, pitch: this.pitch, dist: this.dist };
    }

    /** Replace some of the limits (others keep their defaults); the pose is re-clamped. */
    setLimits(limits) {
      this.limits = Object.freeze(Object.assign({}, LIMITS, limits));
      this.pitch = clamp(this.pitch, -this.limits.maxPitch, this.limits.maxPitch);
      this.dist = clamp(this.dist, this.limits.minDist, this.limits.maxDist);
      if (this.tween) this.tween.to = Object.assign({}, this.tween.to, { dist: clamp(this.tween.to.dist, this.limits.minDist, this.limits.maxDist) });
    }

    set(pose) {
      this.yaw = pose.yaw;
      this.pitch = clamp(pose.pitch, -this.limits.maxPitch, this.limits.maxPitch);
      this.dist = clamp(pose.dist, this.limits.minDist, this.limits.maxDist);
      this.tween = null;
    }

    /** Zoom only: orientation is left alone. */
    setDist(dist) {
      this.tween = null;
      this.dist = clamp(dist, this.limits.minDist, this.limits.maxDist);
    }

    rotateBy(dxPx, dyPx) {
      this.tween = null;
      this.yaw -= dxPx * ROTATE_RAD_PER_PX;
      this.pitch = clamp(this.pitch + dyPx * ROTATE_RAD_PER_PX, -this.limits.maxPitch, this.limits.maxPitch);
    }

    zoomBy(factor) {
      this.tween = null;
      this.dist = clamp(this.dist * factor, this.limits.minDist, this.limits.maxDist);
    }

    animateTo(pose, seconds) {
      if (!(seconds > 0)) {
        this.set(pose);
        return;
      }
      this.tween = {
        from: this.get(),
        dYaw: shortestAngle(this.yaw, pose.yaw),
        to: {
          yaw: pose.yaw,
          pitch: clamp(pose.pitch, -this.limits.maxPitch, this.limits.maxPitch),
          dist: clamp(pose.dist, this.limits.minDist, this.limits.maxDist),
        },
        elapsed: 0,
        seconds,
      };
    }

    update(dtSeconds) {
      const tw = this.tween;
      if (!tw) return;
      tw.elapsed += dtSeconds;
      const k = easeInOut(Math.min(1, tw.elapsed / tw.seconds));
      this.yaw = tw.from.yaw + tw.dYaw * k;
      this.pitch = tw.from.pitch + (tw.to.pitch - tw.from.pitch) * k;
      // Distances feel linear in log space.
      this.dist = Math.exp(Math.log(tw.from.dist) + (Math.log(tw.to.dist) - Math.log(tw.from.dist)) * k);
      if (tw.elapsed >= tw.seconds) {
        this.pitch = tw.to.pitch;
        this.dist = tw.to.dist; // exactly the target: exp(log()) may land a few ulp past a limit
        this.tween = null;
      }
    }

    eye(out) {
      const cp = Math.cos(this.pitch);
      out[0] = this.dist * cp * Math.cos(this.yaw);
      out[1] = this.dist * cp * Math.sin(this.yaw);
      out[2] = this.dist * Math.sin(this.pitch);
      return out;
    }

    /** Wire pointer, wheel and pinch input from a DOM element. */
    attach(element) {
      const pointers = new Map();
      let pinch = 0;
      const notify = () => { if (this.onUserInput) this.onUserInput(); };
      const pinchDistance = () => {
        const [a, b] = Array.from(pointers.values());
        return Math.hypot(a.x - b.x, a.y - b.y);
      };

      element.addEventListener('pointerdown', (e) => {
        try { element.setPointerCapture(e.pointerId); } catch (err) { /* synthetic pointer */ }
        pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
        pinch = pointers.size === 2 ? pinchDistance() : 0;
        this.tween = null;
        notify();
      });

      element.addEventListener('pointermove', (e) => {
        const p = pointers.get(e.pointerId);
        if (!p) return;
        const dx = e.clientX - p.x, dy = e.clientY - p.y;
        p.x = e.clientX; p.y = e.clientY;
        if (pointers.size === 1) {
          this.rotateBy(dx, dy);
        } else if (pointers.size === 2) {
          const d = pinchDistance();
          if (pinch > 0 && d > 0) this.zoomBy(pinch / d);
          pinch = d;
        }
        notify();
      });

      const release = (e) => {
        pointers.delete(e.pointerId);
        pinch = pointers.size === 2 ? pinchDistance() : 0;
      };
      element.addEventListener('pointerup', release);
      element.addEventListener('pointercancel', release);
      element.addEventListener('lostpointercapture', release);

      element.addEventListener('wheel', (e) => {
        e.preventDefault();
        const px = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * 400 : e.deltaY;
        this.zoomBy(Math.exp(clamp(px, -400, 400) * WHEEL_ZOOM_PER_PX));
        notify();
      }, { passive: false });

      // Safari fires its own page-zoom gesture for pinches.
      element.addEventListener('gesturestart', (e) => e.preventDefault());
    }
  }

  const api = { OrbitCamera, LIMITS, WHEEL_ZOOM_PER_PX, easeInOut, shortestAngle };
  if (isNode) module.exports = api;
  else (root.SolarSim = root.SolarSim || {}).camera = api;
})(typeof self !== 'undefined' ? self : this);
