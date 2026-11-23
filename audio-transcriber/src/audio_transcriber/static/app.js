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
let proposal = null;
let proposalRead = 0;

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
  ++proposalRead;
  proposal = null;
  $("text-review").open = false;
  $("proposal-file").value = "";
  $("proposal-message").textContent = "";
  renderProposal();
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
  $("review-json").href = "/api/recordings/" + current.id + "/review";
  const entries = Object.entries(current.speakers);
  $("names").hidden = !entries.length;
  for (const [id,name] of entries) {
    const update = nameFields.get(id) || addNameField(id);
    update(name);
  }
  renderSegments();
  if (proposal && !proposal.saving) renderProposal();
}

function seekButton(seg) {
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
  return seek;
}

function recognitionUncertain(seg) {
  return seg.recognition_uncertain && !seg.text_correction;
}

function originalText(seg) {
  const details = node("details", undefined, "original-text");
  details.append(node("summary", "元の認識文"), node("p", seg.recognized_text),
    node("p", "補正理由　" + seg.text_correction.reason, "hint"));
  const restore = node("button", "元の認識文に戻す");
  restore.onclick = async () => {
    restore.disabled = true;
    const version = routeVersion;
    try {
      const change = {id:seg.id, before:seg.text, restore:true, reason:"元の認識文に戻す"};
      if (await patch("review", {recording_id:current.id, changes:[change]})) {
        $("feedback").textContent = "元の認識文に戻しました。";
      }
    } catch (error) { if (version === routeVersion) notice(error.message); }
    finally { restore.disabled = false; }
  };
  details.append(restore);
  return details;
}

function renderSegments() {
  const all = current.segments;
  const needsReview = all.filter(s => s.review || recognitionUncertain(s) || s.text_correction?.inferred);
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
    const words = node("div", undefined, "words");
    words.append(node("strong", current.speakers[seg.speaker]));
    if (seg.review) words.append(node("span", "話者要確認", "badge"));
    if (recognitionUncertain(seg)) words.append(node("span", "認識要確認", "badge"));
    if (seg.text_correction?.inferred) words.append(node("span", "推定を含む", "badge"));
    words.append(seg.text ? node("p", seg.text) : node("p", "書き出しから除外", "hint"));
    if (seg.text_correction) words.append(originalText(seg));
    const edit = node("button", "訂正", "edit-segment");
    edit.setAttribute("aria-label", stamp + "の話者を訂正");
    edit.dataset.segment = seg.id;
    edit.onclick = () => openEdit(seg);
    row.append(seekButton(seg), words, edit);
    return row;
  });
  if (!elements.length) {
    elements.push(node("p", all.length ? "要確認の発言はありません。" : "音声から発言を検出しませんでした。", "empty"));
  }
  $("segments").replaceChildren(...elements);
}

function checkProposalTexts(changes) {
  const segments = new Map(current.segments.map(seg => [seg.id, seg]));
  for (const change of changes) {
    if (segments.get(change.id)?.text !== change.before) {
      throw Error("発言ID " + change.id + " の現在の本文が補正案と一致しません。新しい本文で案を作り直してください。");
    }
  }
}

function parseProposal(raw) {
  if (!raw || typeof raw.recording_id !== "string" || !Array.isArray(raw.changes) || !raw.changes.length ||
      Object.keys(raw).some(key => !["recording_id", "changes"].includes(key))) {
    throw Error("録音IDと補正案を含むJSONを選んでください。");
  }
  if (raw.recording_id !== current.id) throw Error("別の録音用の補正案です。");
  const ids = new Set();
  const changes = raw.changes.map(change => {
    if (!change || !Number.isSafeInteger(change.id) || change.id < 1 ||
        !["before", "text", "reason"].every(key => typeof change[key] === "string") ||
        Object.keys(change).some(key => !["id", "before", "text", "reason"].includes(key))) {
      throw Error("発言ID、補正前後の本文、理由を確認してください。");
    }
    if (ids.has(change.id)) throw Error("発言ID " + change.id + " の補正が重複しています。");
    ids.add(change.id);
    if (!change.reason.trim() || [...change.reason].length > 800 || [...change.text].length > 6000 ||
        /[\p{Cc}\p{Cs}\p{Zl}\p{Zp}]/u.test(change.text + change.reason)) {
      throw Error("発言ID " + change.id + " の本文と理由は1行で記入してください。本文は6000字、理由は1～800字です。");
    }
    return {...change, text:change.text.trim(), reason:change.reason.trim()};
  });
  return {changes, selected:new Set(), saving:false};
}

