"""Read an application form, plan answers from the answer bank, and decide the tab's state.

Pure Python here is tested without a browser: plan_fill, detect_blockers, outcome. The page scripts
(INSPECT_JS, fill_js, OPTIONS_JS, NEXT_JS) run in the tab through cdp.Tab.eval.

The guard: Callback never clicks Submit, Send, Apply or Accept (guard.py). `GUARD_JS` also makes
script-driven submission throw and outlines the final button so the person sees what they press.
"""
from __future__ import annotations

import json
import re

from .. import answers as bank
from . import quirks as Q
from .cdp import FIND_JS
from .guard import FINAL_RE, LEGAL_RE, SubmitRefused, refuse_if_final  # noqa: F401  (re-exported)

CAPTCHA_RE = re.compile(r"recaptcha|hcaptcha|turnstile|challenges\.cloudflare|arkoselabs|funcaptcha|geetest|px-captcha|"
                        r"captcha-delivery|imperva|incapsula", re.I)
CHALLENGE_TEXT_RE = re.compile(r"verify (that )?you are (a )?human|checking (if the site connection is secure|your browser)|"
                               r"just a moment\.\.\.|are you a robot|press (and|&) hold|complete the security check|"
                               r"select all (images|squares)|i'?m not a robot", re.I)
LOGIN_RE = re.compile(r"\b(sign in|log in|login|create (an )?account|register to apply|password)\b", re.I)
CONSENT_PAGE_RE = re.compile(r"privacy (policy|notice|statement)|terms (of use|and conditions)|data (protection|processing)|"
                             r"consent|arbitration|e-?signature|electronic signature|acknowledg", re.I)
SIGNATURE_RE = re.compile(r"\b(signature|sign your name|initials|e-?sign|electronic(ally)? sign)\b", re.I)
GENERIC_FILE_LABEL = re.compile(r"^(upload|attach|attach file|choose (a )?file|browse|select file|drop (files? )?here.*|"
                                r"drag and drop.*|or drag.*|file|files)$", re.I)


GUARD_JS = r"""
(() => {
  if (window.__callbackGuard) return 'already';
  window.__callbackGuard = true;
  // While Callback works on the page, no script may send the form. Once the page is handed over, the person's own Submit must work,
  // also on sites whose button sends the form by script.
  const block = (own) => function (...a) { if (window.__callbackHandedOver) return own.apply(this, a); throw new Error('Callback guard: the person presses Submit, not a script'); };
  const docs = [document]; document.querySelectorAll('iframe').forEach(f => { try { if (f.contentDocument) docs.push(f.contentDocument); } catch (e) {} });
  for (const d of docs) {
    const W = d.defaultView; if (!W) continue;
    try { const P = W.HTMLFormElement.prototype; P.submit = block(P.submit); P.requestSubmit = block(P.requestSubmit); } catch (e) {}
    d.addEventListener('click', (ev) => {
      const el = ev.target && ev.target.closest && ev.target.closest('button,input[type=submit],a[role=button],[role=button]');
      if (!el) return;
      const t = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim();
      if (!ev.isTrusted && /^(submit|send|apply|finish|complete|accept|i accept|agree|i agree|sign|agree and submit|confirm and submit|review and submit)\b/i.test(t)) {
        ev.preventDefault(); ev.stopImmediatePropagation();
      }
    }, true);
  }
  const mark = () => docs.forEach(d => d.querySelectorAll('button,input[type=submit]').forEach(el => {
    const t = (el.innerText || el.value || '').trim();
    if (/^(submit|send|apply|finish|complete)/i.test(t) && !el.dataset.cbMarked) {
      el.dataset.cbMarked = '1'; el.style.outline = '3px solid #d97706'; el.title = 'You press this one when you have checked the form';
    }
  }));
  mark(); setInterval(mark, 2000);
  return 'guarded';
})()
"""

