// Общие мелочи для закрытых страниц: показать пункт «Обучение консультанта» администратору и имя пользователя.
(async () => {
  const me = await fetch("/api/me").then((r) => r.json()).catch(() => ({}));
  window.VERBA_ME = me;
  const a = document.getElementById("nav-admin");
  if (a && me.admin) a.hidden = false;
  const out = document.getElementById("nav-out");
  if (out && me.user) out.title = `Вы вошли как ${me.user}`;
  document.dispatchEvent(new CustomEvent("verba:me", { detail: me }));
})();
