// Runs before the stylesheet so the first paint already has the right Bootstrap theme.
(function () {
  try {
    var stored = localStorage.getItem('yachiyoTheme');
    document.documentElement.dataset.bsTheme = stored === 'light' || stored === 'dark'
      ? stored
      : (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  } catch (e) { /* private mode: keep the light default */ }
})();