INSPECT_JS = "{\n" + FIND_JS + r"""
(() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim().slice(0, 300);
  const vis = (el) => { const r = el.getBoundingClientRect(); const W = el.ownerDocument.defaultView;
    const st = W ? W.getComputedStyle(el) : {}; return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none'; };
  const labelFor = (el) => {
    const doc = el.ownerDocument;
    if (el.id) { const l = doc.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l && clean(l.innerText)) return l.innerText; }
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const t = lb.split(/\s+/).map(i => (doc.getElementById(i) || {}).innerText || '').join(' '); if (clean(t)) return t; }
    const aria = el.getAttribute('aria-label'); if (aria) return aria;
    const wrap = el.closest('label'); if (wrap && clean(wrap.innerText)) return wrap.innerText;
    const fs = el.closest('fieldset'); if (fs) { const lg = fs.querySelector('legend'); if (lg) return lg.innerText; }
    let p = el.parentElement;
    for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
      if (p.querySelectorAll('input:not([type=hidden]),select,textarea').length > 3) break;
      const l = p.querySelector('label,legend,.label,.field-label,[class*=label],[class*=Label],[class*=question]');
      if (l && !l.contains(el) && clean(l.innerText)) return l.innerText;
    }
    return el.placeholder || el.name || '';
  };
  const context = (el) => { let p = el.parentElement;
    for (let i = 0; i < 5 && p; i++, p = p.parentElement) { if (p.querySelectorAll('input:not([type=hidden]),select,textarea').length > 3) break;
      const t = clean(p.innerText); if (t && t.length > 3) return t.slice(0, 200); }
    return ''; };
  const isReq = (el, label) => !!(el.required || el.getAttribute('aria-required') === 'true' || /\*\s*$/.test(label || ''));
  const out = []; let n = 0;
  const docs = __cbDocs();
  for (const D of docs) {
    const doc = D.doc;
    doc.querySelectorAll('[data-cb]').forEach(e => e.removeAttribute('data-cb'));
    const seenRadio = new Set();
    doc.querySelectorAll('input,select,textarea,[contenteditable=true]').forEach(el => {
      const ce = el.isContentEditable && !['INPUT', 'TEXTAREA'].includes(el.tagName);
      let type = ce ? 'textarea' : (el.type || el.tagName).toLowerCase();
      if (['hidden', 'submit', 'button', 'image', 'reset', 'password'].includes(type)) return;
      if (el.disabled || (!vis(el) && type !== 'file')) return;
      if (type === 'radio') { if (seenRadio.has(el.name)) return; seenRadio.add(el.name); }
      if (type !== 'file' && el.getAttribute('aria-hidden') === 'true' && el.tabIndex < 0) return;
      const combo = el.tagName === 'INPUT' && (el.getAttribute('role') === 'combobox' || !!el.getAttribute('aria-autocomplete') ||
        /react-select/.test(el.id || '') || !!el.closest('[class*=select__control],[class*=Select-control]'));
      const id = 'cb' + (n++); el.dataset.cb = id;
      const label = clean(labelFor(el));
      const f = {uid: id, kind: el.tagName === 'SELECT' ? 'select' : (el.tagName === 'TEXTAREA' ? 'textarea' : (combo ? 'combobox' : type)),
                 label, name: el.name || '', required: isReq(el, label), value: ce ? clean(el.innerText) : (el.value || ''),
                 frame: docs.indexOf(D)};
      if (combo) { f.searchable = true; const c = el.closest('.select__control') || el.closest('[class*=-control],[class*=control]') || el.closest('[class*=container]');
        const shown = c ? clean(c.innerText) : ''; f.value = /^(select|select\.\.\.|choose|search)/i.test(shown) ? '' : shown; }
      if (el.tagName === 'SELECT') { f.options = Array.from(el.options).map(o => o.text.trim()).filter(Boolean);
        f.value = el.selectedIndex > 0 ? (el.options[el.selectedIndex].text || '') : ''; }
      if (type === 'file') { f.has_file = !!(el.files && el.files.length); f.value = '';
        if (!label || /^(upload|attach|choose|browse|drop|drag|file)/i.test(label)) f.context = context(el); }
      if (type === 'checkbox') f.value = el.checked ? 'checked' : '';
      if (type === 'radio') {
        const group = doc.querySelectorAll(`input[type=radio][name="${CSS.escape(el.name)}"]`);
        f.options = Array.from(group).map(r => clean(labelFor(r) || r.value));
        const fs = el.closest('fieldset'); const lg = fs && fs.querySelector('legend');
        if (lg) f.label = clean(lg.innerText);
        else { const q = el.closest('[role=radiogroup],[class*=question],[class*=field]'); const ql = q && q.querySelector('label,[class*=label]');
               if (ql && !ql.contains(el)) f.label = clean(ql.innerText); }
        f.value = (Array.from(group).find(r => r.checked) || {}).value || '';
        group.forEach(r => r.dataset.cb = id);
      }
      out.push(f);
    });
    // Button dropdowns (Workday "Select One", custom listboxes)
    doc.querySelectorAll('button[aria-haspopup=listbox],div[role=combobox],[role=button][aria-haspopup=listbox]').forEach(el => {
      if (el.dataset.cb || !vis(el)) return;
      const id = 'cb' + (n++); el.dataset.cb = id;
      const label = clean(labelFor(el)); const shown = clean(el.innerText);
      out.push({uid: id, kind: 'combobox', searchable: false, label, name: el.getAttribute('name') || '',
                required: isReq(el, label), value: /^(select one|select|choose|--)/i.test(shown) ? '' : shown, frame: docs.indexOf(D)});
    });
    // Pill groups (Ashby yes/no, role=radiogroup made of buttons)
    doc.querySelectorAll('[role=radiogroup],[class*=yesno],[class*=YesNo],[class*=_yesno],fieldset').forEach(g => {
      if (g.dataset.cb || g.querySelector('input,select,textarea')) return;
      const btns = Array.from(g.querySelectorAll('button,[role=radio]')).filter(vis);
      if (btns.length < 2 || btns.length > 8 || btns.some(b => clean(b.innerText).length > 40)) return;
      const id = 'cb' + (n++); g.dataset.cb = id;
      btns.forEach((b, i) => { b.dataset.cbOpt = String(i); if (b.tagName === 'BUTTON' && (b.getAttribute('type') || 'submit') === 'submit') b.setAttribute('type', 'button'); });
      let label = clean(g.getAttribute('aria-label') || '');
      const lb = g.getAttribute('aria-labelledby'); if (!label && lb) label = clean(lb.split(/\s+/).map(i => (doc.getElementById(i) || {}).innerText || '').join(' '));
      if (!label) { const lg = g.querySelector('legend'); if (lg) label = clean(lg.innerText); }
      if (!label) { let p = g; for (let i = 0; i < 3 && p && !label; i++) { const s = p.previousElementSibling; if (s && clean(s.innerText)) label = clean(s.innerText); p = p.parentElement; } }
      const sel = btns.find(b => b.getAttribute('aria-pressed') === 'true' || b.getAttribute('aria-checked') === 'true' || /\b(active|selected|_active|checked)\b/i.test(b.className));
      out.push({uid: id, kind: 'pills', label, name: '', required: isReq(g, label), options: btns.map(b => clean(b.innerText)),
                value: sel ? clean(sel.innerText) : '', frame: docs.indexOf(D)});
    });
  }
  const frames = Array.from(document.querySelectorAll('iframe')).map(f => f.src || '');
  const widgets = []; for (const D of docs) D.doc.querySelectorAll('.cf-turnstile,[class*=turnstile],.g-recaptcha,.h-captcha,[data-sitekey],[data-hcaptcha-widget-id]').forEach(w => widgets.push((w.className || 'sitekey').toString().slice(0, 40)));
  const buttons = []; for (const D of docs) D.doc.querySelectorAll('button,input[type=submit],a[role=button],[role=button]').forEach(b => {
    if (!vis(b)) return; const t = clean(b.innerText || b.value || b.getAttribute('aria-label')); if (t) buttons.push(t.slice(0, 60)); });
  const text = docs.map(D => (D.doc.body && D.doc.body.innerText) || '').join('\n').slice(0, 6000);
  const pw = docs.some(D => Array.from(D.doc.querySelectorAll('input[type=password]')).some(vis));
  const pwCount = docs.reduce((a, D) => a + Array.from(D.doc.querySelectorAll('input[type=password]')).filter(vis).length, 0);
  const step = (text.match(/step\s+(\d+)\s+(?:of|\/)\s+(\d+)/i) || []).slice(1, 3).map(Number);
  return JSON.stringify({fields: out, frames, widgets, buttons: buttons.slice(0, 40), text, password: pw, password_fields: pwCount,
                         step, url: location.href, title: document.title});
})()
""" + "\n}"

