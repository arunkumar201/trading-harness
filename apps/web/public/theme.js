// Sets the theme and the density before the first paint, so the page never flashes the wrong one.
// A separate file, not inline, so a strict Content-Security-Policy can stay on.
(function () {
  var state = {};
  try {
    state = JSON.parse(localStorage.getItem("harness.preferences") || "{}").state || {};
  } catch {
    // Nothing was kept, or it can't be read. The usual look then.
  }
  var theme = state.theme || "dark";
  var dark =
    theme === "dark" || (theme === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  var density = state.density || "auto";
  if (density === "auto") {
    density = matchMedia("(pointer: coarse)").matches ? "comfortable" : "compact";
  }
  document.documentElement.classList.toggle("dark", dark);
  document.documentElement.dataset.density = density;
})();
