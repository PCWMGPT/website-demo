/* Google Analytics (GA4) */
(function () {
  var s = document.createElement("script");
  s.async = 1;
  s.src = "https://www.googletagmanager.com/gtag/js?id=G-B55KT2ZPR7";
  document.head.appendChild(s);
  window.dataLayer = window.dataLayer || [];
  function gtag() { dataLayer.push(arguments); }
  window.gtag = gtag;
  gtag("js", new Date());
  gtag("config", "G-B55KT2ZPR7");
})();

/* Microsoft Clarity */
(function (c, l, a, r, i, t, y) {
  c[a] = c[a] || function () { (c[a].q = c[a].q || []).push(arguments); };
  t = l.createElement(r); t.async = 1; t.src = "https://www.clarity.ms/tag/" + i;
  y = l.getElementsByTagName(r)[0]; y.parentNode.insertBefore(t, y);
})(window, document, "clarity", "script", "yrjgtakdbp");