OPTIONS_JS = r"""
(() => { const vis = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const docs = [document]; document.querySelectorAll('iframe').forEach(f => { try { if (f.contentDocument) docs.push(f.contentDocument); } catch (e) {} });
  const out = []; docs.forEach(d => d.querySelectorAll('[data-cb-option]').forEach(e => e.removeAttribute('data-cb-option')));
  for (const d of docs) {
    const fr = d === document ? {left: 0, top: 0} : Array.from(document.querySelectorAll('iframe')).find(f => { try { return f.contentDocument === d; } catch (e) { return false; } }).getBoundingClientRect();
    d.querySelectorAll('[role=option],[class*=select__option],[class*=-option],[data-automation-id=promptOption],[role=listbox] li').forEach(o => {
      if (!vis(o)) return; const t = (o.innerText || '').replace(/\s+/g, ' ').trim(); if (!t || out.some(x => x.text === t)) return;
      const r = o.getBoundingClientRect(); o.dataset.cbOption = String(out.length);
      out.push({text: t.slice(0, 120), n: out.length, x: fr.left + r.left + r.width / 2, y: fr.top + r.top + r.height / 2});
    });
  }
  return out.slice(0, 200); })()
"""

# One of them, scrolled into view and then measured: scrolling a long list moves every other choice.
OPTION_AT_JS = "{\n" + FIND_JS + r"""
((n) => { const sel = `[data-cb-option="${n}"]`; const f = __cbFind(sel); if (!f) return null; f.els[0].scrollIntoView({block: 'nearest', behavior: 'instant'});
  const D = __cbFind(sel).D; const r = f.els[0].getBoundingClientRect(); return {x: D.ox + r.left + r.width / 2, y: D.oy + r.top + r.height / 2}; })(NUMBER)
}"""


