// Sets the theme before the first paint, so the page never flashes the wrong one.
// A separate file, not inline, so a strict Content-Security-Policy can stay on.
(function () {
  var theme = "dark";
  try {
    var saved = JSON.parse(localStorage.getItem("harness.preferences") || "{}");
    theme = (saved.state && saved.state.theme) || "system";
  } catch {
    theme = "system";
  }
  var dark =
    theme === "dark" || (theme === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
})();
