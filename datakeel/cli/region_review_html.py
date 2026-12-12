# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Render a self-contained, offline review queue with no ranking or scoring information."""

import json
from base64 import b64encode
from hashlib import sha256

from datakeel.cli.blind_reviews import BlindTemplate

_STYLE = """
:root {
  --sheet:#fffefa; --paper:#f7f5ee; --ink:#1b1d22; --muted:#5f5c55; --rule:#d9d4c7;
  --pencil:#2459a8; --wash:#e2e9f4; --red:#b6301b; --ok:#536a1c;
  font:15px/1.5 -apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
  background:var(--paper); color:var(--ink); font-variant-numeric:tabular-nums;
}
* {box-sizing:border-box}
[hidden] {display:none!important}
body {margin:0 auto; max-width:1180px; padding:0 28px 24px}
header, .bar, .buttons {display:flex; align-items:center; gap:12px}
header, .bar {justify-content:space-between}
header {padding:16px 0; border-bottom:1px solid var(--rule)}
h1 {font:600 20px/1.3 Georgia,"Songti SC",serif; margin:0}
h1 b {color:var(--pencil); padding-right:12px; border-right:1px solid var(--rule)}
h1 span {padding-left:12px}
main {display:grid; grid-template-columns:minmax(0,1fr) 340px; gap:20px; margin-top:20px}
section, aside {background:var(--sheet); border:1px solid var(--rule); border-radius:9px}
section {padding:14px; display:flex; flex-direction:column; gap:14px}
aside {padding:20px}
button, input {
  background:var(--sheet); color:inherit; border:1px solid var(--rule);
  border-radius:6px; font:inherit; min-height:38px; padding:6px 12px;
}
input {display:block; width:100%; min-width:0; margin-top:5px}
input[aria-invalid=true] {border-color:var(--red)}
button {cursor:pointer; font-weight:500}
button:enabled:hover {border-color:var(--pencil)}
button:disabled {opacity:.46; cursor:default}
button[aria-pressed=true] {color:var(--pencil); border-color:currentColor; background:var(--wash)}
:focus-visible {outline:2px solid var(--pencil); outline-offset:2px}
small, #feedback, .compact, #unfinished {font-size:13px}
small, #feedback {color:var(--muted)}
small {display:block; margin-top:5px}
.compact {min-height:30px; padding:4px 10px}
#stage {
  display:flex; flex:1 0 auto; overflow:auto; height:clamp(310px,52vh,660px);
  background:#24272d; border-radius:5px; color:#fff;
}
#photo {display:block; margin:auto; width:100%; height:100%; object-fit:contain}
#stage.native #photo {width:auto; height:auto; flex:none}
#message {margin:auto}
#progress {display:block; accent-color:var(--pencil); height:8px; width:100%; margin:12px 0 20px}
fieldset {border:0; margin:0; padding:0; min-width:0}
legend {padding:0 0 6px}
.buttons button {flex:1}
label {display:block; margin-top:14px}
#feedback {margin:14px 0; min-height:20px}
#feedback.done {color:var(--ok)}
#feedback.invalid {color:var(--red)}
#download {width:100%; color:white; background:var(--pencil); border-color:var(--pencil)}
#download:enabled:hover {filter:brightness(.92)}
#unfinished {background:none; border:none; color:var(--pencil); width:100%}
#notice {border-top:1px solid var(--rule); padding-top:12px}
@media(max-width:800px) {
  body {padding:0 12px 16px}
  main {grid-template-columns:minmax(0,1fr); gap:12px; margin-top:12px}
  section, aside {padding:12px}
  #stage {height:clamp(210px,40vh,460px)}
  #shortcuts {display:none}
  h1 {font-size:17px}
  input {font-size:16px}
}
"""

_MARKUP = """
<header>
  <h1><b>DataKeel</b><span data-t="title"></span></h1>
  <button id="language" class="compact">English</button>
</header>
<noscript>请启用 JavaScript 以复核图片。 Enable JavaScript to review the images.</noscript>
<main>
  <section>
    <div class="bar">
      <strong><span data-t="region"></span> <span id="position" aria-live="polite"></span></strong>
      <button id="zoom" class="compact" aria-pressed="false"></button>
    </div>
    <div id="stage"><img id="photo" alt=""><span id="message" hidden></span></div>
    <div class="bar">
      <button id="previous" data-t="previous"></button>
      <small id="shortcuts" data-t="keys"></small>
      <button id="next" data-t="next"></button>
    </div>
  </section>
  <aside>
    <div class="bar">
      <strong id="heading" data-t="progress"></strong>
      <span id="count"></span>
    </div>
    <progress id="progress" aria-labelledby="heading"></progress>
    <fieldset id="record" disabled>
      <legend data-t="verdict"></legend>
      <div class="buttons">
        <button id="normal" data-t="normal" aria-pressed="false"></button>
        <button id="issue" data-t="issue" aria-pressed="false"></button>
      </div>
      <div id="errorField" hidden>
        <label><span data-t="identifier"></span>
          <input id="errorId" autocomplete="off" spellcheck="false" autocapitalize="off">
        </label>
        <small data-t="reuse"></small>
      </div>
      <label><span data-t="time"></span>
        <input id="reviewMs" inputmode="numeric" autocomplete="off">
      </label>
      <label><span data-t="cost"></span>
        <input id="costNanos" inputmode="numeric" autocomplete="off">
      </label>
      <small data-t="units"></small>
    </fieldset>
    <div id="feedback" role="status"></div>
    <button id="download" disabled data-t="download"></button>
    <button id="unfinished" data-t="unfinished"></button>
    <small id="notice" data-t="notice"></small>
  </aside>
</main>
"""

