(() => {
  const $ = (s) => document.querySelector(s);
  const log = $("#log"), input = $("#input"), send = $("#send");
  const history = []; // текущий диалог; на сервере он сохраняется в историю
  let busy = false, enabled = false;

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // Небольшой безопасный Markdown: экранируем всё, затем размечаем заголовки, списки, таблицы, жирный.
  function md(src) {
    const lines = esc(src).split("\n");
    let out = "", i = 0;
    const inline = (t) => t
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*(?!\s)(.+?)\*(?!\*)/g, "$1<em>$2</em>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");
    while (i < lines.length) {
      const l = lines[i];
      if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
        const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));
        let t = "<table><thead><tr>" + cells(l).map((c) => `<th>${c}</th>`).join("") + "</tr></thead><tbody>";
        i += 2;
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) { t += "<tr>" + cells(lines[i]).map((c) => `<td>${c}</td>`).join("") + "</tr>"; i++; }
        out += '<div class="tblx">' + t + "</tbody></table></div>"; continue;
      }
      let m;
      if ((m = l.match(/^(#{1,4})\s+(.*)$/))) { out += `<h${m[1].length + 1}>${inline(m[2])}</h${m[1].length + 1}>`; i++; continue; }
      if (/^\s*[-*•]\s+/.test(l)) {
        out += "<ul>"; while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) { out += `<li>${inline(lines[i].replace(/^\s*[-*•]\s+/, ""))}</li>`; i++; } out += "</ul>"; continue;
      }
      if (/^\s*\d+[.)]\s+/.test(l)) {
        out += "<ol>"; while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) { out += `<li>${inline(lines[i].replace(/^\s*\d+[.)]\s+/, ""))}</li>`; i++; } out += "</ol>"; continue;
      }
      if (/^\s*---+\s*$/.test(l)) { out += "<hr>"; i++; continue; }
      if (!l.trim()) { i++; continue; }
      let p = [];
      while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|\s*[-*•]\s|\s*\d+[.)]\s|\s*\|)/.test(lines[i])) { p.push(inline(lines[i])); i++; }
      if (!p.length) { p.push(inline(lines[i])); i++; }
      out += `<p>${p.join("<br>")}</p>`;
    }
    return out;
  }

  // ---------- сообщения ----------
  let convId = null;
  const EXAMPLES = [
    "Мужчина 48 лет, гипертоническая болезнь II стадии, принимает амлодипин и аторвастатин. Стресс, плохой сон. Что из формуляра можно рассмотреть и с чем быть осторожным?",
    "Женщина 41 год, ожирение I степени, инсулинорезистентность (HOMA-IR 3,4), дефицит витамина D (18 нг/мл). Программа снижения веса на 14 дней.",
    "Пациент 62 года, СД 2 типа (HbA1c 7,8%), ХБП С3а, на варфарине. Какие БАД из формуляра противопоказаны или требуют осторожности?",
  ];
  const EMPTY = `<div class="stub" id="empty">
      <p class="stub-h">Опишите пациента в поле внизу и нажмите «Отправить»</p>
      <p class="stub-s">Возраст, пол, диагнозы, лекарства с дозами, жалобы и цель заезда. Или начните с примера:</p>
      <div class="ex-row">${EXAMPLES.map((e) => `<button class="ex" type="button">${esc(e)}</button>`).join("")}</div>
      <p class="stub-s small">Запросы и ответы сохраняются в истории слева и видны только вам.</p>
    </div>`;

  function add(role, text) {
    $("#empty")?.remove();
    const el = document.createElement("div");
    el.className = "msg " + (role === "user" ? "user" : "bot");
    el.innerHTML = `<div class="who">${role === "user" ? "Врач" : "Ассистент"}</div><div class="body"></div>`;
    const body = el.querySelector(".body");
    if (role === "user") body.textContent = text; else body.innerHTML = md(text);
    log.appendChild(el); log.scrollTop = log.scrollHeight;
    return body;
  }

  function lastUserText() {
    for (let i = history.length - 1; i >= 0; i--) if (history[i].role === "user") return history[i].content;
    return "";
  }

  function addTools(el, getText, cached) {
    const t = document.createElement("div");
    t.className = "tools";
    const admin = window.VERBA_ME && window.VERBA_ME.admin;
    t.innerHTML = '<button class="btn ghost small" type="button" data-a="copy">Копировать</button>' +
      '<button class="btn ghost small" type="button" data-a="redo">Пересчитать</button>' +
      (admin ? '<button class="btn ghost small" type="button" data-a="teach">Поправить ассистента</button>' : "") +
      (cached ? '<span class="tag" title="Такой же запрос уже разбирался, ответ взят из сохранённых">из кэша</span>' : "");
    const question = lastUserText();
    t.addEventListener("click", async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.dataset.a === "copy") { await navigator.clipboard.writeText(getText()); b.textContent = "Скопировано"; }
      if (b.dataset.a === "redo") {
        if (busy || el.parentElement !== log.lastElementChild) return;
        history.pop(); el.parentElement.remove(); ask(null, true);
      }
      if (b.dataset.a === "teach") teachForm(el.parentElement, question, getText());
    });
    el.parentElement.appendChild(t);
  }

  // ---------- корректировки (только администратор) ----------
  function teachForm(msgEl, question, answer) {
    if (msgEl.querySelector(".teach")) return;
    const f = document.createElement("form");
    f.className = "teach";
    f.innerHTML = `<p class="eyebrow">Корректировка для ассистента</p>
      <textarea class="field" required placeholder="Как нужно отвечать. Например: «При СД 2 типа всегда напоминай проверить B12 у пациентов на метформине» или «Не предлагай Омега-3 при приёме варфарина без пометки о риске кровотечения»."></textarea>
      <div class="teach-msg"></div>
      <div class="teach-actions"><button class="btn small" type="submit">Сохранить в правила</button><button class="btn ghost small" type="button" data-x>Отмена</button></div>`;
    msgEl.appendChild(f);
    const ta = f.querySelector("textarea"), msg = f.querySelector(".teach-msg");
    ta.focus();
    f.querySelector("[data-x]").onclick = () => f.remove();
    const context = `Запрос: ${question.slice(0, 1500)}\n\nОтвет ассистента (начало): ${answer.slice(0, 1500)}`;
    const send = async (force) => {
      msg.innerHTML = '<span class="typing">Проверяю на соответствие правилам безопасности…</span>';
      const r = await fetch("/api/admin/directives", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: ta.value.trim(), context, force }) });
      const d = await r.json().catch(() => ({}));
      if (r.status === 409) {
        msg.innerHTML = `<div class="notice">Похоже, корректировка противоречит правилам безопасности: ${esc(d.conflict)}.<br>Если вы уверены, примените её осознанно — это будет отмечено в журнале.</div>
          <button class="btn ghost small" type="button" data-f style="margin-top:8px">Всё равно применить</button>`;
        msg.querySelector("[data-f]").onclick = () => send(true);
        return;
      }
      if (!r.ok) { msg.innerHTML = `<div class="notice">${esc(d.detail || "Не удалось сохранить")}</div>`; return; }
      f.innerHTML = `<p class="saved">Корректировка №${d.id} сохранена и уже действует для следующих запросов. Управление — в разделе <a href="/admin">«Обучение ассистента»</a>.</p>`;
    };
    f.addEventListener("submit", (e) => { e.preventDefault(); if (ta.value.trim()) send(false); });
  }

  // Текст запроса из карточки формуляра: один и тот же для БАД, поэтому ответ берётся из кэша.
  function aboutQuery(title, sku) {
    const name = title ? `«${title}» (артикул ${sku})` : `с артикулом ${sku}`;
    return `Подробно опиши БАД ${name} по данным формуляра: состав и форма выпуска, ` +
      `для каких целей и кому подходит, режим приёма и дозировка, противопоказания и ограничения, ` +
      `с какими препаратами и состояниями нужна осторожность, с чем сочетается из формуляра и чем можно заменить. ` +
      `Если каких-то данных в формуляре нет, прямо так и напиши.`;
  }

  // ---------- запрос ----------
  async function ask(text, refresh = false) {
    if (busy || (!refresh && !text.trim())) return;
    busy = true; send.disabled = true;
    if (!refresh) { add("user", text); history.push({ role: "user", content: text }); }
    const body = add("bot", "");
    body.innerHTML = '<span class="typing">Анализирую формуляр…</span>';
    let acc = "";
    try {
      const r = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: history.slice(-12), refresh, conversation_id: convId }) });
      if (r.status === 401) { location.href = "/login?next=/assistant"; return; }
      if (!r.ok || !r.body) {
        const err = await r.json().catch(() => ({}));
        throw new Error(err.detail || `Ошибка ${r.status}`);
      }
      const isNew = !convId;
      convId = r.headers.get("X-Conversation-Id") || convId;
      const cached = r.headers.get("X-Answer-Cache") === "hit";
      if (isNew) loadHistory();
      const reader = r.body.getReader(); const dec = new TextDecoder();
      for (;;) {
        const { value, done } = await reader.read(); if (done) break;
        acc += dec.decode(value, { stream: true });
        body.innerHTML = md(acc); log.scrollTop = log.scrollHeight;
      }
      if (!acc.trim()) throw new Error("Пустой ответ модели");
      history.push({ role: "assistant", content: acc });
      addTools(body, () => acc, cached);
      markActive();
    } catch (e) {
      if (!refresh) history.pop();
      body.innerHTML = `<div class="notice">${esc(e.message || "Ошибка запроса")}</div>`;
    } finally {
      busy = false; send.disabled = !enabled;
    }
  }

  // ---------- история ----------
  let items = [];
  const when = (ts) => {
    const d = new Date(ts * 1000), now = new Date();
    const same = d.toDateString() === now.toDateString();
    return same ? d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" }) : d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
  };
  function groupOf(ts) {
    const d = new Date(ts * 1000), now = new Date();
    const days = Math.floor((new Date(now.toDateString()) - new Date(d.toDateString())) / 864e5);
    return days === 0 ? "Сегодня" : days === 1 ? "Вчера" : days < 7 ? "На этой неделе" : "Ранее";
  }
  function renderHistory() {
    const q = $("#hq").value.toLowerCase().trim();
    const list = items.filter((i) => !q || i.title.toLowerCase().includes(q));
    if (!list.length) { $("#hlist").innerHTML = `<p class="hist-empty">${items.length ? "Ничего не найдено" : "Здесь появятся ваши запросы"}</p>`; return; }
    let html = "", g = "";
    list.forEach((i) => {
      const gg = groupOf(i.updated);
      if (gg !== g) { html += `<p class="hist-group">${gg}</p>`; g = gg; }
      html += `<div class="hist-item${i.id === convId ? " on" : ""}" data-id="${esc(i.id)}" role="button" tabindex="0">
        <span class="ht">${esc(i.title)}</span>
        <span class="hm">${when(i.updated)}${i.turns > 1 ? ` · ${i.turns} вопроса` : ""}</span>
        <button class="hdel" type="button" title="Удалить из истории" aria-label="Удалить">×</button></div>`;
    });
    $("#hlist").innerHTML = html;
  }
  function markActive() { document.querySelectorAll(".hist-item").forEach((x) => x.classList.toggle("on", x.dataset.id === convId)); }
  async function loadHistory() {
    const r = await fetch("/api/history"); if (!r.ok) return;
    items = (await r.json()).items; renderHistory();
  }
  async function openConv(id) {
    if (busy) return;
    const r = await fetch(`/api/history/${encodeURIComponent(id)}`); if (!r.ok) return;
    const c = await r.json();
    convId = c.id; history.length = 0; log.innerHTML = "";
    c.messages.forEach((m) => {
      history.push(m);
      const b = add(m.role, m.content);
      if (m.role === "assistant") addTools(b, () => m.content, false);
    });
    markActive(); input.focus();
  }
  function newConv() { if (busy) return; convId = null; history.length = 0; log.innerHTML = EMPTY; markActive(); input.focus(); }

  $("#hlist").addEventListener("click", async (e) => {
    const it = e.target.closest(".hist-item"); if (!it) return;
    if (e.target.closest(".hdel")) {
      e.stopPropagation();
      if (!confirm("Удалить этот запрос из истории?")) return;
      await fetch(`/api/history/${encodeURIComponent(it.dataset.id)}`, { method: "DELETE" });
      if (it.dataset.id === convId) newConv();
      loadHistory(); return;
    }
    openConv(it.dataset.id);
  });
  $("#hlist").addEventListener("keydown", (e) => { const it = e.target.closest(".hist-item"); if (it && e.key === "Enter") openConv(it.dataset.id); });
  $("#hq").addEventListener("input", renderHistory);
  $("#new").addEventListener("click", newConv);

  $("#form").addEventListener("submit", (e) => { e.preventDefault(); const t = input.value; input.value = ""; ask(t); });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); $("#form").requestSubmit(); } });
  log.addEventListener("click", (e) => { const b = e.target.closest(".ex"); if (!b) return; input.value = b.textContent.trim(); input.focus(); });
  // Скрыть/показать историю, чтобы чат занял всю ширину.
  const shell = $("#shell"), tg = $("#toggle-hist");
  const setHist = (hide) => { shell.classList.toggle("nohist", hide); tg.textContent = hide ? "⇥ Показать историю" : "⇤ Скрыть историю"; localStorage.setItem("verba-hide-hist", hide ? "1" : ""); };
  tg.addEventListener("click", () => setHist(!shell.classList.contains("nohist")));
  setHist(localStorage.getItem("verba-hide-hist") === "1");

  (async () => {
    log.innerHTML = EMPTY;
    loadHistory();
    const s = await fetch("/api/status").then((r) => r.json()).catch(() => ({}));
    enabled = !!s.assistant_enabled;
    $("#model").textContent = enabled ? `модель ${s.model}` : "модель не подключена";
    send.disabled = !enabled;
    if (!enabled) $("#empty").innerHTML = "Ассистент ещё не подключён: на сервере не задан ключ API. Формуляр уже доступен.";
    const about = new URLSearchParams(location.search).get("about");
    if (about) {
      // Убираем параметр, чтобы обновление страницы не отправляло запрос повторно.
      window.history.replaceState(null, "", location.pathname);
      let title = "";
      try {
        const kb = await fetch("/api/products").then((r) => r.json());
        const p = (kb.products || []).find((x) => String(x.sku) === about || String(x.id) === about);
        if (p) title = p.title || p.name || "";
      } catch (e) { /* без названия спросим по артикулу */ }
      const q = aboutQuery(title, about);
      log.closest("section, .chat, main")?.scrollIntoView({ behavior: "smooth", block: "start" });
      if (enabled) ask(q); else input.value = q;
    }
  })();
})();
