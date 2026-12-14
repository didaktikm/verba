(() => {
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const dt = (ts) => new Date(ts * 1000).toLocaleString("ru-RU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const ACT = { add: "добавил(а)", add_pending: "добавил(а)", enable: "включил(а)", disable: "выключил(а)" };

  async function load() {
    const r = await fetch("/api/admin/directives");
    if (r.status === 401) { location.href = "/login?next=/admin"; return; }
    if (r.status === 403) { location.href = "/assistant"; return; }
    const d = await r.json();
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
  }

  $("#list").addEventListener("change", async (e) => {
    const cb = e.target.closest("input[data-id]"); if (!cb) return;
    await fetch(`/api/admin/directives/${cb.dataset.id}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ active: cb.checked }) });
    load();
  });
  $("#log").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-at]"); if (!b) return;
    if (!confirm("Вернуть набор корректировок к состоянию на этот момент?")) return;
    const r = await fetch("/api/admin/rollback", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ at: Number(b.dataset.at) }) });
    const d = await r.json(); alert(`Изменено корректировок: ${d.changed}`); load();
  });

  const save = async (force) => {
    const msg = $("#addmsg");
    msg.innerHTML = '<p class="typing">Проверяю на соответствие правилам безопасности…</p>';
    const r = await fetch("/api/admin/directives", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: $("#text").value.trim(), force }) });
    const d = await r.json().catch(() => ({}));
    if (r.status === 409) {
      msg.innerHTML = `<div class="notice">Похоже, корректировка противоречит правилам безопасности: ${esc(d.conflict)}. Если вы уверены, примените её осознанно — это будет отмечено в журнале.</div><button class="btn ghost small" type="button" id="force" style="margin:8px 0">Всё равно применить</button>`;
      $("#force").onclick = () => save(true); return;
    }
    if (!r.ok) { msg.innerHTML = `<div class="notice">${esc(d.detail || "Не удалось сохранить")}</div>`; return; }
    msg.innerHTML = `<p class="saved">Корректировка №${d.id} действует.</p>`; $("#text").value = ""; load();
  };
  $("#add").addEventListener("submit", (e) => { e.preventDefault(); if ($("#text").value.trim()) save(false); });
  load();
})();
