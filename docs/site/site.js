// Language of the page: a saved choice, else the browser's; ?lang=de|en in the URL wins.
(() => {
  const root = document.documentElement;
  const fromUrl = new URLSearchParams(location.search).get('lang');
  let saved = null;
  try { saved = localStorage.getItem('vinyl-site-lang'); } catch { /* private mode */ }
  const browser = (navigator.language || 'en').toLowerCase().startsWith('de') ? 'de' : 'en';
  const pick = ['de', 'en'].includes(fromUrl) ? fromUrl : saved || browser;

  function apply(lang) {
    root.dataset.lang = lang;
    root.lang = lang;
    const title = root.dataset[`title${lang === 'de' ? 'De' : 'En'}`];
    if (title) document.title = title;
    const description = document.querySelector(`meta[name="description"][data-lang="${lang}"]`);
    if (description) document.querySelector('meta[name="description"]:not([data-lang])')?.setAttribute('content', description.content);
    document.querySelectorAll('.lang button').forEach(b => b.setAttribute('aria-pressed', String(b.value === lang)));
  }
  apply(pick);                                                         // before the page paints
  document.addEventListener('DOMContentLoaded', () => apply(root.dataset.lang));   // buttons, meta

  document.addEventListener('click', e => {
    const button = e.target.closest('.lang button');
    if (!button) return;
    apply(button.value);
    try { localStorage.setItem('vinyl-site-lang', button.value); } catch { /* private mode */ }
  });
})();
