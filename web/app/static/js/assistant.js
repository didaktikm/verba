(() => {
  const $ = (s) => document.querySelector(s);
  const log = $("#log"), input = $("#input"), send = $("#send");
  const history = []; // только в памяти вкладки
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
        out += t + "</tbody></table>"; continue;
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

  function addTools(el, getText, cached) {
    const t = document.createElement("div");
    t.className = "tools";
    t.innerHTML = '<button class="btn ghost small" type="button">Копировать</button>' +
      '<button class="btn ghost small" type="button">Пересчитать</button>' +
      (cached ? '<span class="tag" title="Такой же запрос уже разбирался, ответ взят из сохранённых">из кэша</span>' : "");
    const [copy, redo] = t.querySelectorAll("button");
    copy.onclick = async () => { await navigator.clipboard.writeText(getText()); copy.textContent = "Скопировано"; };
    redo.onclick = () => {
      if (busy || el.parentElement !== log.lastElementChild) return;
      history.pop(); el.parentElement.remove(); ask(null, true);
    };
    el.parentElement.appendChild(t);
  }

  async function ask(text, refresh = false) {
    if (busy || (!refresh && !text.trim())) return;
    busy = true; send.disabled = true;
    if (!refresh) { add("user", text); history.push({ role: "user", content: text }); }
    const body = add("bot", "");
    body.innerHTML = '<span class="typing">Анализирую формуляр…</span>';
    let acc = "";
    try {
      const r = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ messages: history.slice(-12), refresh }) });
      if (r.status === 401) { location.href = "/login?next=/assistant"; return; }
      if (!r.ok || !r.body) {
        const err = await r.json().catch(() => ({}));
        throw new Error(err.detail || `Ошибка ${r.status}`);
      }
      const cached = r.headers.get("X-Answer-Cache") === "hit";
      const reader = r.body.getReader(); const dec = new TextDecoder();
      for (;;) {
        const { value, done } = await reader.read(); if (done) break;
        acc += dec.decode(value, { stream: true });
        body.innerHTML = md(acc); log.scrollTop = log.scrollHeight;
      }
      if (!acc.trim()) throw new Error("Пустой ответ модели");
      history.push({ role: "assistant", content: acc });
      addTools(body, () => acc, cached);
    } catch (e) {
      if (!refresh) history.pop();
      body.innerHTML = `<div class="notice">${esc(e.message || "Ошибка запроса")}</div>`;
    } finally {
      busy = false; send.disabled = !enabled;
    }
  }

  $("#form").addEventListener("submit", (e) => { e.preventDefault(); const t = input.value; input.value = ""; ask(t); });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); $("#form").requestSubmit(); } });
  document.querySelectorAll(".ex").forEach((b) => b.addEventListener("click", () => { input.value = b.textContent.trim(); input.focus(); }));
  $("#reset").addEventListener("click", () => { history.length = 0; log.innerHTML = '<div class="stub" id="empty">Новый диалог. Опишите пациента.</div>'; });

  (async () => {
    const s = await fetch("/api/status").then((r) => r.json()).catch(() => ({}));
    enabled = !!s.assistant_enabled;
    $("#model").textContent = enabled ? `модель ${s.model}` : "модель не подключена";
    send.disabled = !enabled;
    if (!enabled) {
      $("#empty").textContent = "Ассистент ещё не подключён: на сервере не задан ключ API. Формуляр уже доступен.";
    }
    const about = new URLSearchParams(location.search).get("about");
    if (about) input.value = `Расскажи про БАД с артикулом ${about}: кому он подходит по формуляру, режим приёма, противопоказания и с какими препаратами нужна осторожность.`;
  })();
})();
