"use strict";

const $ = id => document.getElementById(id);
const statusNames = {uploading: "読み込み中", processing: "処理中", complete: "完了", failed: "失敗", interrupted: "中断"};
const languageNames = {auto: "多言語・自動", ja: "日本語", en: "英語", zh: "中国語（普通話）"};
const pageSize = 50;
let current = null;
let lastAudio = null;
let playerUrl = null;
let routeVersion = 0;
let poll = null;
let page = 0;
let editing = null;
let attachVersion = 0;
const nameFields = new Map();
let pendingSave = Promise.resolve();

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw Error(typeof body.detail === "string" ? body.detail : "操作を完了できませんでした。入力と接続を確認してください。");
  }
  return response.status === 204 ? null : response.json();
}

function notice(message = "") {
  $("notice").textContent = message;
  $("notice").hidden = !message;
}

function show(panel) {
  for (const name of ["upload", "job", "editor"]) $(name).hidden = name !== panel;
}

function timecode(seconds) {
  const n = Math.floor(seconds);
  return [Math.floor(n / 3600), Math.floor(n / 60) % 60, n % 60]
    .map(v => String(v).padStart(2, "0")).join(":");
}

async function historyList() {
  const items = await api("/api/recordings");
  $("history-count").textContent = items.length;
  const links = items.map(item => {
    const link = node("a");
    link.href = "#" + item.id;
    if (location.hash.slice(1) === item.id) link.setAttribute("aria-current", "page");
    const date = new Date(item.created).toLocaleDateString("ja-JP", {month:"numeric", day:"numeric"});
    link.append(node("strong", item.filename), node("small", date + "　" + statusNames[item.status]));
    return link;
  });
  $("history").replaceChildren(...(links.length ? links : [node("p", "録音はまだありません")]));
}

function clearPlayer() {
  const player = $("player");
  player.pause();
  player.removeAttribute("src");
  player.load();
  if (playerUrl) URL.revokeObjectURL(playerUrl);
  playerUrl = null;
  $("attach-file").value = "";
}

function attach(file) {
  clearPlayer();
  playerUrl = URL.createObjectURL(file);
  $("player").src = playerUrl;
  $("audio-note").textContent = file.name;
}

function setJob(item) {
  show("job");
  $("job-title").textContent = item.filename;
  $("job-stage").textContent = item.stage;
  const active = ["processing", "uploading"].includes(item.status);
  $("progress").hidden = !active;
  $("progress").value = item.progress;
  $("job-note").textContent = active ? Math.round(item.progress * 100) + "% 完了" : item.error;
  $("retry").hidden = active;
}

async function loadRoute() {
  const version = ++routeVersion;
  const id = location.hash.slice(1);
  clearTimeout(poll);
  ++attachVersion;
  if ($("edit-dialog").open) $("edit-dialog").close();
  clearPlayer();
  current = null;
  editing = null;
  nameFields.clear();
  $("name-list").replaceChildren();
  notice();
  $("review-only").checked = false;
  $("names").open = false;
  page = 0;
  if (!id) {
    show("upload");
    historyList().catch(err => notice(err.message));
    return;
  }
  show("job");
  $("job-title").textContent = "録音を開いています";
  $("job-stage").textContent = "";
  $("job-note").textContent = "";
  $("progress").hidden = $("retry").hidden = true;
  async function refresh() {
    try {
      await pendingSave;
      if (version !== routeVersion) return;
      const item = await api("/api/recordings/" + encodeURIComponent(id));
      if (version !== routeVersion) return;
      current = item;
      notice();
      if (item.status === "complete") {
        show("editor");
        renderEditor();
        if (lastAudio?.id === id) attach(lastAudio.file);
        else $("audio-note").textContent = "再生するには、文字起こしに使った元のファイルを選択してください。";
      } else {
        setJob(item);
        if (["processing", "uploading"].includes(item.status)) poll = setTimeout(refresh, 700);
      }
      await historyList();
    } catch (error) {
      if (version === routeVersion) {
        notice(error.message);
        if (current && ["processing", "uploading"].includes(current.status)) {
          clearTimeout(poll);
          poll = setTimeout(refresh, 2200);
        }
      }
    }
  }
  await refresh();
}

