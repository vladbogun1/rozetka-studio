"use strict";
/* Rozetka Studio — интерфейс. Без фреймворков: состояние в S, рендер функциями. */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const S = {
  settings: {}, jobs: [], busy: null, sel: null, since: 0, events: [], post: null, job: null,
  draft: null, dirty: false, pollT: null, goods: { status: "all", page: 1, items: [], count: 0 },
  descLang: "ua", descMode: "preview", codex: null, update: null,
};

/* ---------- helpers ---------- */
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", "X-Studio": "1" }, body: JSON.stringify(body),
  };
  let r;
  try { r = await fetch(path, opt); } catch (e) { throw new Error("Программа не отвечает — окно консоли закрыто?"); }
  const data = await r.json().catch(() => ({ ok: false, error: "Странный ответ сервера" }));
  if (!data.ok) throw new Error(data.error || "Ошибка");
  return data;
}
let toastT;
function toast(msg, kind = "") {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast show " + kind;
  clearTimeout(toastT); toastT = setTimeout(() => t.className = "toast", kind === "err" ? 7000 : 3500);
}
function confirmBox(title, html, yes = "Да") {
  const d = $("#confirm");
  $("#confirm-title").textContent = title; $("#confirm-body").innerHTML = html; $("#confirm-yes").textContent = yes;
  d.showModal();
  return new Promise(res => d.addEventListener("close", () => res(d.returnValue === "yes"), { once: true }));
}
function money(v) { return v == null || v === "" ? "—" : Number(v).toLocaleString("uk-UA") + " ₴"; }
function ago(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "только что"; if (s < 3600) return Math.floor(s / 60) + " мин назад";
  if (s < 86400) return Math.floor(s / 3600) + " ч назад"; return new Date(ts * 1000).toLocaleDateString("ru-RU");
}
const STATUS = { new: "новая", fetching: "читаю пост", running: "Codex работает", ready: "черновик", failed: "ошибка", created: "создан", sending: "отправляю" };
const ALLOWED = new Set(["P", "UL", "OL", "LI", "B", "STRONG", "I", "EM", "BR", "H3", "H4", "SPAN"]);
function safeHtml(html) {
  const doc = new DOMParser().parseFromString(`<div>${html || ""}</div>`, "text/html");
  const walk = el => {
    for (const c of [...el.children]) {
      if (!ALLOWED.has(c.tagName)) { c.replaceWith(document.createTextNode(c.textContent)); continue; }
      for (const a of [...c.attributes]) c.removeAttribute(a.name);
      walk(c);
    }
  };
  const root = doc.body.firstChild; walk(root); return root.innerHTML;
}
function lightbox(src) {
  const lb = document.createElement("div"); lb.className = "lightbox"; lb.innerHTML = `<img src="${esc(src)}">`;
  lb.onclick = () => lb.remove(); document.body.append(lb);
}
const photoUrl = (key, f) => `/work/${encodeURIComponent(key)}/${encodeURIComponent(f)}`;

/* ---------- tabs ---------- */
$$(".tab").forEach(b => b.onclick = () => showTab(b.dataset.tab));
function showTab(t) {
  $$(".tab").forEach(b => b.classList.toggle("active", b.dataset.tab === t));
  $$(".view").forEach(v => v.classList.toggle("active", v.id === "view-" + t));
  if (t === "goods" && !S.goods.items.length) loadGoods(true);
  if (t === "settings") renderSettings();
}