def press_option(tab, o: dict) -> None:
    """Press one choice that OPTIONS_JS listed."""
    at = tab.eval(OPTION_AT_JS.replace("NUMBER", str(int(o["n"]))))
    if at:
        tab.mouse(at["x"], at["y"])

NEXT_JS = FIND_JS + r"""
((src) => { const re = new RegExp(src, 'i');
  for (const D of __cbDocs()) D.doc.querySelectorAll('[data-cb-next]').forEach(e => e.removeAttribute('data-cb-next'));
  for (const D of __cbDocs()) for (const b of D.doc.querySelectorAll('button,input[type=submit],[role=button],a[role=button]')) {
    const r = b.getBoundingClientRect(); if (!(r.width > 0 && r.height > 0)) continue;
    const t = (b.innerText || b.value || b.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
    if (re.test(t)) { b.dataset.cbNext = '1'; return t; } }
  return null; })
"""


def value_js(uid: str) -> str:
    """Read a field back after filling (parsers and auto-complete often rewrite fields)."""
    return "{" + FIND_JS + f"""(() => {{ const f = __cbFind('[data-cb="{uid}"]'); if (!f) return null; const el = f.els[0];
      if (el.tagName === 'SELECT') return el.selectedIndex > 0 ? el.options[el.selectedIndex].text : '';
      if (el.type === 'radio') {{ const c = f.els.find(r => r.checked); return c ? c.value : ''; }}
      if (el.type === 'checkbox') return el.checked ? 'checked' : '';
      if (el.isContentEditable && !('value' in el)) return el.innerText;
      return el.value || ''; }})()""" + "}"


