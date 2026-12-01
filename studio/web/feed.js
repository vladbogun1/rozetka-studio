"use strict";
/* Лента Codex. Шаги одного запуска складываются в сворачиваемый блок: в заголовке «выскакивает» текущий шаг,
   по клику видно всё. Команды переводятся на человеческий («Ищу категорию «Ноутбуки»»), сырой вывод — внутри шага.
   В конце блока — сколько заняло и сколько токенов. Зависит от esc/$/photoUrl/lightbox из app.js. */

const Feed = (() => {
  let group = null;          // открытый блок шагов текущего запуска
  let attrNames = {};        // id характеристики → название (из ответа справочника attributes)

  function reset() { group = null; attrNames = {}; }

  /* ---------- подписи шагов ---------- */
  function lookupArgs(cmd) {
    const m = /lookup(?:\.ps1)?[\\"']*\s+(\w+)\s*(.*)$/i.exec(cmd || "");
    if (!m) return null;
    const args = {};
    for (const a of m[2].replace(/\\"/g, '"').matchAll(/(\w+)=("[^"]*"|\S+)/g)) args[a[1]] = a[2].replace(/^["']|["']$/g, "");
    return { kind: m[1], args };
  }
  function rowsOf(out) {
    try { const v = JSON.parse((out || "").trim()); return Array.isArray(v) ? v : (v && Array.isArray(v.rows) ? v.rows : null); }
    catch (e) { return null; }
  }
  function found(ev) {
    if (ev.exit_code == null) return "";
    const r = rowsOf(ev.output);
    if (!r) return "";
    return r.length ? ` · нашлось ${r.length}` : " · не нашлось";
  }
  function cmdLabel(ev) {
    const c = ev.command || "";
    const lk = lookupArgs(c);
    if (lk) {
      const t = lk.args.title ? `«${lk.args.title}»` : "";
      if (lk.kind === "attributes") {
        for (const r of rowsOf(ev.output) || []) if (r && r.id) attrNames[r.id] = r.title;
        return ["📋", "Смотрю характеристики категории" + found(ev)];
      }
      if (lk.kind === "categories") return ["🗂️", `Ищу категорию ${t}` + found(ev)];
      if (lk.kind === "producers") return ["🏷️", `Ищу бренд ${t}` + found(ev)];
      if (lk.kind === "series") return ["🔖", `Ищу серию ${t}` + found(ev)];
      if (lk.kind === "icecat") {
        const r = ev.exit_code == null ? null : rowsOf(ev.output);
        const res = !r ? "" : r.length ? ` · нашлось ${r[0].images.length} фото` : " · не нашлось";
        return ["🖼️", `Ищу фото в Icecat: ${lk.args.brand || ""} ${lk.args.mpn || ""}`.trim() + res];
      }
      if (lk.kind === "photos") {
        const q = lk.args.query || c.replace(/^.*?lookup(?:\.ps1)?[\\"']*\s+photos\s*/i, "").replace(/[\\"']/g, "").trim();
        const r = ev.exit_code == null ? null : rowsOf(ev.output);
        const exact = r ? r.filter(x => x && x.match === "exact").length : 0;
        const res = !r ? "" : exact ? ` · точных совпадений ${exact}` : r.length ? " · только похожие" : " · не нашлось";
        return ["🖼️", `Ищу фото в каталоге Hotline: ${q}` + res];
      }
      if (lk.kind === "page") {
        let host = ""; try { host = new URL(lk.args.url).hostname.replace(/^www\./, ""); } catch (e) { /* пусто */ }
        return ["🖼️", `Ищу фото на ${host || "странице"}` + found(ev)];
      }
      if (lk.kind === "values") {
        const an = attrNames[lk.args.attribute_id];
        return ["🔎", `Ищу значение ${t}${an ? ` для «${an}»` : ""}` + found(ev)];
      }
      return ["📚", "Справочник Rozetka" + found(ev)];
    }
    if (/curl(\.exe)?\s|Invoke-WebRequest|\biwr\b/i.test(c)) {
      const u = /https?:\/\/[^\s"')]+/.exec(c);
      let host = ""; try { host = u ? new URL(u[0]).hostname.replace(/^www\./, "") : ""; } catch (e) { /* пусто */ }
      return u && /\.(jpe?g|png|webp)(\?|$)/i.test(u[0]) ? ["🖼️", `Проверяю фото на ${host}`] : ["🌐", `Открываю ${host || "страницу"}`];
    }
    if (/draft\.json/i.test(c)) {
      if (/Set-Content|Out-File|WriteAllText|>\s*draft/i.test(c)) return ["✍️", "Записываю черновик"];
      if (/ConvertFrom-Json|Test-Json/i.test(c)) return ["🧪", "Проверяю черновик"];
      return ["📄", "Перечитываю черновик"];
    }
    if (/Get-ChildItem|^\s*(ls|dir)\b|AGENTS\.md/i.test(c)) return ["📁", "Осматриваю папку"];
    return ["⚙️", "Выполняю команду"];
  }
  function firstLine(t, n = 110) {
    const s = String(t || "").replace(/\*\*/g, "").replace(/\s+/g, " ").trim();
    return s.length > n ? s.slice(0, n - 1) + "…" : s;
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
  /* шаг: {icon, text, state: run|ok|bad, detail} или null, если событие не шаг */
  function step(ev) {
    switch (ev.kind) {
      case "status": case "post":   // статус после закрытого блока (скачивание фото) — отдельной строкой
        return group || /^(Читаю пост|Codex запускается)/.test(ev.text || "") ? { icon: "▸", text: ev.text, state: "ok" } : null;
      case "command": {
        const [icon, text] = cmdLabel(ev);
        const state = ev.exit_code == null ? "run" : ev.exit_code === 0 ? "ok" : "bad";
        return { icon, text: text + (state === "bad" ? ` · ошибка (код ${ev.exit_code})` : ""), state,
          detail: `<div class="raw-cmd">${esc(ev.command)}</div><pre>${esc(prettyOut(ev.output) || "…")}</pre>` };
      }
      case "search": return { icon: "🌍", text: ev.query ? `Ищу в интернете: «${firstLine(ev.query, 80)}»` : "Ищу в интернете…", state: ev.done ? "ok" : "run" };
      case "reasoning": return ev.text ? { icon: "💭", text: firstLine(ev.text), state: "ok", detail: ev.text.length > 110 ? `<p>${esc(ev.text)}</p>` : "" } : null;
      case "message": return { icon: "💬", text: firstLine(ev.text), state: "ok", detail: ev.text.length > 110 ? `<p>${esc(ev.text)}</p>` : "", msg: ev.text };
      case "file": {
        const names = (ev.changes || []).map(c => (c.path || "").split(/[\\/]/).pop());
        return { icon: "✍️", text: names.some(n => /draft\.json/i.test(n)) ? "Записываю черновик" : `Пишу ${names.join(", ") || "файл"}`, state: "ok" };
      }
      case "todo": {
        const it = ev.items || [];
        return { icon: "🗒️", text: `План: сделано ${it.filter(i => i.completed).length} из ${it.length}`, state: "ok",
          detail: `<ul>${it.map(i => `<li>${i.completed ? "✓" : "·"} ${esc(i.text)}</li>`).join("")}</ul>` };
      }
      default: return null;
    }
  }

  /* ---------- блок шагов ---------- */
  function openGroup(at) {
    const el = document.createElement("details");
    el.className = "run live";
    el.innerHTML = `<summary><span class="run-ico"><i class="spin"></i></span><span class="cur"></span><span class="cnt"></span><span class="chev">›</span></summary><ol class="steps"></ol>`;
    feedEl().append(el);
    group = { el, n: 0, at, lastMsg: null };
    return group;
  }
  function feedEl() { return $("#feed"); }
  function stepHtml(s, id) {
    const st = s.state === "run" ? `<i class="spin sm"></i>` : s.state === "bad" ? `<b class="x bad">✗</b>` : `<b class="x ok">✓</b>`;
    const head = `<span class="si">${s.icon}</span><span class="st">${esc(s.text)}</span>${st}`;
    const attrs = `class="step ${s.state}"${id ? ` data-id="${esc(id)}"` : ""}`;
    return s.detail ? `<li ${attrs}><details><summary>${head}</summary><div class="sd">${s.detail}</div></details></li>` : `<li ${attrs}><div class="sh">${head}</div></li>`;
  }
  function setCurrent(s) {
    const cur = $(".cur", group.el);
    if (cur.dataset.t === s.text) return;
    cur.dataset.t = s.text;
    cur.innerHTML = `<span class="pop">${s.icon} ${esc(s.text)}</span>`;
  }
  function addStep(ev, s) {
    const g = group || openGroup(ev.at);
    const list = $(".steps", g.el);
    const id = ev.id ? "ev-" + ev.id : null;
    const old = id ? list.querySelector(`[data-id="${CSS.escape(id)}"]`) : null;
    if (old) {
      const open = !!(old.querySelector("details") || {}).open;
      old.outerHTML = stepHtml(s, id);
      if (open) { const n = list.querySelector(`[data-id="${CSS.escape(id)}"] details`); if (n) n.open = true; }
    } else {
      list.insertAdjacentHTML("beforeend", stepHtml(s, id));
      g.n += 1;
    }
    if (s.msg) g.lastMsg = s.msg;
    $(".cnt", g.el).textContent = `${g.n} ${plural(g.n, "шаг", "шага", "шагов")}`;
    setCurrent(s);
  }
  function closeGroup(ev, ok) {
    if (!group) return;
    const g = group; group = null;
    g.el.classList.remove("live");
    g.el.classList.add(ok ? "done" : "fail");
    $(".run-ico", g.el).innerHTML = ok ? "✓" : "✗";
    const cur = $(".cur", g.el);
    const took = ev && ev.at && g.at ? dur(ev.at - g.at) : "";
    cur.innerHTML = `<span>${ok ? "Готово" : "Остановлено"}${took ? ` за ${took}` : ""}</span>`;
    if (ok && g.lastMsg) {
      g.el.insertAdjacentHTML("afterend", `<div class="ev ev-msg"><span class="who">Codex</span>${esc(g.lastMsg)}</div>`);
    }
    return { took };
  }

  /* ---------- остальное ---------- */
  function plural(n, a, b, c) { const m = n % 10, h = n % 100; return m === 1 && h !== 11 ? a : m >= 2 && m <= 4 && (h < 12 || h > 14) ? b : c; }
  function dur(s) { s = Math.max(0, Math.round(s)); return s < 60 ? `${s} с` : `${Math.floor(s / 60)} мин ${s % 60} с`; }
  function kTok(n) { n = Number(n || 0); return n >= 1000 ? `${(n / 1000).toLocaleString("ru-RU", { maximumFractionDigits: n >= 100000 ? 0 : 1 })} тыс.` : String(n); }
  function boxHtml(cls, text, detail) {
    return `<div class="ev ${cls}">${esc(text)}${detail ? `<details><summary>подробности</summary><pre>${esc(detail)}</pre></details>` : ""}</div>`;
  }
  function append(html) {
    const f = feedEl();
    const near = f.scrollHeight - f.scrollTop - f.clientHeight < 140;
    f.insertAdjacentHTML("beforeend", html);
    if (near) f.scrollTop = f.scrollHeight;
  }

  function add(ev) {
    const s = step(ev);
    const f = feedEl();
    const near = f.scrollHeight - f.scrollTop - f.clientHeight < 140;
    if (s) { addStep(ev, s); if (near) f.scrollTop = f.scrollHeight; return; }
    switch (ev.kind) {
      case "user": closeGroup(ev, true); append(`<div class="ev ev-user">${esc(ev.text)}</div>`); break;
      case "usage": {
        const r = closeGroup(ev, true) || {};
        const u = ev.usage || {};
        const total = (u.input_tokens || 0) + (u.output_tokens || 0);
        append(`<div class="ev ev-stats">${r.took ? `<span>⏱ ${esc(r.took)}</span>` : ""}<span title="вход ${kTok(u.input_tokens)} (из кэша ${kTok(u.cached_input_tokens)}), ответ ${kTok(u.output_tokens)}">🔤 ${kTok(total)} токенов</span>${u.cached_input_tokens ? `<span class="muted">из них ${kTok(u.cached_input_tokens)} из кэша</span>` : ""}</div>`);
        break;
      }
      case "error": closeGroup(ev, false); append(boxHtml("ev-err", ev.text, ev.detail)); break;
      case "warn": append(boxHtml("ev-warn", ev.text, ev.detail)); break;
      case "draft": closeGroup(ev, true); append(`<div class="ev ev-ok">✓ ${esc(ev.text)} — проверьте справа</div>`); break;
      case "created": append(`<div class="ev ev-ok">🎉 ${esc(ev.text)}</div>`); break;
      case "status": case "post": append(`<div class="ev ev-status">${esc(ev.text)}</div>`); break;
      default: break;
    }
  }

  function renderPost(p, key) {
    const card = document.createElement("div");
    card.className = "post-card";
    card.innerHTML = `
      <div class="photos">${p.photos.map(f => `<img src="${photoUrl(key, f)}" alt="">`).join("") || `<span class="muted">без фото</span>`}</div>
      <details><summary>Текст поста · <a href="${esc(p.source)}" target="_blank" rel="noopener" style="color:var(--blue)">открыть в Telegram</a></summary>
      <div class="txt">${esc(p.text)}</div></details>`;
    $$("img", card).forEach(i => i.onclick = () => lightbox(i.src));
    feedEl().prepend(card);
  }

  return { add, reset, renderPost };
})();