/* ---------- общее состояние ---------- */
async function loadState() {
  try {
    const d = await api("/api/state");
    S.settings = d.settings; S.jobs = d.jobs; S.busy = d.busy;
    renderJobs(); renderChips(); renderOnboarding();
  } catch (e) { setChip("#chip-rozetka", "bad", "нет связи"); }
}
async function loadCodex(refresh) {
  try { S.codex = (await api("/api/codex" + (refresh ? "?refresh=1" : ""))).codex; } catch (e) { S.codex = { found: false, hint: e.message }; }
  renderChips(); renderOnboarding(); if ($("#view-settings").classList.contains("active")) renderSettings();
}
async function loadUpdate(refresh) {
  try { S.update = (await api("/api/update" + (refresh ? "?refresh=1" : ""))).update; } catch (e) { S.update = { error: e.message }; }
  const u = S.update || {};
  const chip = $("#chip-update");
  chip.classList.toggle("hidden", !u.available);
  chip.textContent = "Обновить до " + (u.latest || "");
  if ($("#view-settings").classList.contains("active")) renderSettings();
}
function setChip(sel, cls, text) {
  const c = $(sel); c.className = "chip " + cls; c.innerHTML = `<i></i>${esc(text)}`;
}
function renderChips() {
  const c = S.codex;
  if (!c) setChip("#chip-codex", "", "Codex…");
  else if (!c.found) setChip("#chip-codex", "bad", "Codex не найден");
  else if (!c.logged_in) setChip("#chip-codex", "warn", "Codex: войти");
  else setChip("#chip-codex", "ok", "Codex");
  const s = S.settings;
  if (!s.rozetka_username || !s.has_password) setChip("#chip-rozetka", "warn", "Rozetka: войти");
  else setChip("#chip-rozetka", S.market ? "ok" : "", S.market ? S.market.market : "Rozetka");
}
function renderOnboarding() {
  const s = S.settings, c = S.codex, items = [];
  if (!s.rozetka_username || !s.has_password) items.push("введите логин и пароль менеджера Rozetka");
  if (c && !c.found) items.push("установите Codex (приложение из Microsoft Store или Codex CLI)");
  else if (c && !c.logged_in) items.push("войдите в Codex своим аккаунтом ChatGPT");
  const ob = $("#onboarding");
  ob.classList.toggle("hidden", !items.length);
  ob.innerHTML = items.length ? `<b>Перед началом:</b> ${items.map(esc).join("; ")}. <a id="ob-go">Открыть настройки →</a>` : "";
  const go = $("#ob-go"); if (go) go.onclick = () => showTab("settings");
}

/* ---------- задачи ---------- */
function renderJobs() {
  const el = $("#jobs-list");
  if (!S.jobs.length) { el.innerHTML = `<p class="muted pad">Пока пусто. Вставьте ссылку сверху.</p>`; return; }
  el.innerHTML = S.jobs.map(j => `
    <div class="job ${j.key === S.sel ? "sel" : ""}" data-key="${esc(j.key)}">
      ${j.photo ? `<img src="${photoUrl(j.key, j.photo)}" alt="">` : `<div class="noimg"></div>`}
      <div style="min-width:0">
        <div class="t">${esc(j.title || j.key)}</div>
        <div class="k"><span class="pill ${esc(j.status)}">${esc(STATUS[j.status] || j.status)}</span>${esc(ago(j.updated_at))}</div>
      </div>
    </div>`).join("");
  $$(".job", el).forEach(n => n.onclick = () => selectJob(n.dataset.key));
}

$("#link-form").onsubmit = async e => {
  e.preventDefault();
  const url = $("#link-input").value.trim();
  if (!url) return;
  $("#link-go").disabled = true;
  try {
    const d = await api("/api/start", { url });
    $("#link-input").value = "";
    await loadState();
    selectJob(d.key, true);
  } catch (err) { toast(err.message, "err"); }
  finally { $("#link-go").disabled = false; }
};

async function selectJob(key, fresh) {
  if (key === S.sel && !fresh) return;
  if (S.dirty && S.sel && S.sel !== key) {
    if (!await confirmBox("Есть несохранённые правки", "Перейти к другой задаче и потерять правки карточки?", "Перейти")) return;
  }
  S.sel = key; S.since = 0; S.events = []; S.draft = null; S.dirty = false; S.post = null;
  $("#feed").innerHTML = ""; renderJobs(); renderDraft();
  await poll(true);
}

async function poll(withDraft) {
  clearTimeout(S.pollT);
  if (!S.sel) return;
  const key = S.sel;
  try {
    const d = await api(`/api/job?key=${encodeURIComponent(key)}&since=${S.since}${withDraft ? "&draft=1" : ""}`);
    if (key !== S.sel) return;
    const prevStatus = S.job && S.job.status;
    S.job = d.job; S.busy = d.busy;
    if (d.post && !S.post) { S.post = d.post; renderPost(); }
    let needDraft = false;
    for (const ev of d.events) { addEvent(ev); if (ev.kind === "draft" || ev.kind === "created") needDraft = true; }
    S.since += d.events.length;
    if (withDraft && d.draft !== undefined) {
      if (!S.dirty || prevStatus === "running") { S.draft = d.draft; S.dirty = false; renderDraft(); }
    }
    else if (needDraft || (prevStatus && prevStatus !== d.job.status)) { return poll(true); }
    renderRunState();
    const j = S.jobs.find(x => x.key === key);
    if (j && (j.status !== d.job.status || j.title !== d.job.title)) { Object.assign(j, d.job); renderJobs(); }
  } catch (e) { /* сеть моргнула — попробуем ещё */ }
  const running = S.job && ["fetching", "running"].includes(S.job.status);
  S.pollT = setTimeout(() => poll(false), running ? 800 : 4000);
}