def fill_js(uid: str, kind: str, value) -> str:
    v = json.dumps(value)
    k = json.dumps(kind)
    return "{" + FIND_JS + f"""
(() => {{
  const f = __cbFind('[data-cb="{uid}"]'); if (!f) return 'missing';
  const els = f.els; const el = els[0]; const v = {v}; const kind = {k};
  const W = el.ownerDocument.defaultView;
  const setNative = (e, val) => {{
    const proto = e.tagName === 'TEXTAREA' ? W.HTMLTextAreaElement.prototype : (e.tagName === 'SELECT' ? W.HTMLSelectElement.prototype : W.HTMLInputElement.prototype);
    const d = Object.getOwnPropertyDescriptor(proto, 'value'); d && d.set ? d.set.call(e, val) : (e.value = val);
    e.dispatchEvent(new Event('input', {{bubbles: true}})); e.dispatchEvent(new Event('change', {{bubbles: true}}));
    e.dispatchEvent(new Event('blur', {{bubbles: true}}));
  }};
  const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
  if (kind === 'select') {{
    const o = Array.from(el.options).find(o => o.text.trim() === v) || Array.from(el.options).find(o => norm(o.text) === norm(v));
    if (!o) return 'no-option'; setNative(el, o.value); return 'ok';
  }}
  if (kind === 'radio') {{
    const lab = (r) => {{ const l = r.id && r.ownerDocument.querySelector(`label[for="${{CSS.escape(r.id)}}"]`); return ((l && l.innerText) || (r.closest('label') || {{}}).innerText || r.value || '').trim(); }};
    const r = els.find(r => lab(r) === v) || els.find(r => norm(lab(r)) === norm(v)); if (!r) return 'no-option'; r.click(); return r.checked ? 'ok' : 'not-kept';
  }}
  if (kind === 'checkbox') {{ if (el.checked !== !!v) el.click(); return 'ok'; }}
  if (el.isContentEditable && !('value' in el)) {{ el.focus(); el.innerText = v; el.dispatchEvent(new Event('input', {{bubbles: true}})); return 'ok'; }}
  setNative(el, v); return 'ok';
}})()
""" + "}"


def detect_blockers(page: dict, q: dict | None = None) -> str | None:
    """Back-compatible: the reason string when the tab cannot be filled, else None."""
    st = assess(page, q or {})
    return st[1] if st else None


def assess(page: dict, q: dict) -> tuple[str, str, str] | None:
    """(state, reason, kind) when the page stops the filler before any field, else None.
    state: Blocked | Needs you. kind: closed | bot_check | session | consent_gate | login | no_form."""
    url, text = page.get("url") or "", page.get("text") or ""
    fields = [f for f in page.get("fields") or [] if f.get("kind") != "file" or f.get("label") or f.get("context")]
    frames = " ".join(page.get("frames") or [])
    if q and Q.is_closed(url, text if len(fields) < 3 else text[:600], q):
        return "Blocked", "posting closed: the page says it is no longer open", "closed"
    challenge = CHALLENGE_TEXT_RE.search(text[:3000]) is not None
    captcha = bool(CAPTCHA_RE.search(frames) or page.get("widgets") or CAPTCHA_RE.search(text[:2000]))
    if challenge or (captcha and not fields):
        return "Blocked", "bot check on the page: open the tab and do it yourself; Callback never solves these", "bot_check"
    if q.get("signed_in_session") and (page.get("password") or LOGIN_RE.search(text[:1500]) and len(fields) < 3):
        return "Needs you", f"sign in to {q.get('ats') or 'the site'} yourself in this browser profile, then run refill", "session"
    real = [f for f in fields if f.get("kind") not in ("checkbox",) and not CONSENT_PAGE_RE.search(f.get("label") or "")]
    if not real and (CONSENT_PAGE_RE.search(text[:3000]) or any(LEGAL_RE.search(b) for b in page.get("buttons") or [])) and (
            fields or any(LEGAL_RE.search(b) for b in page.get("buttons") or [])):
        return "Blocked", "consent gate: a privacy or terms page comes before the form; accepting it is yours, then run refill", "consent_gate"
    if page.get("password") and len(real) <= 4:
        return "Needs you", "account or sign-in needed", "login"
    if not fields:
        return "Needs you", "no form fields found: the apply button may open another page or need an account", "no_form"
    return None


def submit_notes(page: dict, q: dict) -> list[str]:
    """Things the person will meet at Submit that are theirs (bot check, parser junk), for the status table."""
    notes = []
    if q.get("bot_check") == "at_submit" or page.get("widgets") or CAPTCHA_RE.search(" ".join(page.get("frames") or [])):
        notes.append(f"{q.get('bot_kind') or 'a bot check'} may show at Submit: that one is yours")
    if q.get("parser_junk"):
        notes.append("the resume parser may have added junk to work history: check it")
    if q.get("employer_address_questions"):
        notes.append("asks past employers' street, postal code and reason for leaving")
    return notes


