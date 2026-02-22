(function () {
  const storageKey = "sitestart-theme";
  const body = document.body;
  const themeToggle = document.getElementById("theme-toggle");
  const yearElement = document.getElementById("current-year");
  const form = document.getElementById("contact-form");
  const formStatus = document.getElementById("form-status");

  function applyTheme(theme) {
    body.classList.toggle("dark", theme === "dark");
  }

  const savedTheme = localStorage.getItem(storageKey);
  applyTheme(savedTheme === "dark" ? "dark" : "light");

  if (themeToggle) {
    themeToggle.addEventListener("click", function () {
      const nextTheme = body.classList.contains("dark") ? "light" : "dark";
      applyTheme(nextTheme);
      localStorage.setItem(storageKey, nextTheme);
    });
  }

  if (yearElement) {
    yearElement.textContent = String(new Date().getFullYear());
  }

  if (form && formStatus) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      const formData = new FormData(form);
      const name = String(formData.get("name") || "").trim();
      formStatus.textContent = name
        ? "Спасибо, " + name + "! Мы получили сообщение."
        : "Спасибо! Мы получили сообщение.";
      form.reset();
    });
  }
})();