function renderRunState() {
  const j = S.job || {};
  const running = ["fetching", "running", "sending"].includes(j.status);
  $("#draft").classList.toggle("locked", running);
  const rs = $("#run-state");
  rs.className = "run-state" + (running ? " on" : "");
  rs.textContent = running ? (j.status === "fetching" ? "читаю пост…" : "работает…") : (STATUS[j.status] || "");
  $("#btn-stop").classList.toggle("hidden", !running);
  $("#btn-redo").classList.toggle("hidden", running || !S.sel || j.status === "created");
  $("#btn-del").classList.toggle("hidden", running || !S.sel);
  const canRefine = !running && !!j.thread_id && !S.busy;
  $("#refine-input").disabled = !canRefine; $("#refine-go").disabled = !canRefine;
  $("#draft-state").textContent = j.created ? `создан · item_id ${j.created.item_id ?? ""}` : (S.dirty ? "есть правки" : "");
  const hasDraft = !!S.draft;
  $("#btn-save").disabled = !hasDraft || running || !S.dirty;
  $("#btn-check").disabled = !hasDraft || running;
  $("#btn-send").disabled = !hasDraft || running || j.status === "created";
  $("#btn-send").textContent = j.status === "created" ? "Уже создан" : "Создать на Rozetka";
}

/* ---------- лента Codex ---------- */
function renderPost() {
  const p = S.post; if (!p) return;
  const card = document.createElement("div");
  card.className = "post-card";
  card.innerHTML = `
    <div class="photos">${p.photos.map(f => `<img src="${photoUrl(S.sel, f)}" alt="">`).join("") || `<span class="muted">без фото</span>`}</div>
    <details><summary>Текст поста · <a href="${esc(p.source)}" target="_blank" rel="noopener" style="color:var(--blue)">открыть в Telegram</a></summary>
    <div class="txt">${esc(p.text)}</div></details>`;
  $$("img", card).forEach(i => i.onclick = () => lightbox(i.src));
  $("#feed").prepend(card);
}

function addEvent(ev) {
  const feed = $("#feed");
  const id = ev.id ? `ev-${ev.id}` : null;
  let el = id ? feed.querySelector(`[data-id="${id}"]`) : null;
  const html = evHtml(ev);
  if (html == null) return;
  if (el) {
    if (ev.kind === "command") {          // не схлопывать открытый вывод при обновлении
      const open = el.open; el.outerHTML = html; el = feed.querySelector(`[data-id="${id}"]`); if (el && open) el.open = true;
    } else el.outerHTML = html;
  } else {
    const nearBottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 120;
    feed.insertAdjacentHTML("beforeend", html);
    if (nearBottom) feed.scrollTop = feed.scrollHeight;
  }
}
function evHtml(ev) {
  const id = ev.id ? ` data-id="ev-${esc(ev.id)}"` : "";
  switch (ev.kind) {
    case "status": return `<div class="ev ev-status">${esc(ev.text)}</div>`;
    case "post": return `<div class="ev ev-status">${esc(ev.text)}</div>`;
    case "message": return `<div class="ev ev-msg"${id}><span class="who">Codex</span>${esc(ev.text)}</div>`;
    case "reasoning": return ev.text ? `<div class="ev ev-think"${id}>${esc(ev.text)}</div>` : null;
    case "command": {
      const st = ev.status === "in_progress" || ev.exit_code == null ? `<span class="x run">выполняется</span>`
        : ev.exit_code === 0 ? `<span class="x ok">✓</span>` : `<span class="x bad">код ${esc(ev.exit_code)}</span>`;
      const kind = /\slookup\s+(\w+)/.exec(ev.command || "");
      const tag = kind ? `справочник: ${kind[1]}` : "команда";
      const cmd = kind ? (ev.command.split(/\slookup\s+/)[1] || "") : ev.command;
      return `<details class="ev ev-cmd"${id}><summary><span class="tag">${esc(tag)}</span><span class="c">${esc(cmd)}</span>${st}</summary>
        <pre>${esc(prettyOut(ev.output) || "…")}</pre></details>`;
    }
    case "file": {
      const ch = (ev.changes || []).map(c => `${c.kind === "add" ? "+" : "✎"} ${(c.path || "").split(/[\\/]/).pop()}`).join("  ");
      return `<div class="ev ev-file"${id}>${esc(ch || "изменён файл")}</div>`;
    }
    case "todo": return `<div class="ev ev-status"${id}>план: ${esc((ev.items || []).map(i => (i.completed ? "✓ " : "· ") + i.text).join("  "))}</div>`;
    case "search": return `<div class="ev ev-status"${id}>поиск в интернете: ${esc(ev.query || "")}</div>`;
    case "error": return `<div class="ev ev-err">${esc(ev.text)}${ev.detail ? `<details><summary>подробности</summary><pre>${esc(ev.detail)}</pre></details>` : ""}</div>`;
    case "warn": return `<div class="ev ev-warn"${id}>${esc(ev.text)}</div>`;
    case "usage": {
      const u = ev.usage || {};
      return `<div class="ev ev-usage">токены: ${(u.input_tokens || 0).toLocaleString("ru-RU")} → ${(u.output_tokens || 0).toLocaleString("ru-RU")}</div>`;
    }
    case "draft": return `<div class="ev ev-ok">✓ ${esc(ev.text)} — проверьте справа</div>`;
    case "created": return `<div class="ev ev-ok">🎉 ${esc(ev.text)}</div>`;
    case "user": return `<div class="ev ev-user">${esc(ev.text)}</div>`;
    default: return null;
  }
}
function prettyOut(s) {
  if (!s) return s;
  const t = s.trim();
  if (t.startsWith("[") || t.startsWith("{")) {
    try {
      const v = JSON.parse(t);
      if (Array.isArray(v)) return v.map(r => typeof r === "object" ? Object.values(r).filter(x => x !== null && x !== false).join(" · ") : r).join("\n");
      return JSON.stringify(v, null, 1);
    } catch (e) { /* как есть */ }
  }
  return s;
}

