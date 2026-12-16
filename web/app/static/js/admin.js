(() => {
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const dt = (ts) => new Date(ts * 1000).toLocaleString("ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const ACT = { add: "добавил(а)", add_pending: "добавил(а)", enable: "включил(а)", disable: "выключил(а)" };

  function showNotice(host, message, retry) {
    host.querySelectorAll(".admin-error").forEach((x) => x.remove());
    const box = document.createElement("div");
    box.className = "notice admin-error";
    box.setAttribute("role", "alert");
    box.textContent = message + " ";
    if (retry) {
      const btn = document.createElement("button");
      btn.type = "button"; btn.className = "linkbtn"; btn.textContent = "Повторить";
      btn.addEventListener("click", retry);
      box.append(btn);
    }
    host.prepend(box);
  }

  async function load() {
    try {
      const r = await fetch("/api/admin/directives");
      if (r.status === 401) { location.href = "/login?next=/admin"; return; }
      if (r.status === 403) { location.href = "/assistant"; return; }
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `Не удалось загрузить настройки (ошибка ${r.status}). Попробуйте ещё раз.`);
      if (!Array.isArray(d.directives)) throw new Error("Сервер вернул некорректный ответ. Попробуйте ещё раз.");
      $("#base").textContent = d.base_rules;
      $("#list").innerHTML = d.directives.length ? d.directives.map((x) => `
      <div class="dir${x.active ? "" : " off"}">
        <div class="dir-top"><span class="dir-n">№${x.id}</span><span class="src">${esc(x.author)} · ${dt(x.created)}</span>
          <label class="switch"><input type="checkbox" data-id="${x.id}" ${x.active ? "checked" : ""}><span>${x.active ? "действует" : "выключена"}</span></label></div>
        <p class="dir-text">${esc(x.text)}</p>
        ${x.conflict ? `<div class="notice">Применена несмотря на предупреждение: ${esc(x.conflict)}</div>` : ""}
        ${x.context ? `<details><summary class="src">К какому запросу</summary><pre>${esc(x.context)}</pre></details>` : ""}
      </div>`).join("") : '<p class="hist-empty">Корректировок пока нет. Их можно добавлять здесь или кнопкой «Поправить консультанта» под ответом в чате.</p>';
      $("#log").innerHTML = d.log.length ? `<ul class="alog">${d.log.map((l) => `
      <li><span class="src">${dt(l.at)}</span> <b>${esc(l.actor)}</b> ${ACT[l.action] || esc(l.action)} №${l.directive_id}
        <span class="alog-t">${esc(l.text.slice(0, 90))}${l.text.length > 90 ? "…" : ""}</span>
        ${l.note ? `<span class="src">${esc(l.note)}</span>` : ""}
        <button class="linkbtn" data-at="${l.at}">Откатить сюда</button></li>`).join("")}</ul>` : '<p class="hist-empty">Пусто</p>';
    } catch (e) {
      const host = $("#list");
      if (!host.querySelector(".dir")) host.innerHTML = "";
      showNotice(host, window.verbaErrorText(e, "Не удалось загрузить настройки. Попробуйте ещё раз."), () => {
        host.querySelectorAll(".admin-error").forEach((x) => x.remove());
        if (!host.querySelector(".dir")) host.innerHTML = '<p class="hist-empty">Загрузка…</p>';
        load();
      });
    }
  }

  $("#list").addEventListener("change", async (e) => {
    const cb = e.target.closest("input[data-id]"); if (!cb) return;
    cb.disabled = true;
    try {
      const r = await fetch(`/api/admin/directives/${cb.dataset.id}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ active: cb.checked }) });
      if (r.status === 401) { location.href = "/login?next=/admin"; return; }
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        throw new Error(typeof d.detail === "string" ? d.detail : `Не удалось изменить корректировку (ошибка ${r.status}). Попробуйте ещё раз.`);
      }
      await load();
    } catch (err) {
      cb.checked = !cb.checked;
      showNotice($("#list"), window.verbaErrorText(err, "Не удалось изменить корректировку. Попробуйте ещё раз."), () => {
        cb.checked = !cb.checked;
        cb.dispatchEvent(new Event("change", { bubbles: true }));
      });
    } finally {
      cb.disabled = false;
    }
  });
  $("#log").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-at]"); if (!b) return;
    if (!confirm("Вернуть набор корректировок к состоянию на этот момент?")) return;
    b.disabled = true;
    try {
      const r = await fetch("/api/admin/rollback", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ at: Number(b.dataset.at) }) });
      if (r.status === 401) { location.href = "/login?next=/admin"; return; }
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `Не удалось откатить изменения (ошибка ${r.status}). Попробуйте ещё раз.`);
      alert(`Изменено корректировок: ${d.changed}`);
      await load();
    } catch (err) {
      showNotice($("#log"), window.verbaErrorText(err, "Не удалось откатить изменения. Попробуйте ещё раз."), () => b.click());
    } finally {
      b.disabled = false;
    }
  });

  let saving = false;
  const save = async (force) => {
    if (saving) return;
    saving = true;
    const msg = $("#addmsg");
    const retry = (text) => {
      msg.innerHTML = `<div class="notice">${esc(text)} <button class="linkbtn" type="button" id="retry-save">Повторить</button></div>`;
      $("#retry-save").onclick = () => { msg.innerHTML = ""; save(force); };
    };
    msg.innerHTML = '<p class="typing">Проверяю на соответствие правилам безопасности…</p>';
    try {
      const r = await fetch("/api/admin/directives", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: $("#text").value.trim(), force }) });
      const d = await r.json().catch(() => ({}));
      if (r.status === 401) { location.href = "/login?next=/admin"; return; }
      if (r.status === 409) {
        msg.innerHTML = `<div class="notice">Похоже, корректировка противоречит правилам безопасности: ${esc(d.conflict)}. Если вы уверены, примените её осознанно — это будет отмечено в журнале.</div><button class="btn ghost small" type="button" id="force" style="margin:8px 0">Всё равно применить</button>`;
        $("#force").onclick = () => save(true); return;
      }
      if (!r.ok) { retry(d.detail || "Не удалось сохранить"); return; }
      msg.innerHTML = `<p class="saved">Корректировка №${d.id} действует.</p>`; $("#text").value = ""; await load();
    } catch (e) {
      retry(window.verbaErrorText(e, "Не удалось сохранить корректировку. Попробуйте ещё раз."));
    } finally {
      saving = false;
    }
  };
  $("#add").addEventListener("submit", (e) => { e.preventDefault(); if ($("#text").value.trim()) save(false); });
  load();
})();
