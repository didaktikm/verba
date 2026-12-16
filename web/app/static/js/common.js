// Понятный текст для сетевых и прочих ошибок: не показываем врачу «Failed to fetch».
window.verbaErrorText = (e, fallback = "Не удалось выполнить запрос. Попробуйте ещё раз.") => {
  if (e && e.name === "AbortError") return "Запрос остановлен.";
  if (e instanceof TypeError) return "Не удалось связаться с сервером. Проверьте подключение и попробуйте ещё раз.";
  return (e && e.message) || fallback;
};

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