_SCRIPT = r"""
"use strict";
const $ = id => document.getElementById(id);
const pack = JSON.parse($("pack").textContent);
$("pack").remove();
const form = JSON.parse(new TextDecoder().decode(Uint8Array.from(
  atob(pack.template), c => c.charCodeAt(0)
)));
const inputs = ["errorId", "reviewMs", "costNanos"];
const answers = form.rows.map(() => ({
  choice:"", errorId:"", reviewMs:"", costNanos:"", loaded:false, failed:false
}));
const total = answers.length;
let current = 0, language = 0;
const labels = {
  title:["局部盲审", "Blind region review"],
  region:["图片", "Image"], previous:["← 上一张", "← Previous"], next:["下一张 →", "Next →"],
  keys:["← → 切图 · 1 / 2 选择 · Enter 继续", "← → Browse · 1 / 2 Choose · Enter Continue"],
  fit:["适应窗口", "Fit to view"], native:["导出图 1:1 像素", "Exported image at 1:1"],
  progress:["已完成", "Completed"], verdict:["复核结论", "Verdict"],
  normal:["正常", "Correct"], issue:["有误", "Error"],
  identifier:["独立错误 ID", "Error ID"],
  reuse:["不同错误请用不同 ID。同一错误重复出现时沿用原 ID。",
         "Use a distinct ID per error. Reuse it only for the same underlying error."],
  time:["实际用时 (毫秒)", "Review time (ms)"],
  cost:["实际费用 (人民币纳元)", "Cost (CNY nanos)"],
  units:["1 元 = 10⁹ 纳元。无费用请填 0。", "1 CNY = 10⁹ nanos. Enter 0 if free."],
  download:["下载 reviews.json", "Download reviews.json"],
  unfinished:["跳到未完成项", "Go to an incomplete item"],
  notice:["本页离线处理。全部填完后才能下载。关闭或刷新前请完成并下载。记录不会自动保存。",
          "Works offline. Finish all entries and download before closing or reloading, " +
          "or your work will be lost."],
  loading:["正在载入图片…", "Loading image…"],
  failed:["图片无法读取。请重新生成复核文件。", "Image unavailable. Rebuild the review file."],
  empty:["没有需要复核的图片。", "No images to review."],
  choice:["请选择正常或有误。", "Choose Correct or Error."],
  errorId:["请输入 1 至 200 个 NFC 格式的可见字符。不能包含空格。",
           "Enter 1 to 200 printable NFC characters without spaces."],
  reviewMs:["用时须为 1 至 86,400,000 的整数。", "Enter an integer from 1 to 86,400,000 ms."],
  costNanos:["费用须为 0 至 10,000,000,000,000 的整数。",
             "Enter an integer from 0 to 10,000,000,000,000 nanos."],
  ready:["本张已完成。", "Image reviewed."],
  done:["全部完成。可以下载。", "All done. Ready to download."]
};
const t = key => labels[key][language];

function integer(raw, min, max) {
  return /^[0-9]+$/.test(raw) && Number(raw) >= min && Number(raw) <= max;
}
function missing(row) {
  if (row.failed) return "failed";
  if (!row.loaded) return "loading";
  if (!row.choice) return "choice";
  const id = row.errorId;
  if (row.choice === "issue" && (!id || [...id].length > 200 ||
      /[\p{C}\p{Z}]/u.test(id) || id.normalize("NFC") !== id)) return "errorId";
  if (!integer(row.reviewMs, 1, 86400000)) return "reviewMs";
  if (!integer(row.costNanos, 0, 10000000000000)) return "costNanos";
  return "";
}

function refresh() {
  const row = answers[current];
  const complete = answers.filter(item => !missing(item)).length;
  $("progress").max = total || 1;
  $("progress").value = complete;
  $("count").textContent = complete + " / " + total;
  $("download").disabled = complete !== total;
  $("unfinished").disabled = complete === total;
  $("previous").disabled = current === 0;
  $("next").disabled = current + 1 >= total;
  $("record").disabled = $("zoom").disabled = !row?.loaded;
  $("zoom").textContent = t($("stage").classList.contains("native") ? "fit" : "native");
  $("message").hidden = !!row?.loaded;
  $("photo").hidden = !row?.loaded;
  const reason = row ? missing(row) : "empty";
  if (!$("message").hidden) $("message").textContent = t(reason);
  $("errorField").hidden = row?.choice !== "issue";
  for (const key of ["normal", "issue"]) {
    $(key).setAttribute("aria-pressed", String(row?.choice === key));
  }
  const invalid = reason === "failed" || !!row?.[reason];
  for (const key of inputs) $(key).setAttribute("aria-invalid", String(invalid && key === reason));
  $("feedback").className = invalid ? "invalid" : reason ? "" : "done";
  $("feedback").textContent = t(reason || (complete < total ? "ready" : "done"));
}

function translate() {
  document.documentElement.lang = language ? "en" : "zh-CN";
  document.title = "DataKeel · " + t("title");
  $("language").textContent = language ? "中文" : "English";
  document.querySelectorAll("[data-t]").forEach(el => el.textContent = t(el.dataset.t));
  $("photo").alt = t("region") + " " + $("position").textContent;
  refresh();
}

function show(index) {
  if (index < 0 || index >= total) return;
  current = index;
  const row = answers[index];
  row.loaded = row.failed = false;
  const photo = document.createElement("img");
  photo.id = "photo";
  photo.hidden = true;
  $("photo").replaceWith(photo);
  $("position").textContent = (index + 1) + " / " + total;
  photo.alt = t("region") + " " + $("position").textContent;
  for (const key of inputs) $(key).value = row[key];
  $("stage").classList.remove("native");
  $("zoom").setAttribute("aria-pressed", "false");
  if (document.activeElement instanceof HTMLInputElement) document.activeElement.blur();
  function settle(loaded) {
    if (photo !== $("photo")) return;
    row.loaded = loaded;
    row.failed = !loaded;
    refresh();
  }
  photo.onload = () => settle(true);
  photo.onerror = () => settle(false);
  refresh();
  photo.src = "data:image/jpeg;base64," + pack.images[index];
}

function choose(key) {
  if ($("record").disabled) return;
  answers[current].choice = key;
  refresh();
  $(key === "normal" ? "reviewMs" : "errorId").focus();
}
function advance() {
  const reason = missing(answers[current]);
  if (reason) {
    $(reason === "choice" ? "normal" : reason).focus();
  } else if (current + 1 < total) {
    show(current + 1);
  } else if ($("download").disabled) {
    $("unfinished").click();
  } else {
    $("download").focus();
  }
}

for (const key of inputs) {
  $(key).oninput = () => { answers[current][key] = $(key).value; refresh(); };
}
$("language").onclick = () => { language = 1 - language; translate(); };
$("zoom").onclick = () => {
  const native = $("stage").classList.toggle("native");
  $("zoom").setAttribute("aria-pressed", String(native));
  refresh();
};
$("normal").onclick = () => choose("normal");
$("issue").onclick = () => choose("issue");
$("previous").onclick = () => show(current - 1);
$("next").onclick = () => show(current + 1);
$("unfinished").onclick = () => show(answers.findIndex(missing));
document.addEventListener("keydown", event => {
  if (event.isComposing || event.altKey || event.ctrlKey || event.metaKey || event.repeat) return;
  if (event.target instanceof HTMLInputElement) {
    if (event.key === "Enter") advance();
    else if (event.key === "Escape") event.target.blur();
    return;
  }
  if (event.key === "ArrowLeft") show(current - 1);
  if (event.key === "ArrowRight") show(current + 1);
  if (event.key === "1") choose("normal");
  if (event.key === "2") choose("issue");
});

$("download").onclick = () => {
  if (answers.some(missing)) return;
  const rows = form.rows.map((slot, i) => ({
    ...slot, error_id:answers[i].choice === "normal" ? null : answers[i].errorId,
    review_ms:Number(answers[i].reviewMs), cost_nanos:Number(answers[i].costNanos)
  }));
  const blob = new Blob([JSON.stringify({...form, rows}, null, 2)], {type:"application/json"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "reviews.json";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
};
$("position").textContent = "0 / 0";
translate();
show(0);
"""


