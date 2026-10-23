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
    const description = root.dataset[`description${lang === 'de' ? 'De' : 'En'}`];
    if (description) document.querySelector('meta[name="description"]')?.setAttribute('content', description);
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

// App Store badge: on a computer show a QR code to scan with the iPhone; on a phone or tablet go straight to the store.
document.addEventListener('click', e => {
  const badge = e.target.closest('[data-appstore]');
  const dialog = document.getElementById('appstore-dialog');
  if (!badge || !dialog?.showModal || matchMedia('(pointer: coarse)').matches) return;
  e.preventDefault();
  dialog.showModal();
});
document.addEventListener('click', e => {
  if (e.target.matches?.('dialog.qr-dialog')) e.target.close();   // click on the backdrop
});

// Copy the install command.
document.addEventListener('click', async e => {
  const button = e.target.closest('[data-copy]');
  if (!button) return;
  const text = document.querySelector(button.dataset.copy)?.textContent.trim();
  try { await navigator.clipboard.writeText(text); } catch { return; }
  button.classList.add('done');
  setTimeout(() => button.classList.remove('done'), 1600);
});
