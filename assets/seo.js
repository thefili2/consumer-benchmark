/* Consumer Bench — shared analytics hook.
   Page SEO tags (title, description, canonical, Open Graph, Twitter, JSON-LD)
   are written statically in each page's <head> so crawlers see them without JS. */
(function () {
  var host = location.hostname;
  var local = location.protocol === 'file:' || host === '' ||
    host === 'localhost' || host === '127.0.0.1' || host === '0.0.0.0' || host === '[::1]' || host === '::1';

  // --- Analytics ( GoatCounter ) — production only, never local previews ---
  if (!local) {
    var s = document.createElement('script');
    s.async = true;
    s.src = 'https://gc.zgo.at/count.js';
    s.dataset.goatcounter = 'https://filicodes.goatcounter.com/count';
    document.head.appendChild(s);
  }
})();
