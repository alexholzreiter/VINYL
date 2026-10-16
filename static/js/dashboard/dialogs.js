// Questions and notices in VINYL's own style instead of the browser's confirm() and alert().
// A <dialog> opened with showModal() lies above every other dialog (settings, memory).
import { t } from '../i18n.js';

let dialog = null;

function build() {
  dialog = document.createElement('dialog');
  dialog.className = 'ask-dialog';
  dialog.innerHTML = `
    <form method="dialog" class="ask-body">
      <h2 class="ask-title"></h2>
      <p class="ask-text"></p>
      <div class="ask-actions">
        <button class="ghost-button ask-cancel" value="cancel" type="submit"></button>
        <button class="primary-button ask-ok" value="ok" type="submit"></button>
      </div>
    </form>`;
  // a click next to the box counts as "cancel"
  dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close('cancel'); });
  document.body.append(dialog);
}

function open({ title, text = '', ok, cancel, danger = false }) {
  if (!dialog) build();
  if (dialog.open) dialog.close('cancel');      // a newer question replaces an unanswered one
  dialog.querySelector('.ask-title').textContent = title;
  dialog.querySelector('.ask-text').textContent = text;
  dialog.querySelector('.ask-text').hidden = !text;
  const okButton = dialog.querySelector('.ask-ok'), cancelButton = dialog.querySelector('.ask-cancel');
  okButton.textContent = ok;
  okButton.classList.toggle('is-danger', danger);
  cancelButton.textContent = cancel ?? '';
  cancelButton.hidden = !cancel;
  dialog.returnValue = 'cancel';
  dialog.showModal();
  okButton.focus();
  return new Promise(resolve => {
    dialog.addEventListener('close', () => resolve(dialog.returnValue === 'ok'), { once: true });
  });
}

/** Yes or no. Resolves true when the action button was chosen. */
export function ask(title, text, { ok = t('OK'), cancel = t('Cancel'), danger = false } = {}) {
  return open({ title, text, ok, cancel, danger });
}

/** A notice with a single button. */
export function tell(title, text = '') {
  return open({ title, text, ok: t('OK') });
}
