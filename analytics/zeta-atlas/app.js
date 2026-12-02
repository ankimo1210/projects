(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const sceneInfo = {
    continuation: {
      description: '複素平面の格子が、収束域からその外側までどのように写るかをたどります。',
      formula: 's ↦ ζ(s)', probe: [2, 1],
      legend: [['cool', '解析接続側'], ['warm', '級数の収束側']]
    },
    series: {
      description: '実部が 1 を超える格子を写します。緑の折れ線は、選んだ点で第32部分和に至る道筋です。',
      formula: 'ζ(s) = 1 + 2<sup>−s</sup> + 3<sup>−s</sup> + ⋯', probe: [1.6, 2],
      legend: [['warm', 'Re(s) > 1'], ['mint', '32項の部分和']]
    },
    critical: {
      description: '臨界帯の中で、正の虚部が最小の非自明な零点 ρ₁ ≈ ½ + 14.134725i が原点に写る様子を見比べます。',
      formula: 'ζ(ρ₁) = 0', probe: [0.5, ZetaGrid.firstZero], split: true,
      legend: [['cool', '臨界帯の格子'], ['gold', '臨界線 Re(s) = ½']]
    },
    angles: {
      description: '白い2本の直線は 45° で交わります。導関数がゼロでない点では、像の曲線の接線も同じ角度で交わります。',
      formula: 's ↦ ζ(s)', probe: [1.5, 0.8], split: true,
      legend: [['white', '交わる2曲線'], ['gold', '接線の交角']]
    },
    derivative: {
      description: '各点を導関数 ζ′(s) に写します。実部が大きい側の格子が、原点の近くに集まります。',
      formula: 's ↦ ζ′(s)', probe: [2, 1],
      legend: [['cool', '解析接続側'], ['warm', '級数の収束側']]
    }
  };
  const zoomSteps = [0.5, 0.7, 1, 1.4, 2, 2.8, 4];
  const initialPan = () => ({ source: { x: 0, y: 0 }, image: { x: 0, y: 0 } });
  const state = { scene: 'continuation', t: 1, split: false, zoom: 1, pan: initialPan(), playing: false };
  const canvas = $('plane'), stage = $('stage'), plane = new ComplexPlane(canvas);
  const progress = $('progress'), real = $('probe-re'), imaginary = $('probe-im');
  const sceneButtons = [...document.querySelectorAll('[data-scene]')];
  const sourceLabel = document.querySelector('.source-label'), imageLabel = document.querySelector('.image-label');
  const guide = $('guide');
  let frame = 0, lastTime = null, gesture = null;

  function requestDraw() {
    if (!frame) frame = requestAnimationFrame(draw);
  }

  function draw(time) {
    frame = 0;
    if (state.playing) {
      if (lastTime !== null) {
        state.t = Math.min(1, state.t + (time - lastTime) * Number($('speed').value) / 6000);
      }
      lastTime = time;
      updateProgress();
      if (state.t === 1) play(false);
    }
    plane.render(state);
    if (state.playing) requestDraw();
  }

  function updateProgress() {
    const percent = state.t * 100;
    progress.value = String(percent);
    progress.style.setProperty('--progress', percent + '%');
    $('phase-value').textContent = Math.round(percent) + '%';
    if (state.split) {
      const symbol = state.scene === 'derivative' ? 'ζ′(s)' : 'ζ(s)';
      const label = state.t === 1 ? '変形後 <i>' + symbol + '</i>' : state.t === 0 ? '変形開始 <i>s</i>' : '変形中 <i>wₜ</i>';
      if (imageLabel.innerHTML !== label) imageLabel.innerHTML = label;
    }
  }

  function play(on) {
    state.playing = on;
    lastTime = null;
    if (on && state.t === 1) state.t = 0;
    $('play').querySelector('span').textContent = on ? '一時停止' : '再生';
    $('play').querySelector('use').setAttribute('href', on ? '#i-pause' : '#i-play');
    if (on) { updateProgress(); requestDraw(); }
  }

  function setSplit(enabled) {
    state.split = enabled;
    $('single').setAttribute('aria-pressed', String(!enabled));
    $('split').setAttribute('aria-pressed', String(enabled));
    stage.classList.toggle('split-stage', enabled);
    sourceLabel.hidden = imageLabel.hidden = !enabled;
    $('formula').hidden = enabled;
    updateProgress();
    requestDraw();
  }

  function setZoom(value) {
    state.zoom = value;
    $('zoom-value').textContent = value + '×';
    $('zoom-out').disabled = value === zoomSteps[0];
    $('zoom-in').disabled = value === zoomSteps.at(-1);
    requestDraw();
  }

  function formatPart(n) {
    const a = Math.abs(n);
    if (a >= 1e5) return a.toExponential(3);
    if (a !== 0 && a < 0.000005) return a.toExponential(2);
    return a.toFixed(5).replace(/\.?0+$/, '');
  }

  function formatValue(value) {
    const { re, im } = value;
    const sign = x => x < 0 ? '−' : '';
    // A display rounded to five decimals should not make an approximate zero look exact.
    if (Math.hypot(re, im) < 5e-12) return '≈ 0';
    if (im === 0) return '≈ ' + sign(re) + formatPart(re);
    if (re === 0) return '≈ ' + sign(im) + formatPart(im) + 'i';
    return '≈ ' + sign(re) + formatPart(re) + (im < 0 ? ' − ' : ' + ') + formatPart(im) + 'i';
  }

  function updateProbe() {
    const re = real.valueAsNumber, im = imaginary.valueAsNumber;
    const validRe = Number.isFinite(re) && re >= -4 && re <= 7;
    const validIm = Number.isFinite(im) && im >= -20 && im <= 20;
    real.setAttribute('aria-invalid', String(!validRe));
    imaginary.setAttribute('aria-invalid', String(!validIm));
    Object.assign(state, { re, im, valid: validRe && validIm, value: null, partial: null, angleLines: null, slope: null });
    let hint = '格子線をクリックして入力点を選べます。';
    let result;
    if (!state.valid) {
      result = '入力を確認';
      hint = '実部は −4～7、虚部は −20～20 で指定してください。';
    } else if (re === 1 && im === 0) {
      result = '極（定義なし）';
      hint = state.scene === 'derivative' ? '導関数は s = 1 に2位の極を持ちます。' : 'ゼータ関数は s = 1 に単純極を持ちます。';
    } else if (state.scene === 'series' && re <= 1) {
      result = '級数の収束域外';
      hint = 'この点での関数値は「解析接続」で調べられます。';
    } else {
      const value = ZetaMath.evaluate(re, im, state.scene === 'derivative');
      if (!Number.isFinite(value.re) || !Number.isFinite(value.im)) {
        result = '数値範囲外';
        hint = '極に近すぎて、この精度では表示できません。';
      } else {
        state.value = value;
        result = formatValue(value);
        if (state.scene === 'series') state.partial = ZetaMath.partialSums(re, im, 32);
        if (state.scene === 'angles') {
          state.slope = ZetaMath.evaluate(re, im, true);
          const magnitude = Math.hypot(state.slope.re, state.slope.im);
          if (Number.isFinite(magnitude) && magnitude > 1e-8) state.angleLines = ZetaGrid.angleCurves(re, im);
          else hint = 'この点では導関数がゼロに近く、交角を表示できません。';
        }
      }
    }
    $('result').textContent = result;
    $('result-symbol').textContent = state.scene === 'derivative' ? 'ζ′(s)' : 'ζ(s)';
    $('probe-hint').textContent = hint;
    requestDraw();
  }

  function loadScene(scene) {
    play(false);
    const info = sceneInfo[scene];
    state.scene = scene;
    state.grid = ZetaGrid.makeGrid(scene, $('density').value);
    state.pan = initialPan(); state.t = 1;
    real.value = info.probe[0]; imaginary.value = info.probe[1];
    for (const btn of sceneButtons) btn.setAttribute('aria-pressed', String(btn.dataset.scene === scene));
    $('mobile-scene').value = scene;
    $('scene-description').textContent = info.description;
    $('formula').innerHTML = info.formula;
    $('formula').classList.toggle('series-formula', scene === 'series');
    $('legend').replaceChildren(...info.legend.map(([color, label]) => {
      const span = document.createElement('span'), swatch = document.createElement('i');
      swatch.className = color; span.append(swatch, label); return span;
    }));
    canvas.setAttribute('aria-label', info.description + ' 入力点と関数値は「点を調べる」で確認できます。');
    setZoom(1); setSplit(Boolean(info.split)); updateProbe();
  }

  sceneButtons.forEach(btn => {
    const option = new Option(btn.querySelector('.scene-name').textContent, btn.dataset.scene);
    $('mobile-scene').add(option);
    btn.addEventListener('click', () => loadScene(btn.dataset.scene));
  });
  $('mobile-scene').addEventListener('change', event => loadScene(event.target.value));
  $('single').addEventListener('click', () => setSplit(false));
  $('split').addEventListener('click', () => setSplit(true));
  $('play').addEventListener('click', () => play(!state.playing));
  progress.addEventListener('input', () => {
    play(false); state.t = Number(progress.value) / 100; updateProgress(); requestDraw();
  });
  real.addEventListener('input', updateProbe);
  imaginary.addEventListener('input', updateProbe);
  $('density').addEventListener('change', () => {
    state.grid = ZetaGrid.makeGrid(state.scene, $('density').value); requestDraw();
  });
  $('zoom-in').addEventListener('click', () => setZoom(zoomSteps[zoomSteps.indexOf(state.zoom) + 1]));
  $('zoom-out').addEventListener('click', () => setZoom(zoomSteps[zoomSteps.indexOf(state.zoom) - 1]));
  $('recenter').addEventListener('click', () => { state.pan = initialPan(); setZoom(1); });
  function toggleExpansion() {
    const expanded = document.body.classList.toggle('expanded');
    for (const el of document.querySelectorAll('.masthead, .intro, .sidebar')) el.inert = expanded;
    const button = $('expand'), label = expanded ? '通常表示に戻る' : 'グラフを大きく表示';
    button.setAttribute('aria-pressed', String(expanded));
    button.setAttribute('aria-label', label); button.title = label;
    button.querySelector('use').setAttribute('href', expanded ? '#i-cross' : '#i-expand');
    requestDraw();
  }
  $('expand').addEventListener('click', toggleExpansion);
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && document.body.classList.contains('expanded')) toggleExpansion();
  });

  function canvasPosition(event) {
    const rect = canvas.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  }
  canvas.addEventListener('pointerdown', event => {
    if (event.button !== 0 || !event.isPrimary) return;
    const pos = canvasPosition(event), pane = plane.paneAt(pos.x, pos.y);
    if (!pane) return;
    play(false);
    gesture = { id: event.pointerId, pane, pos, pan: { ...state.pan[pane.role] }, moved: false };
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener('pointermove', event => {
    if (!gesture || event.pointerId !== gesture.id) return;
    const pos = canvasPosition(event), dx = pos.x - gesture.pos.x, dy = pos.y - gesture.pos.y;
    if (!gesture.moved && Math.hypot(dx, dy) < 5) return;
    gesture.moved = true;
    canvas.classList.add('dragging');
    state.pan[gesture.pane.role] = {
      x: gesture.pan.x - dx / gesture.pane.scale, y: gesture.pan.y + dy / gesture.pane.scale
    };
    requestDraw();
  });
  canvas.addEventListener('pointerup', event => {
    if (!gesture || event.pointerId !== gesture.id) return;
    if (!gesture.moved) {
      const pos = canvasPosition(event), point = plane.pick(gesture.pane, pos.x, pos.y, state);
      if (point && point.re >= -4 && point.re <= 7 && point.im >= -20 && point.im <= 20) {
        // Keep the sampled coordinates, including the ordinate of a nontrivial zero.
        real.value = point.re; imaginary.value = point.im;
        updateProbe();
      } else {
        $('probe-hint').textContent = point ? '実部 −4〜7、虚部 −20〜20 の点を選べます。' : '色のついた格子線の近くを選んでください。';
      }
    }
    gesture = null; canvas.classList.remove('dragging');
  });
  canvas.addEventListener('lostpointercapture', () => { gesture = null; canvas.classList.remove('dragging'); });
  document.addEventListener('visibilitychange', () => { if (document.hidden) play(false); });
  $('guide-open').addEventListener('click', () => { play(false); guide.showModal(); });
  $('guide-close').addEventListener('click', () => guide.close());
  guide.addEventListener('click', event => {
    if (event.target !== guide) return;
    const b = guide.getBoundingClientRect();
    if (event.clientX < b.left || event.clientX > b.right || event.clientY < b.top || event.clientY > b.bottom) guide.close();
  });
  new ResizeObserver(requestDraw).observe(canvas);
  loadScene('continuation');
})();