$("#btn-redo").onclick = async () => {
  const j = S.job || {};
  if (!await confirmBox("Собрать карточку заново?", "<p>Codex начнёт с нуля: заново прочитает пост и соберёт черновик. Текущий черновик и ваши правки удалятся.</p>", "Сделать заново")) return;
  try {
    const d = await api("/api/start", { url: j.url, fresh: true });
    S.dirty = false;
    await loadState();
    await selectJob(d.key, true);
  } catch (e) { toast(e.message, "err"); }
};
$("#btn-del").onclick = async () => {
  const j = S.job || {};
  const note = j.status === "created" ? "<p>Товар на Rozetka останется — удалится только запись в программе.</p>" : "";
  if (!await confirmBox("Удалить задачу?", `<p>Черновик и фото этой задачи удалятся из программы.</p>${note}`, "Удалить")) return;
  try {
    await api("/api/delete", { key: S.sel });
    clearTimeout(S.pollT);
    S.sel = null; S.job = null; S.draft = null; S.dirty = false; S.post = null;
    $("#feed").innerHTML = '<div class="empty"><div class="empty-art">✦</div><p>Задача удалена. Вставьте ссылку на пост сверху.</p></div>';
    renderDraft(); renderRunState();
    await loadState();
    if (S.jobs[0]) selectJob(S.jobs[0].key);
    toast("Задача удалена", "ok");
  } catch (e) { toast(e.message, "err"); }
};
$("#btn-stop").onclick = async () => { try { await api("/api/cancel", { key: S.sel }); } catch (e) { toast(e.message, "err"); } };
$("#refine-form").onsubmit = async e => {
  e.preventDefault();
  const text = $("#refine-input").value.trim(); if (!text) return;
  try {
    if (S.dirty) await saveDraft(true);
    await api("/api/refine", { key: S.sel, text });
    $("#refine-input").value = "";
    S.job.status = "running"; renderRunState(); poll(false);
  } catch (err) { toast(err.message, "err"); }
};