QUIRKS = {k: v.get("notes", "") for k, v in Q.load().items() if not k.startswith("_")}


def greenhouse_direct(url: str) -> str | None:
    m = re.search(r"[?&]gh_jid=(\d+)", url or "")
    b = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([A-Za-z0-9_-]+)", url or "")
    if m and b:
        return f"https://boards.greenhouse.io/embed/job_app?for={b.group(1)}&token={m.group(1)}"
    return None


def _file_role(f: dict, taken: set) -> str | None:
    """resume | cover for a file input, using its label, nearby text, then order (unlabeled inputs)."""
    label = f.get("label") or ""
    text = label if label and not GENERIC_FILE_LABEL.match(label.strip()) else (f.get("context") or "")
    if re.search(r"cover", text, re.I):
        return "cover"
    if re.search(r"resume|résumé|\bcv\b|curriculum", text, re.I):
        return "resume"
    if re.search(r"transcript|portfolio|writing sample|certificat|licen[cs]e|other|additional", text, re.I):
        return None
    return "resume" if "resume" not in taken else ("cover" if "cover" not in taken else None)


def plan_fill(fields: list[dict], answers: dict, ctx: dict, files: dict) -> list[dict]:
    """For each field: {uid, label, kind, action: fill|file|leave|never, value, why}. Pure; tested without a browser."""
    plan, taken = [], set()
    for f in fields:
        kind = f.get("kind", "text")
        if kind == "file":
            if f.get("has_file"):
                plan.append({**f, "action": "leave", "why": "already filled"})
                continue
            role = _file_role(f, taken)
            if role is None:
                plan.append({**f, "action": "leave", "why": f"{(f.get('label') or f.get('context') or 'extra file')[:60]}: attach it if you have it"})
                continue
            taken.add(role)
            path = files.get(role)
            plan.append({**f, "action": "file" if path else "leave", "value": path,
                         "why": f"attach your {role}" if path else f"no {role} file in the pack"})
            continue
        if f.get("value") and kind not in ("checkbox", "radio", "pills"):
            plan.append({**f, "action": "leave", "why": "already filled"})
            continue
        if f.get("value") and kind in ("radio", "pills"):
            plan.append({**f, "action": "leave", "why": "already filled"})
            continue
        if SIGNATURE_RE.search(f.get("label") or ""):
            plan.append({**f, "action": "never", "why": "signatures are yours"})
            continue
        ckind = "radio" if kind == "pills" else kind
        r = bank.answer(f.get("label", ""), answers, ctx, ckind, f.get("options"))
        st = r["status"]
        if st == "file":
            continue
        if st == "answered":
            val = r["value"]
            if kind == "checkbox":
                if LEGAL_RE.search(f.get("label") or ""):
                    plan.append({**f, "action": "never", "why": "yours to tick"})
                    continue
                val = str(val).lower() in ("yes", "true")
            plan.append({**f, "action": "fill", "value": val, "why": r.get("why", "")})
        elif st == "never_tick":
            plan.append({**f, "action": "never", "why": r.get("why", "yours to tick")})
        elif st == "ignore":
            continue
        else:
            plan.append({**f, "action": "leave", "why": r.get("why") or "needs your answer"})
    plan.sort(key=lambda p: 0 if p["action"] == "file" else 1)  # upload first: parsers rewrite other fields
    return plan


def outcome(plan: list[dict], blocker: str | None, state: str | None = None) -> tuple[str, list[str]]:
    """Just Submit | Needs you | Blocked, with the reasons the person must see."""
    if blocker:
        if state:
            return state, [blocker]
        return ("Blocked" if re.search(r"bot check|closed|consent gate", blocker) else "Needs you"), [blocker]
    needs = [f"{p.get('label') or p.get('name')}: {p['why']}" for p in plan
             if p["action"] == "leave" and p.get("required") and p.get("why") != "already filled"]
    needs += [f"{p.get('label') or p.get('name')}: did not take ({p['result']})" for p in plan
              if p["action"] in ("fill", "file") and p.get("result") not in (None, "ok") and p.get("required")]
    never = [f"{(p.get('label') or '')[:80]}: {p['why']}" for p in plan if p["action"] == "never" and p.get("required")]
    if needs or never:
        return "Needs you", needs + never
    return "Just Submit", []
