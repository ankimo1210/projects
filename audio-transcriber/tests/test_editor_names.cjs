// Run with Node 22+ and CHROME_BIN set to a Chromium executable.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {spawnSync} = require("node:child_process");
const {pathToFileURL} = require("node:url");
const test = require("node:test");

// This fixture delays *delivery* after recording a PATCH. A second request can
// therefore return a newer snapshot to the real editor ahead of the first one.
function fixture() {
  const item = {
    id:"test", filename:"会議.wav", created:"2026-11-23", status:"complete",
    language:"ja", channels:"mixed", duration:4, speakers:{s0:"話者A", s1:"話者B"},
    segments:[{id:1, start:0, end:1, speaker:"s0", text:"会議", review:true}]
  };
  window.held = false;
  window.pendingReplies = [];
  window.patchCalls = 0;
  window.fetch = async (url, options = {}) => {
    if (url === "/api/recordings") return Response.json([item]);
    if (options.method !== "PATCH") return Response.json(item);
    patchCalls++;
    const body = JSON.parse(options.body);
    if (url.endsWith("segments/1")) Object.assign(item.segments[0], body);
    else item.speakers[url.split("/").pop()] = body.name.trim();
    const snapshot = Response.json(item);
    if (held) {
      held = false;
      await new Promise(resolve => pendingReplies.push(resolve));
    }
    return snapshot;
  };
}

async function exercise() {
  const get = id => document.getElementById(id);
  const pause = () => new Promise(resolve => setTimeout(resolve, 10));
  async function until(test, message) {
    for (let i = 0; i < 100; i++) {
      if (test()) return;
      await pause();
    }
    throw Error(message);
  }
  function check(condition, message) { if (!condition) throw Error(message); }
  const names = () => [...get("name-list").querySelectorAll("input")];
  function type(field, text) {
    field.focus();
    field.value = text;
    field.dispatchEvent(new Event("input", {bubbles:true}));
  }
  function save(field) { field.form.requestSubmit(); }

  await until(() => names().length === 2, "録音を開けません");
  get("names").open = true;
  type(names()[0], "佐藤");
  type(names()[1], "李（入力中）");
  held = true;
  save(names()[0]);
  await until(() => pendingReplies.length, "保存応答を保留できません");
  type(names()[0], "佐藤 洋子");
  type(names()[1], "李 明");
  pendingReplies.shift()();
  await until(() => get("segments").innerText.includes("佐藤"), "保存結果が発言に反映されません");
  check(names()[0].value === "佐藤 洋子" && names()[1].value === "李 明", "応答処理が入力中の話者名を消しました");
  check(document.activeElement === names()[1], "別の話者の保存応答で入力フォーカスが移りました");

  get("segments").querySelector("button.edit-segment").click();
  get("assign").value = "s1";
  get("review").checked = false;
  get("edit-form").requestSubmit();
  await until(() => !get("edit-dialog").open, "発言の訂正が完了しません");
  check(names()[0].value === "佐藤 洋子" && names()[1].value === "李 明", "発言の訂正が入力中の話者名を消しました");

  held = true;
  save(names()[0]);
  await until(() => pendingReplies.length, "2件目の保存応答を保留できません");
  save(names()[1]);
  await pause();
  check(patchCalls === 3, "先行応答の到着前に後続の保存が送信されました");
  pendingReplies.shift()();
  await until(() => get("segments").innerText.includes("李 明"), "後続の最新の変更が反映されません");
  check(names()[0].value === "佐藤 洋子" && names()[1].value === "李 明", "新しい保存結果に古い画面状態が表示されました");
}

function editorTest(title, scenario) {
  test(title, {skip: !process.env.CHROME_BIN && "set CHROME_BIN to a Chromium executable"}, t => {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "transcript-editor-test-"));
    t.after(() => fs.rmSync(tmp, {recursive:true, force:true}));
    const dir = path.resolve(__dirname, "../src/audio_transcriber/static");
    fs.copyFileSync(path.join(dir, "app.js"), path.join(tmp, "app.js"));
    fs.copyFileSync(path.join(dir, "style.css"), path.join(tmp, "style.css"));
    let html = fs.readFileSync(path.join(dir, "index.html"), "utf8")
      .replaceAll("/static/", "./")
      .replace("<script defer", "<script>(" + fixture.toString() + ")()</script><script defer");
    const run = "addEventListener('DOMContentLoaded', async () => {try {await (" + scenario.toString()
      + ")(); document.body.dataset.result='pass'} catch(e) {document.body.dataset.result=e.message}})";
    html = html.replace("</body>", "<script>" + run + "</script></body>");
    const index = path.join(tmp, "index.html");
    fs.writeFileSync(index, html);
    const browser = spawnSync(process.env.CHROME_BIN, [
      "--headless=new", "--no-first-run", "--disable-background-networking", "--disable-gpu",
      "--virtual-time-budget=4000", "--dump-dom", pathToFileURL(index).href + "#test"
    ], {encoding:"utf8", timeout:20000, windowsHide:true});
    assert.ifError(browser.error);
    assert.equal(browser.status, 0, browser.stderr);
    assert.equal(browser.stdout.match(/<body[^>]* data-result="([^"]*)"/)?.[1], "pass");
  });
}