async function submit(event) {
  event.preventDefault();
  if ($("start").disabled) return;
  const file = $("upload-file").files[0];
  if (!file) return;
  const params = new URLSearchParams({filename:file.name, language:$("language").value, channels:$("channels").value});
  if ($("channels").value === "mixed" && $("speaker-count").value) {
    params.set("speaker_count", $("speaker-count").valueAsNumber);
  }
  $("start").disabled = true;
  $("start").textContent = "読み込み中…";
  notice();
  try {
    const item = await api("/api/recordings?" + params, {method:"POST", body:file});
    lastAudio = {id:item.id, file};
    $("upload-file").value = "";
    $("speaker-count").value = "";
    $("file-name").textContent = "ファイルを選択";
    location.hash = item.id;
  } catch (error) { notice(error.message); }
  finally {
    $("start").disabled = false;
    $("start").textContent = "文字起こしを開始";
  }
}

function addNameField(id) {
  const form = node("form");
  const input = node("input");
  input.type = "text";
  input.required = true;
  input.maxLength = 80;
  const save = node("button", "保存");
  let dirty = false;
  input.oninput = () => { dirty = true; };
  form.append(input, save);
  $("name-list").append(form);
  form.onsubmit = async event => {
    event.preventDefault();
    if (save.disabled) return;
    const submitted = input.value;
    dirty = true;
    save.disabled = true;
    try {
      if (await patch("speakers/" + id, {name:submitted})) {
        if (input.value === submitted) {
          input.value = current.speakers[id];
          dirty = false;
        }
        $("feedback").textContent = "話者名を保存しました。";
      }
    } catch (error) { notice(error.message); }
    finally { save.disabled = false; }
  };
  const update = name => {
    if (!dirty && input.value === input.defaultValue) input.value = name;
    input.defaultValue = name;
    input.setAttribute("aria-label", name + "の表示名");
  };
  nameFields.set(id, update);
  return update;
}

function renderEditor() {
  $("title").textContent = current.filename;
  $("meta").textContent = [timecode(current.duration), languageNames[current.language],
    current.channels === "separate" ? "参加者別チャンネル" : "通常の録音",
    current.speaker_count ? "話者数の指定 " + current.speaker_count + "人" : null].filter(Boolean).join("　／　");
  if (current.speaker_count_note) $("meta").append(node("br"), node("span", current.speaker_count_note));
  for (const kind of ["txt", "srt"]) $(kind).href = "/api/recordings/" + current.id + "/export/" + kind;
  const entries = Object.entries(current.speakers);
  $("names").hidden = !entries.length;
  for (const [id,name] of entries) {
    const update = nameFields.get(id) || addNameField(id);
    update(name);
  }
  renderSegments();
}

function renderSegments() {
  const all = current.segments;
  const needsReview = all.filter(s => s.review);
  const rows = $("review-only").checked ? needsReview : all;
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  page = Math.min(page, pages - 1);
  $("count").textContent = all.length + "件の発言　／　要確認 " + needsReview.length + "件";
  $("pager").hidden = pages <= 1;
  $("page-count").textContent = (page + 1) + " / " + pages;
  $("prev").disabled = page === 0;
  $("next").disabled = page === pages - 1;
  const elements = rows.slice(page * pageSize, (page + 1) * pageSize).map(seg => {
    const row = node("article", undefined, "segment");
    const stamp = timecode(seg.start);
    const seek = node("button", "▷ " + stamp, "seek");
    seek.setAttribute("aria-label", stamp + "から再生");
    seek.onclick = async () => {
      if (!playerUrl) {
        $("audio-note").textContent = "発言を聴くには、元の録音を選択してください。";
        $("attach-file").focus();
        return;
      }
      try {
        $("player").currentTime = seg.start;
        await $("player").play();
      } catch { notice("録音を再生できません。ブラウザーがこの音声形式を再生できるか確認してください。"); }
    };
    const words = node("div", undefined, "words");
    words.append(node("strong", current.speakers[seg.speaker]));
    if (seg.review) words.append(node("span", "要確認", "badge"));
    words.append(node("p", seg.text));
    const edit = node("button", "訂正", "edit-segment");
    edit.setAttribute("aria-label", stamp + "の話者を訂正");
    edit.dataset.segment = seg.id;
    edit.onclick = () => openEdit(seg);
    row.append(seek, words, edit);
    return row;
  });
  if (!elements.length) {
    elements.push(node("p", all.length ? "要確認の発言はありません。" : "音声から発言を検出しませんでした。", "empty"));
  }
  $("segments").replaceChildren(...elements);
}

