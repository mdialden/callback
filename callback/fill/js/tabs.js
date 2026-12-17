// Callback tabs helpers, page side. Loaded into every frame of a role tab (main world for the top page and
// same-origin frames; an isolated world or the frame's own session for cross-origin frames).
// Read and tag only: nothing here clicks a button. Clicks are real mouse events sent by Python after the guard.
// Ported and generalised from a working set of tab-filling scripts (dump, set-by-label, file, frame helpers).
(() => {
  if (globalThis.__cbt && globalThis.__cbt.v === 4) return 'ok';
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim();
  const docs = () => { const out = [document];
    document.querySelectorAll('iframe').forEach((f) => { try { const d = f.contentDocument; if (d && d.body) out.push(d); } catch (e) {} });
    return out; };
  const frameOf = (doc) => { if (doc === document) return {left: 0, top: 0};
    const f = Array.from(document.querySelectorAll('iframe')).find((x) => { try { return x.contentDocument === doc; } catch (e) { return false; } });
    return f ? f.getBoundingClientRect() : {left: 0, top: 0}; };
  const vis = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const ENTRY = '.ashby-application-form-field-entry, fieldset, .field-wrapper, .application-question, [data-automation-id^=formField], .form-group, [class*=question]';
  const QTITLE = '.ashby-application-form-question-title, legend, label, [class*=question-title], [class*=label]';
  const labelOf = (el) => {
    const doc = el.ownerDocument; let t = '';
    if (el.id) { const l = doc.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) t = l.innerText; }
    if (!clean(t) && el.getAttribute('aria-labelledby')) t = el.getAttribute('aria-labelledby').split(/\s+/).map((i) => (doc.getElementById(i) || {}).innerText || '').join(' ');
    if (!clean(t) && el.getAttribute('aria-label')) t = el.getAttribute('aria-label');
    const grouped = el.type === 'radio' || el.type === 'checkbox';
    const entry = el.closest(ENTRY);
    if (entry) { const q = entry.querySelector(QTITLE);
      if (q && !q.contains(el) && (!clean(t) || grouped)) t = clean(q.innerText) + (clean(t) && clean(t) !== clean(q.innerText) ? ' :: ' + clean(t) : ''); }
    if (!clean(t)) { const l = el.closest('label'); if (l) t = l.innerText; }
    if (!clean(t)) { let p = el.parentElement;
      for (let i = 0; i < 4 && p && !clean(t); i++, p = p.parentElement) {
        if (p.querySelectorAll('input:not([type=hidden]),select,textarea').length > 3) break;
        const l = p.querySelector('label,legend,[class*=label],[class*=Label]'); if (l && !l.contains(el)) t = l.innerText; } }
    return clean(t || el.placeholder || el.name || el.id).slice(0, 200);
  };
  const optLabel = (x) => clean((x.id && x.ownerDocument.querySelector(`label[for="${CSS.escape(x.id)}"]`) || {}).innerText || (x.closest('label') || {}).innerText || (x.parentElement || {}).innerText || x.value).slice(0, 80);
  const required = (el, label) => !!(el.required || el.getAttribute('aria-required') === 'true' || /\*\s*$|\*\s*::|\(required\)/i.test(label || '') ||
    (el.closest(ENTRY) && el.closest(ENTRY).querySelector('[class*=required], .required, abbr[title=required]')));
  const comboValue = (el) => { const c = el.closest('.select__control') || el.closest('[class*=-control], [class*=Control]') || el.closest('[class*=select-shell], [class*=select__container]');
    if (!c) return '';
    const sv = Array.from(c.querySelectorAll('[class*=single-value], [class*=multi-value__label], [class*=singleValue], [class*=multiValue] [class*=label]')).map((x) => clean(x.innerText)).filter(Boolean);
    return sv.length ? sv.join(' | ') : ''; };  // text typed into the search box is not an answer until an option is picked
  const isCombo = (el) => el.tagName === 'INPUT' && (el.getAttribute('role') === 'combobox' || /react-select/.test(el.id || '') || !!el.closest('.select__control, [class*=Select-control]'));
  const fileShown = (el) => { const names = el.files ? Array.from(el.files).map((f) => f.name) : [];
    if (!el.closest) return '';
    if (names.length) return names.join(', ');
    const box = el.closest('.ashby-application-form-field-entry, .field-wrapper, [class*=upload], [class*=Upload], [class*=attach], [class*=file]') || el.parentElement;
    const m = clean(box && box.innerText).match(/[^\s/\\]+\.(pdf|docx?|rtf|txt|odt)\b/i); return m ? m[0] : ''; };
  let n = 0;
  const tag = (el) => { if (!el.dataset.cbt) el.dataset.cbt = 't' + (Date.now() % 100000) + '_' + (n++); return `[data-cbt="${el.dataset.cbt}"]`; };

  // Every field with its question, whether it is required, and what it holds now. Password values are never read.
  const fields = () => {
    const out = []; const groups = new Map();
    for (const doc of docs()) {
      for (const el of doc.querySelectorAll('input:not([type=hidden]), textarea, select, [contenteditable=true]')) {
        const type = (el.type || el.tagName).toLowerCase();
        if (['submit', 'button', 'image', 'reset'].includes(type)) continue;
        if (!vis(el) && !['file', 'radio', 'checkbox'].includes(type)) continue;
        if (/recaptcha|captcha|turnstile/i.test((el.name || '') + (el.id || ''))) continue;
        if (type !== 'file' && el.getAttribute('aria-hidden') === 'true' && el.tabIndex < 0) continue;  // validation shadow of a dropdown
        const label = labelOf(el);
        if (type === 'radio' || type === 'checkbox') {
          const entry = el.closest(ENTRY); const key = type + ':' + (el.name || (entry ? tag(entry) : el.id));
          const g = groups.get(key) || {kind: type, label, required: required(el, label), options: [], value: [], sel: entry ? tag(entry) : tag(el)};
          const ol = optLabel(el); g.options.push(ol); if (el.checked) g.value.push(ol); groups.set(key, g); continue; }
        const f = {kind: el.tagName === 'SELECT' ? 'select' : el.tagName === 'TEXTAREA' ? 'textarea' : isCombo(el) ? 'combobox' : type,
                   label, required: required(el, label), sel: tag(el)};
        if (type === 'password') f.value = el.value ? '(filled, hidden)' : '';
        else if (type === 'file') f.value = fileShown(el);
        else if (f.kind === 'combobox') f.value = comboValue(el);
        else if (f.kind === 'select') f.value = el.selectedIndex > 0 || (el.selectedIndex === 0 && el.options[0] && el.options[0].value) ? clean(el.options[el.selectedIndex].text) : '';
        else if (el.isContentEditable && !('value' in el)) f.value = clean(el.innerText);
        else f.value = el.value || '';
        out.push(f);
      }
      // Upload widgets that replace the file input with a file-name chip once a file is attached (Greenhouse, Ashby)
      for (const box of doc.querySelectorAll('.file-upload, [class*=fileUpload], [class*=file-upload]:not([class*=__])')) {
        if (box.querySelector('input[type=file]') || box.parentElement.closest('.file-upload, [class*=file-upload]:not([class*=__])')) continue;
        const lab = clean((box.querySelector('.upload-label, label, [class*=label]') || {}).innerText || (box.closest(ENTRY) && (box.closest(ENTRY).querySelector(QTITLE) || {}).innerText));
        const fn = box.querySelector('[class*=filename], [class*=fileName], [class*=file-name]');
        out.push({kind: 'file', label: lab.slice(0, 200), required: /\*\s*$/.test(lab) || required(box, lab), sel: tag(box), value: clean(fn && fn.innerText) || fileShown(box)}); }
      // Button dropdowns (Workday "Select One" and other listbox buttons)
      for (const el of doc.querySelectorAll('button[aria-haspopup=listbox], [role=button][aria-haspopup=listbox], div[role=combobox]:not(:has(input))')) {
        if (!vis(el)) continue; const label = labelOf(el); const shown = clean(el.innerText);
        out.push({kind: 'listbox', label, required: required(el, label), sel: tag(el), value: /^(select one|select|choose|--|)$/i.test(shown) ? '' : shown}); }
      // Yes/No pills (Ashby and others)
      for (const e of doc.querySelectorAll(ENTRY)) {
        if (e.querySelector('input:not([type=hidden]):not([type=file]), select, textarea')) continue;
        const bs = Array.from(e.querySelectorAll('button')).filter((b) => vis(b) && clean(b.innerText).length && clean(b.innerText).length <= 40);
        if (bs.length < 2 || bs.length > 8) continue;
        const act = bs.find((b) => b.getAttribute('aria-pressed') === 'true' || b.getAttribute('aria-checked') === 'true' || /active|selected|checked/i.test(b.className));
        const q = e.querySelector(QTITLE); const label = clean(q && q.innerText).slice(0, 200);
        out.push({kind: 'pills', label, required: required(e, label), sel: tag(e), options: bs.map((b) => clean(b.innerText)), value: act ? clean(act.innerText) : ''}); }
    }
    for (const g of groups.values()) { g.value = g.value.join(' | '); out.push(g); }
    return out;
  };

  const KIND = {
    text: 'input:not([type=hidden]):not([type=radio]):not([type=checkbox]):not([type=file]):not([role=combobox]):not([type=submit]):not([type=button]), textarea, [contenteditable=true]',
    combo: 'input[role=combobox], button[aria-haspopup=listbox], [role=button][aria-haspopup=listbox], div[role=combobox]',
    select: 'select', file: 'input[type=file]', password: 'input[type=password]', entry: ENTRY,
  };
  // Tag the first control of `kind` whose question matches the regex `src`. nth picks a later match.
  const find = (src, kind, nth) => { const re = new RegExp(src, 'i'); let k = 0;
    for (const doc of docs()) for (const el of doc.querySelectorAll(KIND[kind] || KIND.text)) {
      if (kind !== 'file' && kind !== 'entry' && !vis(el)) continue;
      if (kind === 'text' && isCombo(el)) continue;
      const txt = kind === 'entry' ? clean((el.querySelector(QTITLE) || {}).innerText) : (kind === 'file' ? labelOf(el) + ' ' + clean((el.closest(ENTRY) || el.parentElement || {}).innerText).slice(0, 200) : labelOf(el));
      if (re.test(txt) && k++ === (nth || 0)) return tag(el); }
    return null; };
  const where = (sel) => { for (const doc of docs()) { const el = doc.querySelector(sel); if (el) return {el, doc}; } return null; };
  const describe = (sel) => { const w = where(sel); if (!w) return null; const el = w.el; el.scrollIntoView({block: 'center', behavior: 'instant'});
    const box = (el.tagName === 'INPUT' && el.getAttribute('role') === 'combobox' && el.closest('.select__control, [class*=-control]')) || el;
    const r = box.getBoundingClientRect(); const fr = frameOf(w.doc);
    return {text: clean(el.innerText || el.value || '').slice(0, 120), tag: el.tagName.toLowerCase(), type: (el.getAttribute('type') || (el.tagName === 'BUTTON' ? 'submit' : '')).toLowerCase(),
            role: el.getAttribute('role') || (el.getAttribute('aria-haspopup') ? 'listbox' : ''), aria: el.getAttribute('aria-label') || '', label: labelOf(el), checked: !!el.checked,
            x: fr.left + r.left + r.width / 2, y: fr.top + r.top + r.height / 2, w: r.width, h: r.height}; };
  // Choices inside a question entry: radios, checkboxes or buttons, each tagged.
  const choices = (sel) => { const w = where(sel); if (!w) return [];
    const els = w.el.matches('input') ? [w.el] : Array.from(w.el.querySelectorAll('input[type=radio], input[type=checkbox], button, [role=radio], [role=checkbox]'));
    return els.filter((x) => x.matches('input') || vis(x)).map((x) => ({sel: tag(x), label: x.matches('input') ? optLabel(x) : clean(x.innerText || x.getAttribute('aria-label')),
      kind: x.type || x.getAttribute('role') || 'button', checked: !!x.checked || x.getAttribute('aria-checked') === 'true' || x.getAttribute('aria-pressed') === 'true'})); };
  // Visible dropdown options (react-select, listbox, Workday prompts) with page coordinates.
  const options = () => { const out = [];
    for (const doc of docs()) { const fr = frameOf(doc);
      for (const o of doc.querySelectorAll('[id^="react-select-"][id*="-option-"], .select__option, [role=option]:not(.iti__country), [data-automation-id=promptOption], [role=listbox] li')) {
        if (!vis(o)) continue; const t = clean(o.innerText); if (!t || out.some((x) => x.text === t)) continue;
        o.scrollIntoView({block: 'nearest', behavior: 'instant'}); const r = o.getBoundingClientRect();
        out.push({text: t.slice(0, 160), sel: tag(o), x: fr.left + r.left + r.width / 2, y: fr.top + r.top + r.height / 2}); } }
    return out.slice(0, 400); };
  const focusSelect = (sel) => { const w = where(sel); if (!w) return 'missing'; const el = w.el; el.scrollIntoView({block: 'center', behavior: 'instant'}); el.focus();
    if (el.isContentEditable && !('value' in el)) { const r = w.doc.createRange(); r.selectNodeContents(el); const s = w.doc.getSelection(); s.removeAllRanges(); s.addRange(r); }
    else if (typeof el.select === 'function') el.select(); return 'ok'; };
  const setNative = (sel, v) => { const w = where(sel); if (!w) return 'missing'; const el = w.el; const W = w.doc.defaultView;
    const proto = el.tagName === 'TEXTAREA' ? W.HTMLTextAreaElement.prototype : el.tagName === 'SELECT' ? W.HTMLSelectElement.prototype : W.HTMLInputElement.prototype;
    const d = Object.getOwnPropertyDescriptor(proto, 'value'); d && d.set ? d.set.call(el, v) : (el.value = v);
    el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); return 'ok'; };
  const blur = (sel) => { const w = where(sel); if (!w) return 'missing'; w.el.dispatchEvent(new FocusEvent('focusout', {bubbles: true})); w.el.blur(); return 'ok'; };
  const value = (sel) => { const w = where(sel); if (!w) return null; const el = w.el; if (el.type === 'password') return el.value ? '(filled, hidden)' : '';
    if (el.tagName === 'SELECT') return el.selectedIndex >= 0 ? clean(el.options[el.selectedIndex].text) : ''; if (isCombo(el)) return comboValue(el);
    if (el.isContentEditable && !('value' in el)) return clean(el.innerText); return el.value || ''; };
  const pickSelect = (sel, src) => { const w = where(sel); if (!w) return 'missing'; const re = new RegExp(src, 'i');
    const o = Array.from(w.el.options).find((o) => re.test(clean(o.text)) && o.value !== ''); if (!o) return 'no option: ' + Array.from(w.el.options).map((o) => clean(o.text)).slice(0, 30).join(' | ');
    setNative(sel, o.value); return 'ok ' + clean(o.text); };
  // Page facts for the guard: step counter, review page, final buttons, bot widgets.
  const page = () => { const text = docs().map((d) => (d.body && d.body.innerText) || '').join('\n');
    const buttons = []; for (const d of docs()) d.querySelectorAll('button, input[type=submit], [role=button], a[role=button]').forEach((b) => { if (vis(b)) { const t = clean(b.innerText || b.value || b.getAttribute('aria-label')); if (t) buttons.push(t.slice(0, 60)); } });
    const step = (text.match(/step\s+(\d+)\s+(?:of|\/)\s+(\d+)/i) || []).slice(1, 3).map(Number);
    const widgets = []; for (const d of docs()) d.querySelectorAll('.cf-turnstile, .g-recaptcha, .h-captcha, [data-sitekey], iframe[src*=captcha], iframe[src*=turnstile], iframe[src*=challenges]').forEach((w) => widgets.push((w.className || w.src || 'captcha').toString().slice(0, 60)));
    const review = /review (your|the) application|please review|review and submit|review your (answers|details)|before you submit/i.test(text.slice(0, 4000)) || /\/review\b|review-module|\/review-/i.test(location.href);
    return {url: location.href, title: document.title, step, review, buttons: buttons.slice(0, 60), widgets, text: text.slice(0, 3000)}; };
  const frames = () => Array.from(document.querySelectorAll('iframe')).map((f) => { const r = f.getBoundingClientRect(); return {src: f.src || '', x: r.left, y: r.top, w: r.width, h: r.height}; });
  globalThis.__cbt = {v: 4, fields, find, describe, choices, options, focusSelect, setNative, blur, value, pickSelect, page, frames, tag};
  return 'ok';
})()
