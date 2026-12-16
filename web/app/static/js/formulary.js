(() => {
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const norm = (s) => String(s ?? "").toLowerCase().replace(/ё/g, "е");

  const NO_DATA = "нет данных у производителя";
  const brandHome = $("#brand").innerHTML, goalHome = $("#goal").innerHTML;

  // Программы заезда приходят строкой вида "Снижение веса (стандарт); Косметология".
  const goalsOf = (p) => {
    const out = [];
    String(p.goals || "").split(";").forEach((g) => {
      const m = g.match(/Витамин D указан в целях:\s*([^(]+)/);
      const parts = m ? m[1].split(",") : [g.replace(/\(.*?\)/g, "")];
      parts.forEach((x) => {
        x = x.replace(/[«»]/g, "").trim().replace("болевого синдрома ОДА", "болевого синдрома при патологии ОДА");
        if (x) out.push(x[0].toUpperCase() + x.slice(1));
      });
    });
    return [...new Set(out)];
  };
  let products = [], brands = {};

  const FIELDS = [
    ["brand", "Бренд"],
    ["official_name", "Название у производителя"],
    ["group", "Поставщик"],
    ["form", "Форма выпуска"],
    ["composition", "Состав"],
    ["dosage", "Режим приёма"],
    ["contraindications", "Противопоказания и предостережения"],
    ["storage", "Хранение"],
    ["price", "Цена"],
    ["stock", "Остаток"],
  ];

  function hasGaps(p) {
    return !p.verified || (p.notes && p.notes.length);
  }

  const initials = (b) => String(b || "").replace(/[^A-Za-zА-Яа-я ]/g, "").split(/\s+/).map((w) => w[0]).join("").slice(0, 3).toUpperCase();

  function photo(p, cls) {
    return p.image
      ? `<img class="${cls}" src="${esc(p.image)}" alt="${esc(p.title || p.name)}" loading="lazy">`
      : `<span class="${cls} noimg" aria-hidden="true">${esc(initials(p.brand))}</span>`;
  }

  function card(p) {
    const ind = (p.indications || "").replace(/^-\s*/gm, "").replace(/\n/g, "; ");
    const ask = `/assistant?about=${encodeURIComponent(p.sku || p.id)}`;
    return `<div class="cardbox"><button class="card" data-id="${esc(p.id)}" title="Открыть карточку">
      <span class="pic">${photo(p, "pimg")}${hasGaps(p) ? `<span class="flag" title="${p.verified ? "Есть замечание по упаковке" : "Нет подтверждения на официальном сайте производителя"}">сверить</span>` : ""}</span>
      <span class="cbody">
        <span class="brandname">${esc(p.brand)}</span>
        <h3>${esc(p.title || p.name)}</h3>
        <span class="ind">${esc(ind || "Показания не указаны в источниках")}</span>
        <span class="row"><span>${esc(p.form)}</span><span class="price">${esc(p.price)}</span></span>
      </span>
    </button><a class="card-ask" href="${ask}"><span aria-hidden="true">✦</span> Спросить ИИ-консультанта</a></div>`;
  }

  function render() {
    const q = norm($("#q").value).trim();
    const b = $("#brand").value, g = $("#goal").value;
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
    const empty = p.verified ? NO_DATA : "нет данных";
    const rows = FIELDS.map(([k, label]) => {
      const v = val(k);
      if (k === "official_name" && !v) return "";
      return `<dt>${label}</dt><dd class="${v && v !== NO_DATA ? "" : "empty"}">${v ? esc(v) : empty}</dd>`;
    }).join("");
    const notes = (p.notes || []).length ? `<h3 style="margin:28px 0 10px">Что сверить с упаковкой</h3><div class="notice">${p.notes.map(esc).join("<br>")}</div>` : "";
    const src = p.official_url
      ? `<p class="src">Официальный сайт производителя: <a href="${esc(p.official_url)}" target="_blank" rel="noopener">${esc(p.official_url)}</a> (сверено ${esc(p.official_checked || "")})</p>`
      : `<div class="notice">На официальном сайте производителя данные по этой позиции не найдены. Сведения ниже — из внутренних материалов VERBA, их нужно сверить с упаковкой.</div>`;
    const brandInfo = brands[p.brand] ? `<p class="src">${esc(brands[p.brand])}</p>` : "";
    const rich = (v) => {
      const lines = String(v).split("\n");
      let html = "", list = [];
      const flush = () => { if (list.length) { html += "<ul>" + list.map((l) => `<li>${esc(l)}</li>`).join("") + "</ul>"; list = []; } };
      lines.forEach((l) => { if (/^\s*-\s+/.test(l)) list.push(l.replace(/^\s*-\s+/, "")); else { flush(); if (l.trim()) html += `<p>${esc(l)}</p>`; } });
      flush(); return html;
    };
    const block = (title, v) => `<div class="key"><p class="eyebrow">${title}</p><div class="${v && v !== NO_DATA ? "" : "empty"}">${v ? rich(v) : empty}</div></div>`;
    $("#detail").innerHTML = `
      <div class="dtop">
        <div class="dpic">${photo(p, "dimg")}</div>
        <div>
          <p class="eyebrow">${esc(p.brand)}${p.not_bad ? " · не является БАД" : ""}</p>
          <h2>${esc(p.title || p.name)}</h2>
          <p class="ask-top"><a class="btn" href="/assistant?about=${encodeURIComponent(p.sku || p.id)}"><span aria-hidden="true">✦</span> Спросить ИИ-консультанта об этом БАД</a><span>Консультант сразу подготовит подробное описание</span></p>
          ${brandInfo}
          ${p.verified ? "" : '<div class="notice">Не подтверждено на официальном сайте производителя: сведения из внутренних материалов VERBA, сверить с упаковкой.</div>'}
          ${block(p.verified ? "Кому подходит (по материалам VERBA)" : "Кому подходит", p.indications)}
          ${block("Как принимать", p.dosage)}
          ${block("С осторожностью", p.contraindications)}
        </div>
      </div>
      <h3 style="margin:32px 0 10px">Информация поставщика</h3>
      <dl class="kv">${rows}</dl>
      ${notes}
      <h3 style="margin:28px 0 10px">Источник</h3>
      ${src}
      <p class="src">Наименование в учётной системе: ${esc(p.name)}</p>
      <p style="margin-top:24px"><a class="btn" href="/assistant?about=${encodeURIComponent(p.sku || p.id)}">Спросить ИИ-консультанта об этом БАД</a></p>`;
    $("#sheet").showModal();
    history.replaceState(null, "", "#" + p.id);
  }


  async function init() {
    try {
      const r = await fetch("/api/products");
      if (r.status === 401) { location.href = "/login?next=/formulary"; return; }
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        const detail = typeof err.detail === "string" ? err.detail : "";
        throw new Error(detail || `Не удалось загрузить каталог (ошибка ${r.status}). Попробуйте ещё раз.`);
      }
      const d = await r.json();
      products = d.products; brands = d.brands || {};
      products.forEach((p) => { p._hay = norm([p.name, p.title, p.brand, p.composition, p.indications, p.official_name].join(" ")); });
      products.sort((a, b) => (a.brand + a.title).localeCompare(b.brand + b.title, "ru"));
      const bs = [...new Set(products.map((p) => p.brand))].sort((a, b) => a.localeCompare(b, "ru"));
      $("#brand").innerHTML = brandHome + bs.map((b) => `<option>${esc(b)}</option>`).join("");
      const counts = {};
      products.forEach((p) => goalsOf(p).forEach((g) => { counts[g] = (counts[g] || 0) + 1; }));
      $("#goal").innerHTML = goalHome + Object.keys(counts).sort((a, b) => a.localeCompare(b, "ru"))
        .map((g) => `<option value="${esc(g)}">${esc(g)} (${counts[g]})</option>`).join("");
      if (d.generated_at) $("#gen").textContent = "Версия данных: " + new Date(d.generated_at).toLocaleDateString("ru-RU");
      render();
      const hash = location.hash.slice(1);
      if (hash) { const p = products.find((x) => x.id === hash); if (p) detail(p); }
    } catch (e) {
      $("#meta").textContent = "";
      $("#grid").innerHTML = `<div class="notice">${esc(window.verbaErrorText(e, "Не удалось загрузить каталог. Попробуйте ещё раз."))} <button class="linkbtn" type="button" id="retry-load">Повторить</button></div>`;
      $("#retry-load").addEventListener("click", () => {
        $("#grid").innerHTML = ""; $("#meta").textContent = "Загрузка…"; init();
      });
    }
  }

  $("#q").addEventListener("input", render);
  $("#brand").addEventListener("change", render);
  $("#goal").addEventListener("change", render);
  $("#grid").addEventListener("click", (e) => {
    const c = e.target.closest(".card"); if (!c) return;
    const p = products.find((x) => x.id === c.dataset.id); if (p) detail(p);
  });
  $("#close").addEventListener("click", () => $("#sheet").close());
  $("#sheet").addEventListener("close", () => history.replaceState(null, "", location.pathname + location.search));
  $("#sheet").addEventListener("click", (e) => { if (e.target.id === "sheet") $("#sheet").close(); });
  init();
})();
