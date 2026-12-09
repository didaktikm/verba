// Мобильное меню: кнопка-«бургер» в шапке открывает и закрывает список разделов.
(() => {
  const top = document.querySelector(".top"), btn = top && top.querySelector(".burger");
  if (!btn) return;
  const set = (open) => {
    top.classList.toggle("open", open);
    btn.setAttribute("aria-expanded", String(open));
    btn.setAttribute("aria-label", open ? "Закрыть меню" : "Открыть меню");
  };
  btn.addEventListener("click", () => set(!top.classList.contains("open")));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") set(false); });
  document.addEventListener("click", (e) => { if (!top.contains(e.target)) set(false); });
  matchMedia("(min-width: 1181px)").addEventListener("change", (m) => { if (m.matches) set(false); });
})();