def _hash(content: str) -> str:
    return b64encode(sha256(content.encode()).digest()).decode("ascii")


def render_review(template: BlindTemplate, images: tuple[bytes, ...]) -> str:
    """Pair a blank, selection-bound form with metadata-free JPEG crops in review order."""
    if len(images) != len(template.rows):
        message = "Expected one image per review slot"
        raise ValueError(message)
    if any(
        not image.startswith(b"\xff\xd8\xff") or not image.endswith(b"\xff\xd9") for image in images
    ):
        message = "Expected JPEG review images"
        raise ValueError(message)
    # Revalidate blank slots even if a caller copied a model with unchecked updates.
    blank = BlindTemplate.model_validate(template.model_dump())
    payload = json.dumps(
        {
            "template": b64encode(blank.model_dump_json().encode()).decode("ascii"),
            "images": [b64encode(image).decode("ascii") for image in images],
        }
    )
    return f"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:;
connect-src 'none'; base-uri 'none'; form-action 'none';
style-src 'sha256-{_hash(_STYLE)}'; script-src 'sha256-{_hash(_SCRIPT)}'">
<title>DataKeel</title>
<style>{_STYLE}</style>
</head><body>{_MARKUP}
<script id="pack" type="application/json">{payload}</script>
<script>{_SCRIPT}</script>
</body></html>"""
