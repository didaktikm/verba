(() => {
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const norm = (s) => String(s ?? "").toLowerCase().replace(/ё/g, "е");

  // Цели заезда приходят строкой вида "Снижение веса (стандарт); Косметология".
  const goalsOf = (p) => String(p.goals || "")
    .split(";")
    .map((g) => g.replace(/\(.*?\)/g, "").replace(/[«»]/g, "").trim()
      .replace("болевого синдрома ОДА", "болевого синдрома при патологии ОДА"))
    .filter((g) => g && !/^Витамин D указан/.test(g));

  let products = [], brands = {};

  const FIELDS = [
    ["brand", "Бренд"],
    ["group", "Поставщик"],
    ["sku", "Артикул"],
    ["form", "Форма выпуска"],
    ["composition", "Состав"],
    ["dosage", "Режим приёма"],
    ["indications", "Показания"],
    ["contraindications", "Противопоказания и предостережения"],
    ["storage", "Хранение"],
    ["goals", "Цели заезда (стандарт VERBA)"],
    ["price", "Цена"],
    ["stock", "Остаток"],
  ];

  function hasGaps(p) {
    return !p.composition || !p.dosage || !p.contraindications || (p.notes && p.notes.length);
  }

  const initials = (b) => String(b || "").replace(/[^A-Za-zА-Яа-я ]/g, "").split(/\s+/).map((w) => w[0]).join("").slice(0, 3).toUpperCase();

  function photo(p, cls) {
    return p.image
      ? `<img class="${cls}" src="${esc(p.image)}" alt="${esc(p.title || p.name)}" loading="lazy">`
      : `<span class="${cls} noimg" aria-hidden="true">${esc(initials(p.brand))}</span>`;
  }

  function card(p) {
    const ind = (p.indications || "").replace(/^-\s*/gm, "").replace(/\n/g, "; ");
    const goals = goalsOf(p).slice(0, 2).map((g) => `<span class="mini">${esc(g)}</span>`).join("");
    const ask = `/assistant?about=${encodeURIComponent(p.sku || p.id)}`;
    return `<div class="cardbox"><button class="card" data-id="${esc(p.id)}" title="Открыть карточку">
      <span class="pic">${photo(p, "pimg")}${hasGaps(p) ? '<span class="flag" title="Часть данных нужно сверить с упаковкой">сверить</span>' : ""}</span>
      <span class="cbody">
        <span class="brandname">${esc(p.brand)}</span>
        <h3>${esc(p.title || p.name)}</h3>
        ${goals ? `<span class="minis">${goals}</span>` : ""}
        <span class="ind">${esc(ind || "Показания не указаны в источниках")}</span>
        <span class="row"><span>${esc(p.form)}</span><span class="price">${esc(p.price)}</span></span>
      </span>
    </button><a class="card-ask" href="${ask}"><span aria-hidden="true">✦</span> Спросить AI-ассистента</a></div>`;
  }

  let goal = "";
  function renderGoals() {
    const counts = {};
    products.forEach((p) => goalsOf(p).forEach((g) => { counts[g] = (counts[g] || 0) + 1; }));
    const gs = Object.keys(counts).sort((a, b) => counts[b] - counts[a] || a.localeCompare(b, "ru"));
    $("#goals").innerHTML = [`<button class="chip${goal ? "" : " on"}" data-g="">Все цели <span>${products.length}</span></button>`]
      .concat(gs.map((g) => `<button class="chip${goal === g ? " on" : ""}" data-g="${esc(g)}">${esc(g)} <span>${counts[g]}</span></button>`)).join("");
  }

  function render() {
    const q = norm($("#q").value).trim();
    const b = $("#brand").value, g = goal;
    const words = q.split(/\s+/).filter(Boolean);
    const list = products.filter((p) => {
      if (b && p.brand !== b) return false;
      if (g && !goalsOf(p).includes(g)) return false;
      if (!words.length) return true;
      const hay = p._hay;
      return words.every((w) => hay.includes(w));
    });
    $("#grid").innerHTML = list.map(card).join("");
    $("#meta").textContent = `Показано ${list.length} из ${products.length}`;
  }

  function detail(p) {
    const stock = [p.stock_ln && `по листу назначения: ${p.stock_ln}`, p.stock_xls && `по таблице: ${p.stock_xls}`].filter(Boolean).join("; ");
    const val = (k) => (k === "stock" ? stock : p[k]);
    const rows = FIELDS.map(([k, label]) => {
      const v = val(k);
      return `<dt>${label}</dt><dd class="${v ? "" : "empty"}">${v ? esc(v) : "нет данных в источниках"}</dd>`;
    }).join("");
    const notes = (p.notes || []).length ? `<h3 style="margin:28px 0 10px">Что нужно сверить</h3><div class="notice">${p.notes.map(esc).join("<br>")}</div>` : "";
    const src = (p.sources || []).map((s) => `<li>${esc(s.title)}${s.detail ? " — " + esc(s.detail) : ""}</li>`).join("");
    const enr = (p.enriched || []).map((e) => `<li>${esc(e.fields)}: ${linkify(e.source)}</li>`).join("");
    const brandInfo = brands[p.brand] ? `<p class="src">${esc(brands[p.brand])}</p>` : "";
    const goals = goalsOf(p).map((g) => `<span class="mini">${esc(g)}</span>`).join("");
    const rich = (v) => {
      const lines = String(v).split("\n");
      let html = "", list = [];
      const flush = () => { if (list.length) { html += "<ul>" + list.map((l) => `<li>${esc(l)}</li>`).join("") + "</ul>"; list = []; } };
      lines.forEach((l) => { if (/^\s*-\s+/.test(l)) list.push(l.replace(/^\s*-\s+/, "")); else { flush(); if (l.trim()) html += `<p>${esc(l)}</p>`; } });
      flush(); return html;
    };
    const block = (title, v) => `<div class="key"><p class="eyebrow">${title}</p><div class="${v ? "" : "empty"}">${v ? rich(v) : "нет данных в источниках"}</div></div>`;
    $("#detail").innerHTML = `
      <div class="dtop">
        <div class="dpic">${photo(p, "dimg")}${p.image_source ? `<p class="src">Фото: ${esc(p.image_source)}</p>` : ""}${p.image_note ? `<p class="src">${esc(p.image_note)}</p>` : ""}</div>
        <div>
          <p class="eyebrow">${esc(p.brand)}${p.not_bad ? " · не является БАД" : ""}</p>
          <h2>${esc(p.title || p.name)}</h2>
          ${goals ? `<p class="minis">${goals}</p>` : ""}
          <p class="ask-top"><a class="btn" href="/assistant?about=${encodeURIComponent(p.sku || p.id)}"><span aria-hidden="true">✦</span> Спросить AI-ассистента об этом БАД</a><span>Ассистент сразу подготовит подробное описание</span></p>
          ${brandInfo}
          ${block("Кому подходит", p.indications)}
          ${block("Как принимать", p.dosage)}
          ${block("С осторожностью", p.contraindications)}
        </div>
      </div>
      <h3 style="margin:32px 0 10px">Все данные</h3>
      <dl class="kv">${rows}</dl>
      ${notes}
      <h3 style="margin:28px 0 10px">Источники</h3>
      <ul class="src">${src}${enr}</ul>
      <p class="src">Наименование в учётной системе: ${esc(p.name)}</p>
      <p style="margin-top:24px"><a class="btn" href="/assistant?about=${encodeURIComponent(p.sku || p.id)}">Спросить AI-ассистента об этом БАД</a></p>`;
    $("#sheet").showModal();
    history.replaceState(null, "", "#" + p.id);
  }

  function linkify(s) {
    return esc(s).replace(/(https?:\/\/[^\s<]+)/g, '<a href="$1" target="_blank" rel="noopener">$1</a>');
  }

  async function init() {
    const r = await fetch("/api/products");
    if (r.status === 401) { location.href = "/login?next=/formulary"; return; }
    if (!r.ok) { $("#meta").textContent = "Не удалось загрузить формуляр"; return; }
    const d = await r.json();
    products = d.products; brands = d.brands || {};
    products.forEach((p) => { p._hay = norm([p.name, p.title, p.brand, p.composition, p.indications, p.goals, p.sku].join(" ")); });
    products.sort((a, b) => (a.brand + a.title).localeCompare(b.brand + b.title, "ru"));
    const bs = [...new Set(products.map((p) => p.brand))].sort((a, b) => a.localeCompare(b, "ru"));
    $("#brand").innerHTML += bs.map((b) => `<option>${esc(b)}</option>`).join("");
    renderGoals();
    if (d.generated_at) $("#gen").textContent = "Версия данных: " + new Date(d.generated_at).toLocaleDateString("ru-RU");
    render();
    const hash = location.hash.slice(1);
    if (hash) { const p = products.find((x) => x.id === hash); if (p) detail(p); }
  }

  $("#q").addEventListener("input", render);
  $("#brand").addEventListener("change", render);
  $("#goals").addEventListener("click", (e) => {
    const c = e.target.closest(".chip"); if (!c) return;
    goal = c.dataset.g; renderGoals(); render();
  });
  $("#grid").addEventListener("click", (e) => {
    const c = e.target.closest(".card"); if (!c) return;
    const p = products.find((x) => x.id === c.dataset.id); if (p) detail(p);
  });
  $("#close").addEventListener("click", () => $("#sheet").close());
  $("#sheet").addEventListener("close", () => history.replaceState(null, "", location.pathname + location.search));
  $("#sheet").addEventListener("click", (e) => { if (e.target.id === "sheet") $("#sheet").close(); });
  init();
})();
