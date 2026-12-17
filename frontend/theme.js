// Theme: "auto" follows the device, "light" / "dark" are the user's choice, kept in this browser only.
// Loaded in <head> before the stylesheet paints, so the page never flashes the wrong colors.
// The resolved mode goes on <html data-theme="light|dark">; style.css keys the dark colors on it.
(function () {
  var KEY = "theme";
  var mq = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  function pref() {
    var v = null;
    try { v = localStorage.getItem(KEY); } catch (e) { /* storage blocked: stay on auto */ }
    return v === "light" || v === "dark" ? v : "auto";
  }
  function apply() {
    var p = pref();
    var dark = p === "dark" || (p === "auto" && !!(mq && mq.matches));
    var root = document.documentElement;
    root.setAttribute("data-theme", dark ? "dark" : "light");
    root.setAttribute("data-theme-pref", p);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", dark ? "#16222b" : "#0d5c75");
    document.dispatchEvent(new CustomEvent("themechange", { detail: { pref: p, dark: dark } }));
  }
  window.Theme = {
    get: pref,
    set: function (p) {
      try {
        if (p === "light" || p === "dark") localStorage.setItem(KEY, p);
        else localStorage.removeItem(KEY);
      } catch (e) { /* ignore */ }
      apply();
    },
  };
  if (mq) {
    if (mq.addEventListener) mq.addEventListener("change", apply);
    else if (mq.addListener) mq.addListener(apply);
  }
  apply();
})();
