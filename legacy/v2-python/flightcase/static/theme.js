// Chargé avant l'affichage, pour éviter un flash blanc en mode sombre.
(() => {
  const system = matchMedia("(prefers-color-scheme: dark)");
  let choice = "auto";
  try { choice = localStorage.getItem("flightcase-theme") || "auto"; } catch { /* stockage indisponible */ }

  function apply() {
    const dark = choice === "dark" || (choice === "auto" && system.matches);
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.querySelector('meta[name="theme-color"]').content = dark ? "#161718" : "#ffffff";
  }
  apply();
  system.addEventListener("change", apply);

  /** Page ouverte par double-clic ou par un autre serveur (live-server…) : rejoint l'app dès qu'elle est lancée. */
  function joinServer() {
    const app = "http://localhost:4747/";
    document.querySelectorAll("#url, #analyze").forEach((el) => { el.disabled = true; });
    const probe = new Image();
    probe.onload = () => location.replace(app);
    probe.onerror = () => {
      document.getElementById("message").textContent = "Le moteur de FlightCase n’est pas lancé. Dans le Terminal, tape ./FlightCase.command : cette page basculera toute seule.";
      setTimeout(joinServer, 2000);
    };
    probe.src = `${app}flightcase/static/icon-64.png?${Date.now()}`;
  }

  document.addEventListener("DOMContentLoaded", () => {
    for (const input of document.querySelectorAll('input[name="theme"]')) {
      input.checked = input.value === choice;
      input.addEventListener("change", () => {
        choice = input.value;
        try { localStorage.setItem("flightcase-theme", choice); } catch { /* idem */ }
        apply();
      });
    }
    if (location.protocol === "file:") joinServer();
    else fetch("/api/status").then((r) => { if (r.status === 404) joinServer(); }).catch(() => {});
  });
})();
