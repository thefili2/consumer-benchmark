/* Consumer Bench : model output code viewer.
   Each .output-code card lazy-loads its source file on first "Show code"
   click, so report pages stay small even for 30 KB generated files. */
(function () {
  document.querySelectorAll('.output-code').forEach(function (card) {
    var btn = card.querySelector('.code-toggle');
    var pre = card.querySelector('pre');
    var code = card.querySelector('pre code');
    var meta = card.querySelector('.code-meta');
    var src = card.getAttribute('data-src');
    var loaded = false;

    btn.addEventListener('click', function () {
      var open = btn.getAttribute('aria-expanded') === 'true';
      if (open) {
        pre.hidden = true;
        btn.setAttribute('aria-expanded', 'false');
        btn.textContent = 'Show code';
        return;
      }
      pre.hidden = false;
      btn.setAttribute('aria-expanded', 'true');
      btn.textContent = 'Hide code';
      if (loaded) return;
      fetch(src).then(function (res) {
        if (!res.ok) throw new Error(res.status);
        return res.text();
      }).then(function (text) {
        loaded = true;
        code.textContent = text;
        if (meta) {
          var lines = text.split('\n').length;
          meta.textContent = lines + (lines === 1 ? ' line' : ' lines');
        }
      }).catch(function () {
        code.textContent = 'Could not load the file inline. Use Download instead.';
      });
    });
  });
})();