editorTest("unsubmitted names and the latest saved snapshot survive delayed editor updates", exercise);

editorTest("upload sends a known speaker count only in mixed mode", async function () {
  const get = id => document.getElementById(id);
  const pause = () => new Promise(resolve => setTimeout(resolve, 10));
  const counts = [];
  let rejectNext = true;
  const api = window.fetch;
  window.fetch = async (url, options) => {
    if (options?.method === "POST") {
      counts.push(new URLSearchParams(url.split("?")[1]).get("speaker_count"));
      if (rejectNext) {
        rejectNext = false;
        return Response.json({detail:"受付に失敗しました"}, {status:409});
      }
      return Response.json({id:"test"});
    }
    return api(url, options);
  };
  const count = get("speaker-count");
  if (!count) throw Error("話者数の入力欄がありません");
  for (const [mode,value,expected] of [["mixed","3","3"], ["mixed","",null], ["separate","0",null]]) {
    location.hash = "";
    while (get("upload").hidden) await pause();
    if (count.value !== "") throw Error("次の録音に前の話者数が残っています");
    count.value = value;
    get("channels").value = mode;
    get("channels").dispatchEvent(new Event("change"));
    if (count.disabled !== (mode === "separate")) throw Error("録音方式と話者数の入力状態が一致しません");
    const transfer = new DataTransfer();
    transfer.items.add(new File(["audio"], "会議.wav"));
    get("upload-file").files = transfer.files;
    if (rejectNext) {
      get("upload-form").requestSubmit();
      while (get("notice").hidden) await pause();
      if (counts.shift() !== "3" || count.value !== "3") throw Error("受付失敗後に話者数が失われました");
    }
    get("upload-form").requestSubmit();
    while (!counts.length) await pause();
    if (counts.shift() !== expected) throw Error("指定した話者数が送信内容と一致しません");
    while (get("editor").hidden) await pause();
  }
});

editorTest("speaker count explanation follows the selected recording", async function () {
  const note = "指定は3人でしたが、短い録音から確認できた話者は2人です。";
  const api = window.fetch;
  window.fetch = async (url, options) => {
    const response = await api(url, options);
    if (!url.endsWith("/short")) return response;
    const record = await response.json();
    return Response.json({...record, id:"short", filename:"短い録音.wav", speaker_count:3, speaker_count_note:note});
  };
  async function waitForTitle(title) {
    for (let i = 0; i < 100; i++) {
      if (document.getElementById("title").textContent === title) return;
      await new Promise(resolve => setTimeout(resolve, 10));
    }
    throw Error("録音を切り替えられません");
  }
  location.hash = "short";
  await waitForTitle("短い録音.wav");
  if (!document.getElementById("editor").innerText.includes(note)) throw Error("話者数の説明が表示されません");
  location.hash = "test";
  await waitForTitle("会議.wav");
  if (document.getElementById("editor").innerText.includes(note)) throw Error("前の録音の話者数説明が残っています");
});

