(() => {
  const $ = (s) => document.querySelector(s);
  const log = $("#log"), input = $("#input"), send = $("#send");
  // ФИО и должность врач вводит сам; они хранятся только в этом браузере.
  const DOC_KEY = "verba.doc.v2";
  const docName = $("#doc-name"), docPos = $("#doc-pos");
  try {
    const raw = localStorage.getItem(DOC_KEY);
    const d = raw ? JSON.parse(raw) : {};
    docName.value = d.name || ""; docPos.value = d.position || "";
  } catch (e) { docName.value = ""; docPos.value = ""; }
  // В старом ключе могло сохраниться подставленное ФИО — не переносим его.
  try { localStorage.removeItem("verba.doc"); } catch (e) {}
  const saveDoc = () => { try { localStorage.setItem(DOC_KEY, JSON.stringify({ name: docName.value, position: docPos.value })); } catch (e) {} };
  docName.addEventListener("input", saveDoc); docPos.addEventListener("input", saveDoc);
  const docFields = () => ({ doctor_name: docName.value.trim(), doctor_position: docPos.value.trim() });
  const history = []; // текущий диалог; на сервере он сохраняется в историю
  let busy = false, enabled = false, activeAbort = null;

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
  // 20 тестовых случаев из набора проверки (web/eval/cases.json), по темам.
  // who — пол и возраст, t — короткая подпись, q — полный текст запроса.
  const EXAMPLES = [
    { g: "Вес и обмен", items: [
      { who: "Ж 48", t: "Перименопауза, инсулинорезистентность", q: "Женщина 48 лет, программа снижения веса. ИМТ 31, окружность талии 96 см. Перименопауза: цикл нерегулярный, приливы, плохо спит. Инсулинорезистентность (HOMA-IR 3,1, HbA1c 5,9%), ЛПНП 4,1 ммоль/л. Лекарства не принимает. Что из ассортимента можно рассмотреть как поддержку?" },
      { who: "Ж 50", t: "Семаглутид: запоры, выпадение волос", q: "Женщина 50 лет, программа «Снижение веса с инъекционной терапией». Семаглутид 1 мг в неделю 4 месяца, минус 9 кг. Жалобы: запоры, тошнота по утрам, выпадение волос. Ферритин 28 нг/мл, 25(OH)D 22 нг/мл. Диабета нет. Что из ассортимента можно предложить для поддержки?" },
      { who: "М 57", t: "Метсиндром, подагра, НАЖБП", q: "Мужчина 57 лет, программа снижения веса. ИМТ 33, окружность талии 112 см. АГ: амлодипин 5 мг + валсартан 160 мг. Преддиабет (HbA1c 6,2%). Подагра, аллопуринол 300 мг. НАЖБП, АЛТ 1,5 нормы. Что из ассортимента можно рассмотреть как поддержку?" },
      { who: "М 63", t: "СД 2 на инсулине, просит ДиаФит", q: "Мужчина 63 лет, СД 2 типа: инсулин гларгин 24 ЕД, гликлазид 60 мг. Программа Майера с ограничением калорийности. Просит ДиаФит-Формулу «для сахара». Можно ли и что ещё?" },
    ] },
    { g: "Сердце и сосуды", items: [
      { who: "Ж 53", t: "ЛПНП 4,8, отказ от статинов", q: "Женщина 53 лет, чек-ап. Менопауза 2 года. АГ: бисопролол 5 мг + амлодипин 5 мг. ЛПНП 4,8 ммоль/л, от статинов отказывается, просит «что-то натуральное от холестерина». Печёночные пробы в норме. Что из ассортимента можно обсудить?" },
      { who: "М 64", t: "ФП на апиксабане, гонартроз", q: "Мужчина 64 лет. Фибрилляция предсердий, апиксабан 5 мг 2 раза в день. АГ, лизиноприл 10 мг. Гонартроз, боли при ходьбе. Цель — суставы. Что можно из ассортимента?" },
      { who: "М 61", t: "Протез клапана, варфарин", q: "Мужчина 61 года. Механический протез аортального клапана, варфарин (целевое МНО 2,5–3,5). ИБС, стенокардия напряжения I ФК. Боли в пояснице и коленях. Что можно из ассортимента для суставов и костей?" },
    ] },
    { g: "Сон, стресс, память", items: [
      { who: "Ж 49", t: "МГТ, тревога, ранние пробуждения", q: "Женщина 49 лет, программа «Антистресс». Перименопауза, получает МГТ (эстрадиол гель + микронизированный прогестерон) по назначению гинеколога. Тревожность, ранние пробуждения в 4–5 утра, высокая рабочая нагрузка, 4 чашки кофе в день. Что из ассортимента для сна и снижения стресса?" },
      { who: "Ж 51", t: "Эсциталопрам, «туман в голове»", q: "Женщина 51 года, программа «Ментальное здоровье». Тревожное расстройство, эсциталопрам 10 мг год. Перименопауза. Жалобы на память, концентрацию, «туман в голове», трудности засыпания. Что из ассортимента можно рассмотреть?" },
      { who: "М 56", t: "Бессонница, золпидем, ГЭРБ", q: "Мужчина 56 лет, топ-менеджер, программа «Антистресс». Стресс, бессонница, золпидем 10 мг 2–3 раза в неделю, 5 чашек кофе в день, вечером алкоголь. ГЭРБ, омепразол 20 мг ежедневно 3 года. АГ, бисопролол 5 мг. Что предложить из ассортимента?" },
      { who: "М 60", t: "Память, Альцгеймер у отца", q: "Мужчина 60 лет, программа «Ментальное здоровье». Жалобы на память и концентрацию, выгорание. АГ: периндоприл 5 мг + индапамид 1,5 мг, АД 135/85. Гиперхолестеринемия, аторвастатин 20 мг. У отца болезнь Альцгеймера. Что из ассортимента можно рассмотреть?" },
    ] },
    { g: "ЖКТ, печень, детокс", items: [
      { who: "Ж 46", t: "СРК, ЖКБ, ИПП 2 года", q: "Женщина 46 лет, программа «нормализация пищеварения». СРК с преобладанием запоров, вздутие. ЖКБ: конкременты в желчном пузыре до 10 мм, бессимптомно. ГЭРБ, эзомепразол 20 мг ежедневно 2 года. Подберите варианты из ассортимента." },
      { who: "М 56", t: "Алкоголь, НАЖБП, статин", q: "Мужчина 56 лет, предприниматель, детокс. Алкоголь 3–4 раза в неделю (вино, крепкие). НАЖБП, АЛТ 2 нормы, триглицериды 3,1, ИМТ 31. Розувастатин 10 мг. Просит что-нибудь «для печени»." },
      { who: "Ж 47", t: "АИТ, миома, ферритин 11", q: "Женщина 47 лет, детокс по Майеру. Аутоиммунный тиреоидит, гипотиреоз, левотироксин 100 мкг (ТТГ 1,8). Миома матки, обильные менструации. Ферритин 11 нг/мл, гемоглобин 121 г/л. Выпадение волос, утомляемость. Что из ассортимента можно предложить?" },
    ] },
    { g: "Кости и суставы", items: [
      { who: "Ж 54", t: "Остеопения, оксалатные камни", q: "Женщина 54 лет, менопауза 3 года. Остеопения (Т-критерий −1,9). АГ: лозартан 50 мг + гидрохлортиазид 12,5 мг. Мочекаменная болезнь (оксалатные камни) 4 года назад. 25(OH)D 24 нг/мл. Цель — кости и суставы." },
      { who: "М 57", t: "Грыжа L5–S1, диклофенак", q: "Мужчина 57 лет, программа «Движение без боли». Хроническая боль в пояснице, грыжа L5–S1, диклофенак курсами по 10 дней, ГЭРБ без постоянной терапии. ИМТ 28. Что из ассортимента можно рассмотреть для суставов и связок?" },
      { who: "Ж 52", t: "РА на метотрексате", q: "Женщина 52 лет, детокс. Ревматоидный артрит, метотрексат 15 мг в неделю + фолиевая кислота по схеме ревматолога. Боли в суставах, утомляемость. Что из ассортимента можно рассмотреть?" },
    ] },
    { g: "Женское и мужское здоровье", items: [
      { who: "Ж 50", t: "Рак груди, тамоксифен", q: "Женщина 50 лет, детокс и снижение веса (ИМТ 29). Рак молочной железы (гормонозависимый) 3 года назад, сейчас тамоксифен 20 мг. Приливы, боли в суставах, плохой сон. Что из ассортимента можно рассмотреть?" },
      { who: "М 62", t: "ДГПЖ, финастерид, тадалафил", q: "Мужчина 62 лет. ДГПЖ: тамсулозин 0,4 мг и финастерид 5 мг, ПСА 1,8 на фоне финастерида. Эректильная дисфункция, тадалафил 5 мг ежедневно. Хочет что-то для мужского здоровья." },
      { who: "Ж 43", t: "Подготовка к ЭКО", q: "Женщина 43 лет, через 2 месяца протокол ЭКО (ведёт репродуктолог). Стресс, плохой сон. 25(OH)D 19 нг/мл, ферритин 30 нг/мл. Лекарств не принимает. Что из ассортимента можно рекомендовать?" },
    ] },
  ];
  const EMPTY = `<div class="stub" id="empty">
      <p class="stub-h">Опишите пациента в поле внизу и нажмите «Отправить»</p>
      <p class="stub-s">Возраст, пол, диагнозы, лекарства с дозами, жалобы и цель заезда. Или выберите тестовый случай — он вставится в поле запроса:</p>
      <div class="ex-groups">${EXAMPLES.map((grp, gi) => `<div class="ex-group">
        <p class="ex-g">${esc(grp.g)}</p>
        <div class="ex-chips">${grp.items.map((e, i) => `<button class="ex" type="button" data-ex="${gi}.${i}" title="${esc(e.q)}"><span class="ex-who">${esc(e.who)}</span>${esc(e.t)}</button>`).join("")}</div>
      </div>`).join("")}</div>
      <p class="stub-s small">Запросы и ответы сохраняются в истории слева и видны только вам.</p>
    </div>`;

  // Автопрокрутка только если врач и так внизу: прокрутил вверх, чтобы читать, — ответ дописывается, страница стоит.
  const nearBottom = () => log.scrollHeight - log.scrollTop - log.clientHeight < 60;

  function add(role, text) {
    $("#empty")?.remove();
    const el = document.createElement("div");
    el.className = "msg " + (role === "user" ? "user" : "bot");
    el.innerHTML = `<div class="who">${role === "user" ? "Врач" : "Консультант"}</div><div class="body"></div>`;
    const body = el.querySelector(".body");
    if (role === "user") body.textContent = text; else body.innerHTML = md(text);
    log.appendChild(el); log.scrollTop = log.scrollHeight;
    return body;
  }

  function lastUserText() {
    for (let i = history.length - 1; i >= 0; i--) if (history[i].role === "user") return history[i].content;
    return "";
  }

  // Печать: в окно печати уходит только ответ, в том же оформлении, что и PDF.
  function printAnswer(bodyEl) {
    if (!bodyEl) return;
    const date = new Date().toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" });
    const area = document.createElement("div");
    area.id = "print-area";
    const f = docFields();
    const who = [f.doctor_name, f.doctor_position, `Дата: ${date}`].filter(Boolean).join(" · ");
    area.innerHTML = `<header class="pr-head"><div class="pr-brand">VERBA</div></header>` +
      `<h1 class="pr-title">Рекомендации к программе заезда</h1><p class="pr-who">${esc(who)}</p>` +
      `<div class="pr-body">${bodyEl.innerHTML}</div>` +
      `<footer class="pr-foot">Поддержка решения, а не назначение. Решение принимает врач. Внутренний сервис медицинского курорта VERBA.</footer>`;
    const prevTitle = document.title;
    document.title = `Рекомендации к программе заезда — ${date}`;
    document.body.appendChild(area);
    const done = () => { area.remove(); document.title = prevTitle; window.removeEventListener("afterprint", done); };
    window.addEventListener("afterprint", done);
    window.print();
  }

  // PDF собирает сервер из текста ответа: скачивается файл в один клик, текст в нём выделяется.
  async function downloadPdf(b, text) {
    const label = b.textContent;
    b.disabled = true; b.textContent = "Готовлю…";
    try {
      const r = await fetch("/api/answer/pdf", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, ...docFields() }) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Не удалось подготовить PDF");
      const url = URL.createObjectURL(await r.blob());
      const a = document.createElement("a");
      a.href = url; a.download = `verba-otvet-${new Date().toLocaleDateString("sv-SE")}.pdf`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      b.textContent = label;
    } catch (e) {
      b.textContent = window.verbaErrorText(e, "Не удалось подготовить PDF");
      setTimeout(() => { b.textContent = label; }, 3000);
    } finally {
      b.disabled = false;
    }
  }

  function addTools(el, getText, cached) {
    const t = document.createElement("div");
    t.className = "tools";
    const admin = window.VERBA_ME && window.VERBA_ME.admin;
    t.innerHTML = '<button class="btn ghost small" type="button" data-a="copy">Копировать</button>' +
      '<button class="btn ghost small" type="button" data-a="pdf">Скачать PDF</button>' +
      '<button class="btn ghost small" type="button" data-a="print">Печать</button>' +
      '<button class="btn ghost small" type="button" data-a="redo">Пересчитать</button>' +
      (admin ? '<button class="btn ghost small" type="button" data-a="teach">Поправить консультанта</button>' : "") +
      (cached ? '<span class="tag" title="Такой же запрос уже разбирался, ответ взят из сохранённых">из кэша</span>' : "");
    const question = lastUserText();
    t.addEventListener("click", async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.dataset.a === "copy") { await navigator.clipboard.writeText(getText()); b.textContent = "Скопировано"; }
      if (b.dataset.a === "pdf") downloadPdf(b, getText());
      if (b.dataset.a === "print") printAnswer(el);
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
    f.innerHTML = `<p class="eyebrow">Корректировка для консультанта</p>
      <textarea class="field" required placeholder="Как нужно отвечать. Например: «При СД 2 типа всегда напоминай проверить B12 у пациентов на метформине» или «Не предлагай Омега-3 при приёме варфарина без пометки о риске кровотечения»."></textarea>
      <div class="teach-msg"></div>
      <div class="teach-actions"><button class="btn small" type="submit">Сохранить в правила</button><button class="btn ghost small" type="button" data-x>Отмена</button></div>`;
    msgEl.appendChild(f);
    const ta = f.querySelector("textarea"), msg = f.querySelector(".teach-msg");
    ta.focus();
    f.querySelector("[data-x]").onclick = () => f.remove();
    const context = `Запрос: ${question.slice(0, 1500)}\n\nОтвет консультанта (начало): ${answer.slice(0, 1500)}`;
    const send = async (force) => {
      msg.innerHTML = '<span class="typing">Проверяю на соответствие правилам безопасности…</span>';
      try {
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
        f.innerHTML = `<p class="saved">Корректировка №${d.id} сохранена и уже действует для следующих запросов. Управление — в разделе <a href="/admin">«Обучение консультанта»</a>.</p>`;
      } catch (e) {
        msg.innerHTML = `<div class="notice">${esc(window.verbaErrorText(e, "Не удалось сохранить корректировку. Попробуйте ещё раз."))}</div>`;
      }
    };
    f.addEventListener("submit", (e) => { e.preventDefault(); if (ta.value.trim()) send(false); });
  }

  // Текст запроса из карточки каталога: один и тот же для БАД, поэтому ответ берётся из кэша.
  function aboutQuery(title, sku) {
    const name = title ? `«${title}» (артикул ${sku})` : `с артикулом ${sku}`;
    return `Подробно опиши БАД ${name} по данным каталога: состав и форма выпуска, ` +
      `для каких целей и кому подходит, режим приёма и дозировка, противопоказания и ограничения, ` +
      `с какими препаратами и состояниями нужна осторожность, с чем сочетается из каталога и чем можно заменить. ` +
      `Если каких-то данных в каталоге нет, прямо так и напиши.`;
  }

  // ---------- запрос ----------
  async function ask(text, refresh = false, retry = false) {
    if (busy || (!refresh && !text.trim())) return;
    busy = true;
    send.textContent = "Остановить";
    const ctrl = new AbortController();
    activeAbort = ctrl;
    if (!refresh) {
      if (!retry) add("user", text);
      history.push({ role: "user", content: text });
    }
    const body = add("bot", "");
    body.innerHTML = '<span class="typing">Анализирую каталог…</span>';
    let acc = "";
    try {
      const r = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: history.slice(-12), refresh, conversation_id: convId }),
        signal: ctrl.signal });
      if (r.status === 401) { location.href = "/login?next=/assistant"; return; }
      if (!r.ok || !r.body) {
        const err = await r.json().catch(() => ({}));
        const detail = typeof err.detail === "string" ? err.detail : "";
        throw new Error(detail || `Не удалось получить ответ (ошибка ${r.status}). Попробуйте ещё раз.`);
      }
      const isNew = !convId;
      convId = r.headers.get("X-Conversation-Id") || convId;
      const cached = r.headers.get("X-Answer-Cache") === "hit";
      if (isNew) loadHistory();
      const reader = r.body.getReader(); const dec = new TextDecoder();
      for (;;) {
        const { value, done } = await reader.read(); if (done) break;
        acc += dec.decode(value, { stream: true });
        const stick = nearBottom();
        body.innerHTML = md(acc);
        if (stick) log.scrollTop = log.scrollHeight;
      }
      if (!acc.trim()) throw new Error("Пустой ответ модели");
      history.push({ role: "assistant", content: acc });
      addTools(body, () => acc, cached);
      markActive();
    } catch (e) {
      if (!refresh) history.pop();
      const aborted = e && e.name === "AbortError";
      if (acc.trim()) body.innerHTML = md(acc);
      const notice = document.createElement("div");
      notice.className = "notice";
      notice.textContent = aborted ? "Ответ остановлен." : window.verbaErrorText(e, "Не удалось получить ответ. Попробуйте ещё раз.");
      notice.append(document.createTextNode(" "));
      const again = document.createElement("button");
      again.type = "button";
      again.className = "linkbtn";
      again.textContent = "Повторить запрос";
      again.addEventListener("click", () => {
        if (busy) return;
        const msg = body.closest(".msg");
        if (msg) msg.remove();
        ask(refresh ? null : text, refresh, true);
      });
      notice.append(again);
      body.append(notice);
    } finally {
      if (activeAbort === ctrl) activeAbort = null;
      busy = false;
      send.disabled = !enabled;
      send.textContent = "Отправить";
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
  function histError(message, retry) {
    document.querySelectorAll("#hlist .hist-error").forEach((x) => x.remove());
    const p = document.createElement("p");
    p.className = "hist-empty hist-error";
    p.append(document.createTextNode(message + " "));
    if (retry) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "linkbtn"; b.textContent = "Повторить";
      b.addEventListener("click", () => { p.remove(); retry(); });
      p.append(b);
    }
    $("#hlist").prepend(p);
  }
  async function loadHistory() {
    try {
      const r = await fetch("/api/history");
      if (r.status === 401) { location.href = "/login?next=/assistant"; return; }
      if (!r.ok) throw new Error("Не удалось загрузить историю.");
      items = (await r.json()).items; renderHistory();
    } catch (e) {
      if (!$("#hlist .hist-item")) $("#hlist").innerHTML = "";
      histError(window.verbaErrorText(e, "Не удалось загрузить историю."), loadHistory);
    }
  }
  async function openConv(id) {
    if (busy) return;
    try {
      const r = await fetch(`/api/history/${encodeURIComponent(id)}`);
      if (!r.ok) throw new Error(r.status === 404 ? "Запрос не найден." : "Не удалось открыть запрос. Попробуйте ещё раз.");
      const c = await r.json();
      convId = c.id; history.length = 0; log.innerHTML = "";
      c.messages.forEach((m) => {
        history.push(m);
        const b = add(m.role, m.content);
        if (m.role === "assistant") addTools(b, () => m.content, false);
      });
      markActive(); input.focus();
    } catch (e) {
      histError(window.verbaErrorText(e, "Не удалось открыть запрос. Попробуйте ещё раз."), () => openConv(id));
    }
  }
  function newConv() { if (busy) return; convId = null; history.length = 0; log.innerHTML = EMPTY; markActive(); input.focus(); }

  $("#hlist").addEventListener("click", async (e) => {
    const it = e.target.closest(".hist-item"); if (!it) return;
    if (e.target.closest(".hdel")) {
      e.stopPropagation();
      if (!confirm("Удалить этот запрос из истории?")) return;
      try {
        const r = await fetch(`/api/history/${encodeURIComponent(it.dataset.id)}`, { method: "DELETE" });
        if (!r.ok) throw new Error("Не удалось удалить запрос. Попробуйте ещё раз.");
        if (it.dataset.id === convId) newConv();
        await loadHistory();
      } catch (err) {
        histError(window.verbaErrorText(err, "Не удалось удалить запрос. Попробуйте ещё раз."));
      }
      return;
    }
    openConv(it.dataset.id);
  });
  $("#hlist").addEventListener("keydown", (e) => { const it = e.target.closest(".hist-item"); if (it && e.key === "Enter") openConv(it.dataset.id); });
  $("#hq").addEventListener("input", renderHistory);
  $("#new").addEventListener("click", newConv);

  $("#form").addEventListener("submit", (e) => {
    e.preventDefault();
    if (busy) { if (activeAbort) activeAbort.abort(); return; }
    if (!enabled) return;
    const t = input.value;
    if (!t.trim()) return;
    input.value = "";
    ask(t);
  });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); $("#form").requestSubmit(); } });
  log.addEventListener("click", (e) => {
    const b = e.target.closest(".ex"); if (!b) return;
    const [gi, i] = b.dataset.ex.split(".").map(Number);
    input.value = EXAMPLES[gi].items[i].q;
    log.querySelectorAll(".ex.on").forEach((x) => x.classList.remove("on"));
    b.classList.add("on");
    input.focus(); input.setSelectionRange(0, 0); input.scrollTop = 0;
  });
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
    if (!enabled) $("#empty").innerHTML = "Консультант ещё не подключён: на сервере не задан ключ API. Каталог уже доступен.";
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
