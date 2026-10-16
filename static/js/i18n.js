// Translations for the scripts: the page embeds the table for its language (see i18n.py).
// The English text is the key; `{name}` placeholders are filled from `values`.
const table = (() => {
  try { return JSON.parse(document.getElementById('i18n')?.textContent || '{}'); } catch { return {}; }
})();

export const lang = document.documentElement.lang || 'en';
export const locale = lang === 'de' ? 'de-AT' : 'en-GB';

export function t(text, values = {}) {
  return (table[text] ?? text).replace(/\{(\w+)\}/g, (match, key) => (key in values ? String(values[key]) : match));
}

/** "once", "twice", "3×" – in the page's language. */
export function times(n) {
  return n === 1 ? t('once') : n === 2 && lang === 'en' ? 'twice' : `${n}×`;
}

/** Choose the language ('auto', 'en', 'de'); the page reloads in it. */
export function setLanguage(choice) {
  const expires = choice === 'auto' ? 'Max-Age=0' : 'Max-Age=31536000';
  document.cookie = `vinyl_lang=${choice === 'auto' ? '' : choice}; Path=/; SameSite=Lax; ${expires}`;
  location.reload();
}
