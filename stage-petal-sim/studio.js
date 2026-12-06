(() => {
  const get = id => document.getElementById(id);
  const settings = { ...StagePetals.defaults };
  const show = new StagePetals.PetalShow();
  const scene = new StageScene.Renderer(get("screen"), get("petals"), get("floorplan"), get("markers"));
  const viewer = get("viewer");
  const counter = new Intl.NumberFormat("ja-JP");
  const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const frameTime = 1 / 60;
  let playing = !motion.matches;
  let showGuides = true;
  let frame = 0;
  let previous = null;
  let remainder = 0;
  let lastReadout = -1;
  let clockOrigin = 0;

  function setIcon(button, name, label, shortcut = "") {
    button.querySelector("use").setAttribute("href", "#i-" + name);
    button.setAttribute("aria-label", label);
    button.title = label + shortcut;
  }

  function updateReadout(force = false) {
    if (!force && show.time - lastReadout < 0.18) return;
    lastReadout = show.time;
    const seconds = Math.max(0, Math.floor(show.time - clockOrigin));
    get("time").textContent = String(Math.floor(seconds / 60)).padStart(2, "0") + ":" + String(seconds % 60).padStart(2, "0");
    let airborne = 0;
    for (const p of show.petals) if (p.y > 0) airborne++;
    get("count").value = counter.format(airborne);
  }

  function refresh() {
    scene.guides(settings, showGuides);
    scene.draw(show);
    updateReadout(true);
  }

  function tick(now) {
    frame = 0;
    if (!playing || document.hidden) return;
    if (previous !== null) {
      // Keep the motion smooth without trying to catch up for a sleeping tab.
      remainder += Math.min(0.125, (now - previous) / 1000);
      while (remainder >= frameTime) {
        show.step(frameTime, settings);
        remainder -= frameTime;
      }
    }
    previous = now;
    scene.draw(show);
    updateReadout();
    frame = requestAnimationFrame(tick);
  }

  function schedule() {
    cancelAnimationFrame(frame);
    previous = null;
    frame = playing && !document.hidden ? requestAnimationFrame(tick) : 0;
  }

  function setPlaying(next) {
    playing = next;
    setIcon(get("play"), next ? "pause" : "play", next ? "一時停止" : "再生", "（Space）");
    get("state").dataset.playing = String(next);
    get("state").querySelector("span").textContent = next ? "再生中" : "一時停止中";
    schedule();
  }

  function syncSettings() {
    for (const source of StagePetals.sources) settings[source] = get(source).checked;
    for (const key of ["density", "wind", "position"]) {
      const input = get(key);
      settings[key] = input.valueAsNumber / 100;
      const percent = input.value + "%";
      get(key + "-value").value = percent;
      input.setAttribute("aria-valuetext", percent);
      input.style.setProperty("--fill", percent);
    }
    get("cue").disabled = !(settings.density && (settings.front || settings.middle || (settings.fan && settings.wind)));
    refresh();
  }

  function setView(plan) {
    scene.plan = plan;
    get("audience").setAttribute("aria-pressed", String(!plan));
    get("plan").setAttribute("aria-pressed", String(plan));
    get("floorplan").hidden = !plan;
    get("arena").hidden = plan;
    get("petals").setAttribute("aria-label", plan ? "舞台を真上から見た花びらの分布" : "舞台と花道を漂う花吹雪");
    refresh();
  }

  function burst() {
    if (get("cue").disabled) return;
    show.burst(settings);
    if (!playing) setPlaying(true);
    scene.draw(show);
    updateReadout(true);
  }

  function updateExpand() {
    const expanded = document.fullscreenElement === viewer || viewer.classList.contains("expanded");
    setIcon(get("expand"), expanded ? "contract" : "expand", expanded ? "全画面を閉じる" : "全画面表示");
  }

  async function toggleExpand() {
    if (viewer.classList.contains("expanded")) viewer.classList.remove("expanded");
    else if (document.fullscreenElement === viewer) await document.exitFullscreen();
    else {
      try {
        await viewer.requestFullscreen();
      } catch {
        viewer.classList.add("expanded");
      }
    }
    updateExpand();
  }

  get("audience").addEventListener("click", () => setView(false));
  get("plan").addEventListener("click", () => setView(true));
  get("guides").addEventListener("click", () => {
    showGuides = !showGuides;
    get("guides").setAttribute("aria-pressed", String(showGuides));
    scene.guides(settings, showGuides);
  });
  for (const source of StagePetals.sources) get(source).addEventListener("change", syncSettings);
  for (const key of ["density", "wind", "position"]) get(key).addEventListener("input", syncSettings);
  get("play").addEventListener("click", () => setPlaying(!playing));
  get("cue").addEventListener("click", burst);
  get("restart").addEventListener("click", () => {
    show.reset();
    clockOrigin = remainder = 0;
    refresh();
    setPlaying(true);
  });
  get("expand").addEventListener("click", toggleExpand);
  document.addEventListener("fullscreenchange", updateExpand);
  document.addEventListener("visibilitychange", schedule);
  motion.addEventListener("change", event => { if (event.matches) setPlaying(false); });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && viewer.classList.contains("expanded")) {
      viewer.classList.remove("expanded");
      updateExpand();
      return;
    }
    if (event.defaultPrevented || event.repeat || event.altKey || event.ctrlKey || event.metaKey ||
        event.target.closest("input, textarea, select, [contenteditable='true']")) return;
    if (event.code === "Space" && !event.target.closest("button, a")) {
      event.preventDefault();
      setPlaying(!playing);
    } else if (event.code === "KeyB") {
      event.preventDefault();
      burst();
    }
  });

  // Start with an established cloud; restart offers the same rig from an empty stage.
  for (let i = 0; i < 225; i++) show.step(1 / 30, settings);
  clockOrigin = show.time;
  scene.resize();
  syncSettings();
  setPlaying(playing);
  new ResizeObserver(() => { scene.resize(); refresh(); }).observe(get("screen"));
})();
