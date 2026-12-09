// Продажи БАД и мотивация: обзор отделения (админ), страница врача, разбор месяца.
(() => {
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const rub = (v) => Math.round(v || 0).toLocaleString("ru-RU") + " ₽";
  const num = (v) => Math.round(v || 0).toLocaleString("ru-RU");
  const MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"];
  const MON_S = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
  const mLabel = (ym) => { const [y, m] = ym.split("-"); return `${MONTHS[+m - 1]} ${y}`; };
  const mLabelCap = (ym) => { const s = mLabel(ym); return s[0].toUpperCase() + s.slice(1); };
  const mShort = (ym) => MON_S[+ym.split("-")[1] - 1];
  const initials = (n) => n.split(/\s+/).slice(0, 2).map((w) => w[0]).join("");
  const avatar = (t, cls = "") => t.photo
    ? `<img class="doc-ph ${cls}" src="${esc(t.photo)}" alt="" loading="lazy">`
    : `<span class="doc-ph doc-ini ${cls}" aria-hidden="true">${esc(initials(t.name))}</span>`;

  const now = new Date();
  const curYm = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const state = { n: 3, end: curYm, data: null, admin: false };

  // ---------- период ----------
  const endSel = $("#end");
  for (let i = 0; i < 13; i++) {
    const d = new Date(now.getFullYear(), now.getMonth() - i, 1);
    const ym = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
    endSel.insertAdjacentHTML("beforeend", `<option value="${ym}">${mLabel(ym)}${i === 0 ? " (текущий)" : ""}</option>`);
  }
  const segBtns = [...document.querySelectorAll("#period button")];
  const paintSeg = () => segBtns.forEach((b) => b.setAttribute("aria-pressed", String(+b.dataset.n === state.n)));
  segBtns.forEach((b) => b.addEventListener("click", () => { state.n = +b.dataset.n; paintSeg(); render(); }));
  endSel.addEventListener("change", () => { state.end = endSel.value; load(); });
  paintSeg();

  // ---------- маршрут ----------
  const route = () => {
    const p = new URLSearchParams(location.hash.slice(1));
    return { t: p.get("t") ? +p.get("t") : null, m: p.get("m") };
  };
  window.addEventListener("hashchange", () => { render(); window.scrollTo({ top: $(".sales-bar").offsetTop - 90, behavior: "smooth" }); });

  // ---------- данные ----------
  async function load() {
    $("#err").innerHTML = "";
    const r = await fetch(`/api/sales/summary?months=12&end=${state.end}`);
    if (r.status === 401) { location.href = "/login?next=/sales"; return; }
    const d = await r.json().catch(() => ({}));
    if (!r.ok) {
      $("#err").innerHTML = `<div class="notice">${esc(d.detail || "Не удалось загрузить данные")}</div>`;
      $("#kpis").innerHTML = ""; $("#view").innerHTML = ""; document.querySelector(".charts").hidden = true;
      return;
    }
    state.data = d; state.admin = d.admin;
    $("#demo-note").hidden = !d.demo;
    if (d.admin) { $("#admin").hidden = false; loadSettings(); }
    render();
  }

  const lastN = (arr, n) => arr.slice(Math.max(0, arr.length - n));
  const sum = (arr, k) => arr.reduce((a, x) => a + (x[k] || 0), 0);

  function render() {
    const d = state.data; if (!d) return;
    document.querySelector(".charts").hidden = false;
    let { t, m } = route();
    if (!state.admin) t = d.me;
    const th = t ? d.therapists.find((x) => x.id === t) : null;
    if (t && !th) { location.hash = ""; return; }
    const series = th ? th.series : d.series;
    const per = lastN(series, state.n);
    const periodTxt = state.n === 1 ? mLabel(state.end) : `${mLabel(per[0].month)} — ${mLabel(per[per.length - 1].month)}`;

    // хлебные крошки и шапка
    const crumbs = [];
    if (state.admin) crumbs.push(th ? `<a href="#">Все врачи</a>` : `<span>Все врачи</span>`);
    if (th) crumbs.push(m ? `<a href="#t=${th.id}">${esc(th.name)}</a>` : `<span>${esc(th.name)}</span>`);
    if (th && m) crumbs.push(`<span>${mLabelCap(m)}</span>`);
    $("#crumbs").innerHTML = crumbs.join('<i aria-hidden="true">›</i>');
    if (th && !state.admin) {
      $("#hero-eyebrow").textContent = th.title;
      $("#hero-title").textContent = th.name;
      $("#hero-lead").textContent = "Ваши личные продажи БАД и доход по системе мотивации. Нажмите на месяц, чтобы увидеть расчёт и список продаж.";
    }

    // показатели
    const k = th
      ? [["Продажи БАД", rub(sum(per, "bad_sum")), periodTxt],
         ["Упаковок продано", num(sum(per, "bad_qty")), `${num(sum(per, "bad_count"))} продаж`],
         ["Бонус за БАД", rub(sum(per, "bad_bonus")), "5% или 10% при плане отделения"],
         ["Доход по мотивации", rub(sum(per, "income")), state.n === 1 ? "за месяц" : `в среднем ${rub(sum(per, "income") / per.length)} в месяц`]]
      : [["Продажи БАД отделения", rub(sum(per, "bad_sum")), periodTxt],
         ["Упаковок продано", num(sum(per, "bad_qty")), `${d.therapists.length} врачей`],
         ["План отделения по БАД", `${per.filter((x) => x.plan_met).length} из ${per.length}`, `месяцев выполнен · план ${rub(d.rates.dept_plan)} в месяц`],
         ["Фонд оплаты врачей", rub(sum(per, "income")), `из них бонусы за БАД ${rub(sum(per, "bad_bonus"))}`]];
    $("#kpis").innerHTML = k.map(([a, b, c]) => `<div class="kpi"><span>${a}</span><b>${b}</b><small>${esc(c)}</small></div>`).join("");

    // графики: не меньше 6 месяцев для контекста, выбранный период подсвечен
    const span = lastN(series, Math.max(6, state.n));
    const sel = new Set(per.map((x) => x.month));
    barChart($("#ch-bad"), span, "bad_sum", sel, th ? null : d.rates.dept_plan, m);
    barChart($("#ch-inc"), span, "income", sel, null, m);
    $("#ch-inc-cap").textContent = th ? "Доход по мотивации, ₽ по месяцам" : "Фонд оплаты врачей, ₽ по месяцам";

    if (th && m) return monthView(th, m);
    if (th) return therapistView(th, per);
    overview(d, per);
  }

  // ---------- обзор отделения ----------
  function overview(d, per) {
    const months = new Set(per.map((x) => x.month));
    const rows = d.therapists.map((t) => {
      const s = t.series.filter((x) => months.has(x.month));
      return { t, bad: sum(s, "bad_sum"), qty: sum(s, "bad_qty"), bonus: sum(s, "bad_bonus"), inc: sum(s, "income") };
    }).sort((a, b) => b.bad - a.bad);
    const max = Math.max(1, ...rows.map((r) => r.bad));
    const top = topProducts(d, per);
    $("#view").innerHTML = `
      <h2 class="sales-h">Врачи-терапевты</h2>
      <div class="tbl-wrap"><table class="tbl docs">
        <thead><tr><th>Врач</th><th class="num">Продажи БАД</th><th class="num">Упаковок</th><th class="num">Бонус за БАД</th><th class="num">Доход по мотивации</th></tr></thead>
        <tbody>${rows.map((r) => `
          <tr data-href="#t=${r.t.id}" tabindex="0">
            <td><div class="doc">${avatar(r.t)}<div><a href="#t=${r.t.id}">${esc(r.t.name)}</a>${r.t.fictional ? ' <span class="tag">вымышленный</span>' : ""}<small>${esc(r.t.title)}</small></div></div></td>
            <td class="num"><span class="inbar" style="--w:${(r.bad / max * 100).toFixed(1)}%"></span>${rub(r.bad)}</td>
            <td class="num">${num(r.qty)}</td><td class="num">${rub(r.bonus)}</td><td class="num"><b>${rub(r.inc)}</b></td>
          </tr>`).join("")}</tbody>
        <tfoot><tr><td>Итого</td><td class="num">${rub(sum(rows, "bad"))}</td><td class="num">${num(sum(rows, "qty"))}</td><td class="num">${rub(sum(rows, "bonus"))}</td><td class="num">${rub(sum(rows, "inc"))}</td></tr></tfoot>
      </table></div>
      ${top}`;
    bindRows();
  }

  // Топ БАД сервер считает за 12 месяцев до выбранного месяца.
  function topProducts(d) {
    if (!d.top_products || !d.top_products.length) return "";
    const max = Math.max(...d.top_products.map((x) => x.s));
    return `<h2 class="sales-h">Самые продаваемые БАД <small>за 12 месяцев</small></h2>
      <ol class="top-list">${d.top_products.map((p) => `<li><span class="tp-name">${esc(p.title)}</span><span class="tp-bar"><i style="width:${(p.s / max * 100).toFixed(1)}%"></i></span><span class="tp-val">${rub(p.s)} · ${num(p.q)} уп.</span></li>`).join("")}</ol>`;
  }

  // ---------- врач ----------
  function therapistView(t, per) {
    const rows = [...t.series].reverse();
    $("#view").innerHTML = `
      ${state.admin ? `<div class="doc-head">${avatar(t, "big")}<div><h2>${esc(t.name)}${t.fictional ? ' <span class="tag">вымышленный</span>' : ""}</h2><p>${esc(t.title)}</p>${t.login ? `<p class="src">Учётная запись: ${esc(t.login)}</p>` : ""}</div></div>` : ""}
      <h2 class="sales-h">По месяцам <small>нажмите на месяц, чтобы увидеть расчёт и продажи</small></h2>
      <div class="tbl-wrap"><table class="tbl">
        <thead><tr><th>Месяц</th><th class="num">Продажи БАД</th><th class="num">Упаковок</th><th class="num">Бонус за БАД</th><th class="num">Доход по мотивации</th></tr></thead>
        <tbody>${rows.map((x) => `
          <tr data-href="#t=${t.id}&m=${x.month}" tabindex="0" class="${per.some((p) => p.month === x.month) ? "in" : ""}">
            <td><a href="#t=${t.id}&m=${x.month}">${mLabelCap(x.month)}</a>${x.month === curYm ? ' <span class="tag">идёт</span>' : ""}</td>
            <td class="num">${rub(x.bad_sum)}</td><td class="num">${num(x.bad_qty)}</td><td class="num">${rub(x.bad_bonus)}</td><td class="num"><b>${rub(x.income)}</b></td>
          </tr>`).join("")}</tbody>
      </table></div>`;
    bindRows();
  }

  // ---------- месяц врача ----------
  async function monthView(t, m) {
    $("#view").innerHTML = '<p class="hist-empty">Загрузка…</p>';
    const r = await fetch(`/api/sales/therapist/${t.id}/month/${m}`);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { $("#view").innerHTML = `<div class="notice">${esc(d.detail || "Ошибка")}</div>`; return; }
    const inc = d.income;
    const planTxt = d.dept_sum >= d.dept_plan
      ? `План отделения по БАД выполнен: ${rub(d.dept_sum)} из ${rub(d.dept_plan)}, ставка ${inc.bad_rate}%.`
      : `План отделения по БАД: ${rub(d.dept_sum)} из ${rub(d.dept_plan)}${m === curYm ? " (месяц идёт)" : ""}, ставка ${inc.bad_rate}%.`;
    $("#view").innerHTML = `
      <div class="doc-head">${avatar(t, "big")}<div><p class="eyebrow">${mLabelCap(m)}</p><h2>${esc(t.name)}</h2><p>${esc(t.title)}</p></div>
        <div class="doc-total"><span>Доход за месяц</span><b>${rub(inc.total)}</b></div></div>
      <div class="month-grid">
        <section>
          <h2 class="sales-h">Расчёт дохода</h2>
          <table class="tbl calc">
            <tbody>${inc.rows.map((x) => `<tr class="${x.amount ? "" : "zero"}"><td>${esc(x.label)}<small>${esc(x.detail)}</small></td><td class="num">${rub(x.amount)}</td></tr>`).join("")}</tbody>
            <tfoot><tr><td>Итого за месяц</td><td class="num">${rub(inc.total)}</td></tr></tfoot>
          </table>
          <p class="src">${esc(planTxt)} Консультации учитываются внутри гарантированных 150 000 ₽, сверху платится только превышение.</p>
        </section>
        <section>
          <h2 class="sales-h">Продажи БАД <small>${d.sales.length} продаж на ${rub(d.bad_sum)}</small></h2>
          ${d.sales.length ? `<div class="tbl-wrap"><table class="tbl sales-list">
            <thead><tr><th>Дата</th><th>БАД</th><th class="num">Кол-во</th><th class="num">Сумма</th><th>Пациент</th><th>Диагноз, симптомы</th></tr></thead>
            <tbody>${d.sales.map((s) => `<tr>
              <td>${s.sold_at.slice(8, 10)}.${s.sold_at.slice(5, 7)}</td><td>${esc(s.title)}</td>
              <td class="num">${s.qty}</td><td class="num">${rub(s.amount)}</td>
              <td>${s.last_name ? esc(`${s.last_name} ${s.first_name}`) : '<span class="muted">—</span>'}</td>
              <td>${s.diagnosis || s.symptoms ? esc([s.diagnosis, s.symptoms].filter(Boolean).join("; ")) : '<span class="muted">—</span>'}</td>
            </tr>`).join("")}</tbody></table></div>` : '<p class="hist-empty">В этом месяце продаж нет.</p>'}
          <div class="clients-note">
            <h3>Пациенты</h3>
            ${d.clients.length
              ? `<ul>${d.clients.map((c) => `<li><b>${esc(c.name)}</b> · ${rub(c.amount)}, ${c.items} уп.${c.diagnoses.length ? ` · ${esc(c.diagnoses.join(", "))}` : ""}</li>`).join("")}</ul>`
              : `<p class="src">Учёт пациентов подготовлен, но пока не ведётся. Когда к продаже будет привязан пациент, здесь появятся его фамилия и имя, что ему продано и с каким диагнозом или симптомами назначен БАД.</p>`}
          </div>
        </section>
      </div>`;
  }

  function bindRows() {
    document.querySelectorAll("tr[data-href]").forEach((tr) => {
      const go = (e) => { if (e.target.closest("a")) return; location.hash = tr.dataset.href.slice(1); };
      tr.addEventListener("click", go);
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter") go(e); });
    });
  }

  // ---------- столбчатый график (одна серия, без второй оси) ----------
  const tip = document.createElement("div");
  tip.className = "ch-tip"; tip.hidden = true; document.body.appendChild(tip);

  function niceMax(v) {
    if (v <= 0) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    for (const k of [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (k * p >= v) return k * p;
    return 10 * p;
  }
  const short = (v) => v >= 1e6 ? (v / 1e6).toLocaleString("ru-RU", { maximumFractionDigits: 1 }) + " млн" : v >= 1e3 ? Math.round(v / 1e3) + " тыс" : String(v);

  function barChart(el, data, key, sel, ref, hi) {
    const W = el.clientWidth || 520, H = 220, L = 56, R = 8, T = 14, B = 28;
    const max = niceMax(Math.max(ref || 0, ...data.map((x) => x[key])) * 1.05);
    const iw = W - L - R, ih = H - T - B, step = iw / data.length;
    const bw = Math.max(6, Math.min(36, step * 0.56));
    const y = (v) => T + ih - (v / max) * ih;
    let g = "";
    for (let i = 0; i <= 4; i++) {
      const v = (max / 4) * i, yy = y(v);
      g += `<line x1="${L}" x2="${W - R}" y1="${yy}" y2="${yy}" class="grid"/><text x="${L - 8}" y="${yy + 4}" class="ax" text-anchor="end">${short(v)}</text>`;
    }
    let bars = "";
    data.forEach((x, i) => {
      const cx = L + step * i + step / 2, v = x[key], h = Math.max(0, T + ih - y(v));
      const on = sel.has(x.month), cur = hi ? x.month === hi : false;
      const r = Math.min(4, bw / 2, h);
      const top = T + ih - h;
      const path = h > 0 ? `M${cx - bw / 2},${T + ih} V${top + r} Q${cx - bw / 2},${top} ${cx - bw / 2 + r},${top} H${cx + bw / 2 - r} Q${cx + bw / 2},${top} ${cx + bw / 2},${top + r} V${T + ih} Z` : "";
      bars += `<path d="${path}" class="bar ${on ? "on" : ""} ${cur ? "cur" : ""}"/>`;
      if (step >= 26 || (data.length - 1 - i) % 2 === 0) bars += `<text x="${cx}" y="${H - 8}" class="ax" text-anchor="middle">${mShort(x.month)}</text>`;
      bars += `<rect x="${L + step * i}" y="${T}" width="${step}" height="${ih}" class="hit" data-i="${i}"/>`;
    });
    const refLine = ref ? `<line x1="${L}" x2="${W - R}" y1="${y(ref)}" y2="${y(ref)}" class="ref"/><text x="${L + 6}" y="${y(ref) - 6}" class="ax ref-t" text-anchor="start">план отделения ${short(ref)}</text>` : "";
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="${esc(el.previousElementSibling ? el.previousElementSibling.textContent : "")}">${g}${bars}${refLine}<line x1="${L}" x2="${W - R}" y1="${T + ih}" y2="${T + ih}" class="base"/></svg>`;
    el.querySelectorAll(".hit").forEach((h) => {
      const x = data[+h.dataset.i];
      h.addEventListener("mousemove", (e) => {
        tip.hidden = false;
        tip.innerHTML = `<b>${mLabelCap(x.month)}</b><span>${rub(x[key])}</span>${key === "bad_sum" && "plan_met" in x ? `<small>${x.plan_met ? "план отделения выполнен" : "план отделения не выполнен"}</small>` : ""}`;
        tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px";
        tip.style.top = e.clientY - tip.offsetHeight - 12 + "px";
      });
      h.addEventListener("mouseleave", () => { tip.hidden = true; });
    });
  }
  let rt; window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(render, 150); });

  // ---------- настройки администратора ----------
  const RATE_FIELDS = [
    ["guarantee", "Гарантированная оплата, ₽"], ["long_primary", "Первичная, длинная программа, ₽"], ["long_final", "Заключительная, длинная программа, ₽"],
    ["checkup_primary", "Первичная, чек-ап, ₽"], ["checkup_final", "Заключительная, чек-ап, ₽"], ["call", "Звонок пациенту, ₽"],
    ["lab_pct", "Лабораторные анализы, %"], ["services_pct", "Услуги и процедуры, %"], ["duty_shift", "Дежурная смена, ₽"],
    ["endoscopy_threshold", "Эндоскопия: порог, шт."], ["endoscopy_bonus", "Эндоскопия: бонус, ₽"], ["microbiota_each", "Микробиота: за исследование, ₽"],
    ["bad_pct", "БАД: личные продажи, %"], ["bad_pct_plan", "БАД: при плане отделения, %"], ["dept_plan", "План отделения по БАД в месяц, ₽"],
  ];
  async function loadSettings() {
    const s = await fetch("/api/admin/sales/settings").then((r) => r.json());
    $("#rates-fields").innerHTML = RATE_FIELDS.map(([k, l]) => `<label><span>${l}</span><input class="field" name="${k}" type="number" step="any" min="0" value="${s.rates[k]}"></label>`).join("") +
      `<label class="wide"><span>Спец. исследования: ступени «количество:бонус» через запятую</span><input class="field" name="special_steps" value="${s.rates.special_steps.map((x) => x.join(":")).join(", ")}"></label>`;
    $("#demo-info").textContent = s.demo_rows
      ? `Сейчас в базе ${num(s.demo_rows)} демо-продаж за 13 месяцев. Пересоздание сгенерирует новые случайные продажи и показатели; удаление оставит только реальные данные.`
      : "Демо-данных нет.";
    $("#logins").innerHTML = s.therapists.map((t) => `<label class="login-row"><span>${esc(t.name)}</span>
      <select class="field" data-t="${t.id}"><option value="">— нет —</option>${s.users.map((u) => `<option ${u === t.login ? "selected" : ""}>${esc(u)}</option>`).join("")}</select></label>`).join("");
    $("#logins").querySelectorAll("select").forEach((sel) => sel.addEventListener("change", async () => {
      await fetch(`/api/admin/therapists/${sel.dataset.t}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ login: sel.value }) });
      loadSettings(); load();
    }));
  }
  $("#rates").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(e.target), rates = {};
    for (const [k, v] of f.entries()) {
      if (k === "special_steps") rates[k] = String(v).split(",").map((p) => p.split(":").map((n) => +n.trim())).filter((p) => p.length === 2 && p.every((n) => !isNaN(n)));
      else rates[k] = +v;
    }
    const r = await fetch("/api/admin/sales/rates", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ rates }) });
    const d = await r.json().catch(() => ({}));
    $("#rates-msg").innerHTML = r.ok ? '<p class="saved">Ставки сохранены, доход пересчитан.</p>' : `<div class="notice">${esc(d.detail || "Ошибка")}</div>`;
    if (r.ok) load();
  });
  const demo = async (action, confirmText) => {
    if (!confirm(confirmText)) return;
    const r = await fetch("/api/admin/sales/demo", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action }) });
    $("#demo-msg").innerHTML = r.ok ? '<p class="saved">Готово.</p>' : '<div class="notice">Ошибка</div>';
    loadSettings(); load();
  };
  $("#demo-regen").addEventListener("click", () => demo("regenerate", "Пересоздать демо-данные? Текущие демо-продажи заменятся новыми случайными."));
  $("#demo-wipe").addEventListener("click", () => demo("wipe", "Удалить все демо-данные? Останутся только реальные продажи."));

  load();
})();