function blockedProposal(seg, change) {
  if (!seg) return "この発言IDは録音に存在しません";
  if (seg.text === change.text) return "反映済み（現在の本文と同じ）";
  if (seg.text !== change.before) return "補正前の本文が現在の本文と一致しません";
  return "";
}

function renderProposal() {
  const state = proposal;
  const apply = $("apply-proposal");
  const available = Boolean(state?.changes.length);
  apply.hidden = !available;
  apply.disabled = !available || state.saving || !state.selected.size;
  $("proposal-file").disabled = Boolean(state?.saving);
  const preview = $("proposal-preview");
  preview.replaceChildren();
  if (!available) return;
  const segments = new Map(current.segments.map(seg => [seg.id, seg]));
  const elements = state.changes.map(change => {
    const seg = segments.get(change.id);
    const blocked = blockedProposal(seg, change);
    if (blocked) state.selected.delete(change.id);
    const row = node("article", undefined, "proposal-row");
    const header = node("div", undefined, "proposal-tools");
    const label = node("label", undefined, "check");
    const check = node("input");
    check.type = "checkbox";
    check.checked = state.selected.has(change.id);
    check.disabled = state.saving || Boolean(blocked);
    check.onchange = () => {
      if (check.checked) state.selected.add(change.id);
      else state.selected.delete(change.id);
      apply.disabled = !state.selected.size;
    };
    label.append(check, blocked || "この補正を反映");
    if (seg) header.append(seekButton(seg), node("strong", current.speakers[seg.speaker]));
    else header.append(node("strong", "発言ID " + change.id));
    header.append(label);
    const words = node("dl");
    if (seg && blocked && seg.text !== change.text) {
      words.append(node("dt", "現在"), node("dd", seg.text || "書き出しから除外"));
    }
    for (const [title, text] of [["補正前", change.before], ["補正案", change.text], ["理由", change.reason]]) {
      words.append(node("dt", title), node("dd", text || "書き出しから除外"));
    }
    row.append(header, words);
    return row;
  });
  preview.replaceChildren(...elements);
  apply.disabled = state.saving || !state.selected.size;
}

$("proposal-file").onchange = async () => {
  const file = $("proposal-file").files[0];
  const read = ++proposalRead;
  proposal = null;
  renderProposal();
  $("proposal-message").textContent = "";
  if (!file || !current) return;
  try {
    const text = await file.text();
    if (read !== proposalRead) return;
    proposal = parseProposal(JSON.parse(text.replace(/^\uFEFF/, "")));
    $("proposal-message").textContent = proposal.changes.length + "件の補正案を読み込みました。";
    renderProposal();
  } catch (error) {
    if (read !== proposalRead) return;
    $("proposal-message").textContent = error instanceof SyntaxError ? "補正案のJSON形式を確認してください。" : error.message;
  } finally {
    if (read === proposalRead) $("proposal-file").value = "";
  }
};

$("apply-proposal").onclick = async () => {
  const state = proposal;
  if (!state || state.saving || !state.selected.size) return;
  const changes = state.changes.filter(change => state.selected.has(change.id));
  state.saving = true;
  renderProposal();
  try {
    checkProposalTexts(changes);
    if (await patch("review", {recording_id:current.id, changes})) {
      state.changes = state.changes.filter(change => !state.selected.has(change.id));
      state.selected.clear();
      $("proposal-message").textContent = changes.length + "件の補正を反映しました。";
    }
  } catch (error) {
    if (state === proposal) $("proposal-message").textContent = error.message;
  } finally {
    state.saving = false;
    if (state === proposal) renderProposal();
  }
};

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