function patch(path, changes) {
  const id = current.id;
  const version = routeVersion;
  const saved = pendingSave.then(async () => {
    const result = await api("/api/recordings/" + id + "/" + path, {
      method:"PATCH", headers:{"Content-Type":"application/json"}, body:JSON.stringify(changes)
    });
    if (routeVersion !== version) return false;
    current = result;
    renderEditor();
    notice();
    return true;
  });
  pendingSave = saved.catch(() => {});
  return saved;
}

function openEdit(segment) {
  editing = segment;
  $("edit-preview").textContent = timecode(segment.start) + "　" + segment.text;
  const options = Object.entries(current.speakers).map(([key,value]) => new Option(value,key));
  options.push(new Option("新しい話者を追加…", "+"));
  $("assign").replaceChildren(...options);
  $("assign").value = segment.speaker;
  $("new-name").value = "";
  $("new-name").required = false;
  $("new-name-label").hidden = true;
  $("review").checked = segment.review;
  $("edit-error").hidden = true;
  $("edit-dialog").showModal();
}

$("upload-form").onsubmit = submit;
$("upload-file").onchange = () => {
  $("file-name").textContent = $("upload-file").files[0]?.name || "ファイルを選択";
};
$("channels").onchange = () => {
  const mixed = $("channels").value === "mixed";
  $("speaker-count-field").hidden = $("speaker-count").disabled = !mixed;
  $("channel-note").textContent = mixed
    ? "会議室のマイクや一般のステレオ録音に使います。"
    : "参加者ごとに別々の音声チャンネルへ収録した録音に使います。";
};
window.addEventListener("pageshow", $("channels").onchange);
$("attach-file").onchange = async () => {
  const file = $("attach-file").files[0];
  if (!file || !current) return;
  const version = ++attachVersion;
  $("audio-note").textContent = "元の録音と照合しています…";
  try {
    await api("/api/recordings/" + current.id + "/verify", {method:"POST", body:file});
    if (version !== attachVersion) return;
    lastAudio = {id:current.id, file};
    attach(file);
    notice();
  } catch (error) {
    if (version !== attachVersion) return;
    $("attach-file").value = "";
    $("audio-note").textContent = error.message;
  }
};
$("assign").onchange = () => {
  const adding = $("assign").value === "+";
  $("new-name-label").hidden = !adding;
  $("new-name").required = adding;
  if (adding) $("new-name").focus();
};
$("cancel").onclick = () => $("edit-dialog").close();
$("edit-form").onsubmit = async event => {
  event.preventDefault();
  const id = editing.id;
  const value = $("assign").value;
  const changes = value === "+" ? {new_name:$("new-name").value} : {speaker:value};
  changes.review = $("review").checked;
  const save = $("edit-form").querySelector("button[type=submit]");
  save.disabled = true;
  try {
    if (await patch("segments/" + id, changes)) {
      $("edit-dialog").close();
      const next = $("segments").querySelector('[data-segment="' + id + '"]') || $("review-only");
      next.focus();
      $("feedback").textContent = "発言の訂正を保存しました。";
    }
  } catch (error) {
    $("edit-error").hidden = false;
    $("edit-error").textContent = error.message;
  } finally { save.disabled = false; }
};
$("review-only").onchange = () => { page = 0; renderSegments(); };
$("prev").onclick = () => { page--; renderSegments(); };
$("next").onclick = () => { page++; renderSegments(); };
window.addEventListener("hashchange", loadRoute);
loadRoute();
