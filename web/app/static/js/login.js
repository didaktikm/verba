(() => {
  const q = new URLSearchParams(location.search);
  const n = q.get("next");
  if (n && n.startsWith("/") && !n.startsWith("//")) document.getElementById("next").value = n;
  const e = q.get("error");
  if (e) {
    const el = document.getElementById("err");
    el.hidden = false;
    if (e === "locked") el.textContent = "Слишком много попыток. Попробуйте через 10 минут.";
  }
})();