/* ---------- карточка ---------- */
const STATES = [[1, "Новый"], [0, "Б/В"], [2, "Відновлений"], [3, "Уцінка"]];
function calcPrice(sp) {
  const s = S.settings; if (!sp) return null;
  let p = Number(sp); const v = Number(s.markup_value || 0);
  if (s.markup_type === "percent") p *= 1 + v / 100; else if (s.markup_type === "fixed") p += v;
  p = Math.round(p * 10000) / 10000;   // 85000 * 1.1 = 93500.00000000001
  const step = Number(s.round_to || 1);
  return step > 1 ? Math.ceil(p / step) * step : Math.round(p);
}
function markupText() {
  const s = S.settings;
  if (s.markup_type === "percent") return `+${s.markup_value}%`;
  if (s.markup_type === "fixed") return `+${s.markup_value} ₴`;
  return "без наценки";
}
function paramValue(p) {
  if (Array.isArray(p.value)) return p.value.map(v => v.value ?? v.title ?? v.id).join(", ");
  if (typeof p.value === "boolean") return p.value ? "так" : "ні";
  return p.value_ua ?? p.value ?? "";
}
function renderDraft() {
  const el = $("#draft"), d = S.draft;
  renderRunState();
  if (!d) { el.innerHTML = `<p class="muted pad">Черновик появится, когда Codex закончит.</p>`; return; }
  const photos = (S.post && S.post.photos) || [];
  const chosen = (d.pictures || []).map(p => p.file).filter(Boolean);
  const doubts = d._doubts && d._doubts.length ? `<div class="doubts"><b>Codex просит проверить:</b><ul>${d._doubts.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>` : "";
  const desc = S.descLang === "ua" ? d.description_ua : d.description;
  el.innerHTML = `
    ${doubts}
    <div class="sub">Фото <span class="muted" style="text-transform:none;letter-spacing:0">— нажмите, чтобы убрать/вернуть; первое — главное</span></div>
    <div class="d-photos">${photos.map(f => {
      const i = chosen.indexOf(f);
      return `<div class="d-photo ${i >= 0 ? "on" : ""}" data-f="${esc(f)}"><img src="${photoUrl(S.sel, f)}" alt=""><span class="n">${i + 1}</span></div>`;
    }).join("")}</div>

    <label>Название (укр.)<textarea data-k="name_ua" rows="2">${esc(d.name_ua)}</textarea></label>
    <label>Название (рус.)<textarea data-k="name" rows="2">${esc(d.name)}</textarea></label>

    <div class="price-box">
      <label>Цена поставщика<input type="number" data-k="_supplier_price" value="${esc(d._supplier_price ?? "")}"></label>
      <span class="arrow">→</span>
      <label class="price-big">Цена на Rozetka<input type="number" data-k="price" value="${esc(d.price ?? "")}"></label>
    </div>
    <div class="price-note">${d._price_manual ? `цена введена вручную · <a href="#" id="price-auto" style="color:var(--green2)">считать по наценке</a>` : `наценка ${esc(markupText())}, округление до ${esc(S.settings.round_to)} ₴ — меняется в «Настройках»`}</div>

    <div class="grid2">
      <label>Состояние<select data-k="state" data-num="1">${STATES.map(([v, t]) => `<option value="${v}" ${Number(d.state ?? 1) === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      <label>Количество<input type="number" min="0" data-k="stock_quantity" data-num="1" value="${esc(d.stock_quantity ?? 1)}"></label>
    </div>
    ${Number(d.state) === 3 ? `<label>Дефект (укр.)<input data-k="docket_ua" value="${esc(d.docket_ua || "")}"></label><label>Дефект (рус.)<input data-k="docket" value="${esc(d.docket || "")}"></label>` : ""}
    <div class="meta-line">
      <span class="pill">категория: ${esc(d._category || "")} #${esc(d.category_id ?? "—")}</span>
      <span class="pill">бренд: ${esc(d._producer || (d.producer && d.producer.title) || "")} #${esc(d.producer ? d.producer.id : "—")}</span>
      ${d.series && d.series.title ? `<span class="pill">серия: ${esc(d.series.title)}</span>` : ""}
      <span class="pill">артикул: ${esc(d.price_offer_id || "")}</span>
    </div>

    <div class="sub">Характеристики · ${(d.params || []).length}</div>
    <table class="params">${(d.params || []).map((p, i) => `
      <tr><td>${esc(p.title)}</td><td>${paramEditor(p, i)}</td><td><button class="del" data-del="${i}" title="Убрать">×</button></td></tr>`).join("")}
    </table>

    <div class="sub">Описание
      <span class="seg" style="margin-left:auto"><button data-lang="ua" class="${S.descLang === "ua" ? "on" : ""}">укр</button><button data-lang="ru" class="${S.descLang === "ru" ? "on" : ""}">рус</button></span>
      <span class="seg"><button data-mode="preview" class="${S.descMode === "preview" ? "on" : ""}">вид</button><button data-mode="html" class="${S.descMode === "html" ? "on" : ""}">HTML</button></span>
    </div>
    ${S.descMode === "preview" ? `<div class="desc-preview">${safeHtml(desc)}</div>`
      : `<textarea data-k="${S.descLang === "ua" ? "description_ua" : "description"}" rows="10" style="font-family:var(--mono);font-size:12.5px">${esc(desc)}</textarea>`}

    <label class="switch"><input type="checkbox" data-k="is_approve" ${d.is_approve ? "checked" : ""}><span></span>Сразу отправить на модерацию</label>
  `;
  bindDraft();
}
function paramEditor(p, i) {
  if (["Text", "TextArea", "TextInput"].includes(p.type)) return `<input data-p="${i}" data-pt="text" value="${esc(p.value_ua ?? p.value ?? "")}">`;
  if (["Integer", "Decimal"].includes(p.type)) return `<input type="number" step="any" data-p="${i}" data-pt="num" value="${esc(p.value ?? "")}">`;
  if (p.type === "CheckBox") return `<input type="checkbox" data-p="${i}" data-pt="bool" ${p.value ? "checked" : ""} style="width:auto">`;
  return esc(paramValue(p));
}
function touch() { S.dirty = true; renderRunState(); }
function bindDraft() {
  const d = S.draft, el = $("#draft");
  $$("[data-k]", el).forEach(inp => {
    const ev = inp.type === "checkbox" || inp.tagName === "SELECT" ? "change" : "input";
    inp.addEventListener(ev, () => {
      const k = inp.dataset.k;
      let v = inp.type === "checkbox" ? inp.checked : inp.value;
      if ((inp.type === "number" || inp.dataset.num) && v !== "" && typeof v === "string") v = Number(v);
      if (v === "") v = null;
      d[k] = v;
      if (k === "price") d._price_manual = true;
      if (k === "_supplier_price" && !d._price_manual) { d.price = calcPrice(v); const pi = $('[data-k="price"]', el); if (pi) pi.value = d.price ?? ""; }
      touch();
      if (k === "state") renderDraft();
    });
  });
  $$("[data-p]", el).forEach(inp => inp.addEventListener(inp.type === "checkbox" ? "change" : "input", () => {
    const p = d.params[Number(inp.dataset.p)];
    if (inp.dataset.pt === "bool") p.value = inp.checked;
    else if (inp.dataset.pt === "num") p.value = inp.value === "" ? null : Number(inp.value);
    else { if (p.value_ua === undefined || p.value === p.value_ua) p.value = inp.value; p.value_ua = inp.value; }
    touch();
  }));
  $$("[data-del]", el).forEach(b => b.onclick = () => { d.params.splice(Number(b.dataset.del), 1); touch(); renderDraft(); });
  $$(".d-photo", el).forEach(n => n.onclick = () => {
    const f = n.dataset.f; d.pictures = d.pictures || [];
    const i = d.pictures.findIndex(p => p.file === f);
    if (i >= 0) d.pictures.splice(i, 1); else d.pictures.push({ file: f });
    touch(); renderDraft();
  });
  $$("[data-lang]", el).forEach(b => b.onclick = () => { S.descLang = b.dataset.lang; renderDraft(); });
  $$("[data-mode]", el).forEach(b => b.onclick = () => { S.descMode = b.dataset.mode; renderDraft(); });
  const pa = $("#price-auto");
  if (pa) pa.onclick = e => { e.preventDefault(); d._price_manual = false; d.price = calcPrice(d._supplier_price); touch(); renderDraft(); };
}
async function saveDraft(silent) {
  const r = await api("/api/draft", { key: S.sel, draft: S.draft });
  S.draft = r.draft; S.dirty = false; renderDraft();
  if (!silent) toast("Сохранено", "ok");
}
$("#btn-save").onclick = () => saveDraft().catch(e => toast(e.message, "err"));
$("#btn-check").onclick = async () => {
  try {
    if (S.dirty) await saveDraft(true);
    const r = await api("/api/check", { key: S.sel });
    toast(r.warnings.length ? "Можно создавать, но:\n• " + r.warnings.join("\n• ") : "Всё заполнено — можно создавать ✓", r.warnings.length ? "" : "ok");
  } catch (e) { toast(e.message, "err"); }
};
$("#btn-send").onclick = async () => {
  try {
    if (S.dirty) await saveDraft(true);
    const c = await api("/api/check", { key: S.sel });
    const d = S.draft;
    const ok = await confirmBox("Создать товар на Rozetka?", `
      <p><b>${esc(d.name_ua)}</b></p>
      <p>Цена: <b>${money(d.price)}</b> · количество ${esc(d.stock_quantity)} · фото ${(d.pictures || []).length} · характеристик ${(d.params || []).length}</p>
      <p>${d.is_approve ? "Товар сразу уйдёт на модерацию." : "Товар появится в кабинете, на модерацию отправите сами."}</p>
      ${c.warnings.length ? `<div class="doubts">${c.warnings.map(esc).join("<br>")}</div>` : ""}`, "Создать");
    if (!ok) return;
    $("#btn-send").disabled = true;
    const r = await api("/api/send", { key: S.sel });
    toast(`Создано на Rozetka · item_id ${r.item && r.item.item_id}`, "ok");
    S.goods.items = [];
    poll(true); loadState();
  } catch (e) { toast(e.message, "err"); renderRunState(); }
};
window.addEventListener("beforeunload", e => { if (S.dirty) { e.preventDefault(); e.returnValue = ""; } });

/* ---------- мои товары ---------- */
$$("#goods-status button").forEach(b => b.onclick = () => {
  $$("#goods-status button").forEach(x => x.classList.toggle("on", x === b));
  S.goods.status = b.dataset.s; loadGoods(true);
});
$("#goods-search").oninput = renderGoods;
$("#goods-more").onclick = () => loadGoods(false);
async function loadGoods(reset) {
  const g = S.goods;
  if (reset) { g.page = 1; g.items = []; $("#goods-grid").innerHTML = `<p class="muted">Загружаю…</p>`; }
  try {
    const d = await api(`/api/goods?status=${g.status}&page=${g.page}&pageSize=60`);
    g.items = g.items.concat(d.items); g.count = d.count || g.items.length; g.page += 1;
    renderGoods();
  } catch (e) { $("#goods-grid").innerHTML = `<p class="ev-err">${esc(e.message)}</p>`; }
  loadHistory();
}
function renderGoods() {
  const g = S.goods, q = $("#goods-search").value.trim().toLowerCase();
  const items = q ? g.items.filter(i => (i.name || "").toLowerCase().includes(q) || String(i.offer_id || "").toLowerCase().includes(q)) : g.items;
  $("#goods-count").textContent = `${g.items.length} из ${g.count}`;
  $("#goods-more").classList.toggle("hidden", g.items.length >= g.count);
  $("#goods-grid").innerHTML = items.map(i => `
    <div class="g">
      <div class="img">${i.photo ? `<img src="${esc(i.photo)}" alt="" loading="lazy">` : "нет фото"}</div>
      <div class="b">
        <div class="nm">${esc(i.name)}</div>
        <div class="pr">${money(i.price)}${i.price_old && i.price_old > i.price ? `<s>${money(i.price_old)}</s>` : ""}</div>
        ${i.error ? `<div class="er">${esc(i.error)}</div>` : ""}
        <div class="ft">
          <span class="pill">${esc(i.status || "")}</span>
          <span class="pill">${esc(i.available || "")} · ${esc(i.stock ?? 0)} шт</span>
          ${i.url ? `<a href="${esc(i.url)}" target="_blank" rel="noopener">на сайте →</a>` : ""}
        </div>
      </div>
    </div>`).join("") || `<p class="muted">Ничего не найдено.</p>`;
}
async function loadHistory() {
  try {
    const h = (await api("/api/history")).history;
    $("#history").innerHTML = h.length ? h.map(r => `
      <div class="h"><span class="muted">${esc(r.at)}</span><span class="t">${esc(r.name_ua)}</span><b>${money(r.price)}</b>
      <span class="muted">item_id ${esc(r.item_id)}</span><a href="${esc(r.source)}" target="_blank" rel="noopener">пост</a></div>`).join("")
      : `<p class="muted">Пока ничего.</p>`;
  } catch (e) { /* не критично */ }
}

/* ---------- настройки ---------- */
function renderSettings() {
  const s = S.settings;
  if (document.activeElement && document.activeElement.closest && document.activeElement.closest("#view-settings")) {
    renderCodexKv(); renderUpdateKv(); return;   // не сбивать ввод
  }
  $("#s-user").value = s.rozetka_username || "";
  $("#s-pass").placeholder = s.has_password ? "сохранён — введите, чтобы сменить" : "пароль";
  $("#s-mtype").value = s.markup_type || "percent";
  $("#s-mval").value = s.markup_value ?? 0;
  $("#s-round").value = s.round_to ?? 100;
  $("#s-warranty").value = s.warranty || "";
  $("#s-delivery").value = s.delivery_text || "";
  $("#s-approve").checked = !!s.is_approve;
  $("#s-codex-path").value = s.codex_path || "";
  $("#s-codex-model").value = s.codex_model || "";
  renderExample(); renderCodexKv(); renderUpdateKv();
}
function renderExample() {
  const tmp = { markup_type: $("#s-mtype").value, markup_value: $("#s-mval").value, round_to: $("#s-round").value };
  const saved = S.settings; S.settings = { ...saved, ...tmp };
  $("#s-example").value = `10 000 ₴ → ${money(calcPrice(10000))}`;
  S.settings = saved;
}
["#s-mtype", "#s-mval", "#s-round"].forEach(id => $(id).addEventListener("input", renderExample));
function renderCodexKv() {
  const c = S.codex;
  $("#s-codex").innerHTML = !c ? "<dt>…</dt><dd></dd>" : c.found
    ? `<dt>Статус</dt><dd>${c.logged_in ? "✓ вход выполнен" : "⚠ нужно войти"}</dd><dt>Версия</dt><dd>${esc(c.version || "")}</dd><dt>Путь</dt><dd>${esc(c.path)}</dd>${c.hint ? `<dt></dt><dd class="muted">${esc(c.hint)}</dd>` : ""}`
    : `<dt>Статус</dt><dd>✗ не найден</dd><dt></dt><dd class="muted">${esc(c.hint || "")}</dd>`;
}
function renderUpdateKv() {
  const u = S.update || {};
  $("#s-update").innerHTML = `<dt>Версия</dt><dd>${esc(u.current || S.version || "")}</dd>
    <dt>На GitHub</dt><dd>${esc(u.latest || "—")}${u.available ? " — доступно обновление" : ""}</dd>
    ${u.error ? `<dt></dt><dd class="muted">${esc(u.error)}</dd>` : ""}
    ${u.available && u.notes ? `<dt>Что нового</dt><dd style="white-space:pre-wrap">${esc(u.notes)}</dd>` : ""}
    ${u.available && !u.can_install ? `<dt></dt><dd class="muted">Запуск из исходников — обновите git pull.</dd>` : ""}`;
  $("#s-upd-install").classList.toggle("hidden", !(u.available && u.can_install));
}
$("#s-login").onclick = async () => {
  const res = $("#s-login-res"); res.textContent = "проверяю…"; res.className = "muted";
  try {
    const body = { rozetka_username: $("#s-user").value.trim() };
    if ($("#s-pass").value) body.rozetka_password = $("#s-pass").value;
    S.settings = (await api("/api/settings", body)).settings;
    $("#s-pass").value = "";
    const m = (await api("/api/rozetka/login", {})).market;
    S.market = m;
    res.textContent = `✓ ${m.market} · ${m.can_create_items ? "можно создавать товары" : "НЕТ права создавать товары — попросите в Rozetka"}`;
    res.style.color = m.can_create_items ? "var(--green2)" : "var(--amber)";
    renderChips(); renderOnboarding(); renderSettings();
  } catch (e) { res.textContent = "✗ " + e.message; res.style.color = "var(--red)"; }
};
$("#s-save").onclick = async () => {
  try {
    S.settings = (await api("/api/settings", {
      markup_type: $("#s-mtype").value, markup_value: Number($("#s-mval").value || 0), round_to: Number($("#s-round").value || 1),
      warranty: $("#s-warranty").value.trim(), delivery_text: $("#s-delivery").value.trim(), is_approve: $("#s-approve").checked,
      codex_path: $("#s-codex-path").value.trim(), codex_model: $("#s-codex-model").value.trim(),
    })).settings;
    $("#s-save-res").textContent = "✓ сохранено"; setTimeout(() => $("#s-save-res").textContent = "", 2500);
    if (S.draft) renderDraft();
    loadCodex(true);
  } catch (e) { toast(e.message, "err"); }
};
$("#s-codex-login").onclick = async () => {
  try { await api("/api/codex/login", {}); toast("Открылось окно входа в Codex. После входа нажмите «Проверить снова»."); }
  catch (e) { toast(e.message, "err"); }
};
$("#s-codex-refresh").onclick = () => loadCodex(true);
$("#s-upd-check").onclick = () => loadUpdate(true);
async function installUpdate() {
  const u = S.update || {};
  if (!await confirmBox(`Обновить до ${u.latest}?`, `<p>Программа скачает новую версию и перезапустится — окно консоли откроется заново.</p>${u.notes ? `<pre style="white-space:pre-wrap">${esc(u.notes)}</pre>` : ""}`, "Обновить")) return;
  try {
    await api("/api/update/install", {});
    toast("Скачиваю обновление… страница обновится сама");
    const wait = async () => {
      try { const p = await api("/api/ping"); if (p.version !== (u.current || S.version)) return location.reload(); } catch (e) { /* перезапуск */ }
      setTimeout(wait, 2000);
    };
    setTimeout(wait, 4000);
  } catch (e) { toast(e.message, "err"); }
}
$("#s-upd-install").onclick = installUpdate;
$("#chip-update").onclick = installUpdate;
$("#chip-rozetka").onclick = () => showTab("settings");
$("#chip-codex").onclick = () => showTab("settings");

/* ---------- старт ---------- */
(async () => {
  await loadState();
  const first = S.jobs.find(j => ["fetching", "running"].includes(j.status)) || S.jobs[0];
  if (first) selectJob(first.key);
  loadCodex(false);
  loadUpdate(false);
  if (S.settings.rozetka_username && S.settings.has_password) {
    api("/api/rozetka/login", {}).then(r => { S.market = r.market; renderChips(); }).catch(() => setChip("#chip-rozetka", "bad", "Rozetka: ошибка входа"));
  }
  setInterval(loadState, 6000);
  setInterval(() => loadUpdate(false), 30 * 60 * 1000);
})();