editorTest("proposal import resumes after reload, skips stale changes and restores original", async function () {
  const get = id => document.getElementById(id);
  async function until(check, message) {
    for (let i = 0; i < 100; i++) {
      if (check()) return;
      await new Promise(resolve => setTimeout(resolve, 10));
    }
    throw Error(message);
  }
  const oldApi = window.fetch;
  const resumed = JSON.parse(sessionStorage.getItem("partial-review"));
  const record = resumed?.record || {
    id:"proposal", filename:"記録.wav", created:"2026-11-23", status:"complete",
    language:"ja", channels:"mixed", duration:8, speakers:{s0:"話者A"},
    segments:[
      {id:1, start:2, end:4, speaker:"s0", text:"あ", review:false, recognition_uncertain:true},
      {id:2, start:5, end:6, speaker:"s0", text:"はい", review:false}
    ]
  };
  const patches = resumed?.patches || [];
  window.fetch = async (url, options) => {
    if (url === "/api/recordings/proposal") return Response.json(record);
    if (url !== "/api/recordings/proposal/review") return oldApi(url, options);
    const data = JSON.parse(options.body);
    patches.push(data);
    for (const change of data.changes) {
      const row = record.segments.find(segment => segment.id === change.id);
      row.recognized_text ??= row.text;
      row.text = change.restore ? row.recognized_text : change.text;
      if (row.text === row.recognized_text) delete row.text_correction;
      else row.text_correction = {reason:change.reason, inferred:change.text.includes("［推定")};
    }
    return Response.json(record);
  };
  location.hash = "proposal";
  await until(() => get("title").textContent === "記録.wav", "記録を開けません");
  if (!get("text-review")) throw Error("本文補正の操作画面がありません");
  if (!resumed && !get("segments").innerText.includes("認識要確認")) throw Error("認識要確認が表示されません");
  get("text-review").open = true;
  if (!get("review-json").href.endsWith("/api/recordings/proposal/review")) throw Error("確認用JSONのリンクが違います");
  const change = {id:1, before:"あ", text:"", reason:"雑音と確認"};
  const second = {id:2, before:"はい", text:"［推定 はい。］", reason:"前後の発言から推定"};
  function load(id, changes) {
    const input = get("proposal-file");
    const transfer = new DataTransfer();
    transfer.items.add(new File([JSON.stringify({recording_id:id, changes})], "補正.json", {type:"application/json"}));
    input.files = transfer.files;
    input.dispatchEvent(new Event("change"));
  }
  const checks = () => get("proposal-preview").querySelectorAll("input[type=checkbox]");
  if (!resumed) {
    load("different", [change]);
    await until(() => get("proposal-message").textContent.includes("別の録音"), "録音ID違いを検出しません");
    load("proposal", [{...change, before:"古い内容"}, second, {...second, id:3}]);
    await until(() => checks().length === 3, "古い項目が混ざると残りの補正案を表示できません");
    if (!checks()[0].disabled || checks()[1].disabled || !checks()[2].disabled ||
        !get("proposal-preview").innerText.includes("一致しません")) throw Error("古い項目だけが無効になりません");
    load("proposal", [change, second]);
    await until(() => checks().length === 2, "補正案が表示されません");
    if (patches.length || !get("apply-proposal").disabled || checks()[0].checked) throw Error("利用者の選択前に採用されます");
    if (!get("proposal-preview").innerText.includes("雑音と確認") || !get("proposal-preview").innerText.includes("00:00:02")) throw Error("理由または時刻が表示されません");
    get("proposal-preview").querySelector(".seek").click();
    if (document.activeElement !== get("attach-file")) throw Error("再生用音声の選択に移動しません");
    checks()[0].click();
    get("apply-proposal").click();
    await until(() => get("segments").innerText.includes("書き出しから除外") && checks().length === 1, "反映後の除外と残りの案が表示されません");
    if (patches.length !== 1 || patches[0].changes.length !== 1 || patches[0].changes[0].id !== 1) throw Error("選んでいない案を送信しました");
    // Keep only the mock server's saved state across a real page reload.
    sessionStorage.setItem("partial-review", JSON.stringify({record, patches}));
    history.replaceState(null, "", "#test");
    location.reload();
    await new Promise(() => {});
  }
  load("proposal", [change, second]);
  await until(() => checks().length === 2, "再読込後に同じ補正案を取り込めません");
  if (!checks()[0].disabled || checks()[1].disabled || !get("proposal-preview").innerText.includes("反映済み")) throw Error("反映済みの案が区別されません");
  checks()[1].click();
  get("apply-proposal").click();
  await until(() => get("segments").innerText.includes("推定を含む"), "再取込後に残りの補正を反映できません");
  if (patches.length !== 2 || patches[1].changes.length !== 1 || patches[1].changes[0].id !== 2) throw Error("反映済みの案を再送しました");
  const original = get("segments").querySelector("details");
  original.open = true;
  if (!original.innerText.includes("あ") || !original.innerText.includes("雑音と確認")) throw Error("元の認識文と根拠を確認できません");
  original.querySelector("button").click();
  await until(() => !get("segments").querySelector("article").querySelector("details"), "復元が反映されません");
  const restored = patches[2].changes[0];
  if (restored.before !== "" || restored.restore !== true || "text" in restored) throw Error("保存済みの元の認識文が復元に使われません");
  get("review-only").click();
  if (get("segments").querySelectorAll("article").length !== 2) throw Error("認識と推定の要確認行を絞り込めません");
  load("proposal", [change]);
  await until(() => checks().length === 1, "新しい補正案を表示できません");
  location.hash = "test";
  await until(() => get("title").textContent === "会議.wav", "録音切替に失敗しました");
  if (checks().length || get("proposal-file").files.length || get("text-review").open) throw Error("別の録音に補正案が残っています");
});
