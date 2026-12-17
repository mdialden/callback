"""Read an application form, plan answers from the answer bank, fill it, and guard the final button.

The guard: Callback never clicks Submit, Send, Apply or Accept. `GUARD_JS` makes script-driven
submission throw and outlines the final button so the person sees what they press. Python-side,
`refuse_if_final()` stops any click whose text looks like a final action.
"""
from __future__ import annotations

import json
import re

from .. import answers as bank

FINAL_RE = re.compile(r"^\s*(submit|send|apply|apply now|submit application|send application|finish|complete( application)?|"
                      r"accept|i accept|agree and submit|confirm and submit|review and submit)\b", re.I)
CAPTCHA_RE = re.compile(r"recaptcha|hcaptcha|turnstile|challenges\.cloudflare|arkoselabs|funcaptcha|geetest|px-captcha", re.I)
LOGIN_RE = re.compile(r"\b(sign in|log in|create (an )?account|register to apply|password)\b", re.I)


class SubmitRefused(Exception):
    pass


def refuse_if_final(button_text: str) -> None:
    if FINAL_RE.search(button_text or ""):
        raise SubmitRefused(f"Callback never presses '{button_text.strip()}'. You press it.")


GUARD_JS = r"""
(() => {
  if (window.__callbackGuard) return 'already';
  window.__callbackGuard = true;
  const block = function () { throw new Error('Callback guard: the person presses Submit, not a script'); };
  try { HTMLFormElement.prototype.submit = block; HTMLFormElement.prototype.requestSubmit = block; } catch (e) {}
  document.addEventListener('click', (ev) => {
    const el = ev.target && ev.target.closest && ev.target.closest('button,input[type=submit],a[role=button],[role=button]');
    if (!el) return;
    const t = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim();
    if (!ev.isTrusted && /^(submit|send|apply|finish|complete|accept|i accept|agree and submit|confirm and submit|review and submit)\b/i.test(t)) {
      ev.preventDefault(); ev.stopImmediatePropagation();
    }
  }, true);
  const mark = () => document.querySelectorAll('button,input[type=submit]').forEach(el => {
    const t = (el.innerText || el.value || '').trim();
    if (/^(submit|send|apply|finish|complete)/i.test(t) && !el.dataset.cbMarked) {
      el.dataset.cbMarked = '1'; el.style.outline = '3px solid #d97706'; el.title = 'You press this one when you have checked the form';
    }
  });
  mark(); setInterval(mark, 2000);
  return 'guarded';
})()
"""

INSPECT_JS = r"""
(() => {
  const out = [];
  const labelFor = (el) => {
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) return l.innerText; }
    const wrap = el.closest('label'); if (wrap) return wrap.innerText;
    const aria = el.getAttribute('aria-label'); if (aria) return aria;
    const lb = el.getAttribute('aria-labelledby');
    if (lb) return lb.split(/\s+/).map(i => (document.getElementById(i) || {}).innerText || '').join(' ');
    const fs = el.closest('fieldset'); if (fs) { const lg = fs.querySelector('legend'); if (lg) return lg.innerText; }
    let p = el.parentElement;
    for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
      const l = p.querySelector('label,legend,.label,.field-label,[class*=label]');
      if (l && !l.contains(el)) return l.innerText;
    }
    return el.placeholder || el.name || '';
  };
  let n = 0;
  const seenRadio = new Set();
  document.querySelectorAll('input,select,textarea').forEach(el => {
    const type = (el.type || el.tagName).toLowerCase();
    if (['hidden','submit','button','image','reset'].includes(type)) return;
    if (el.disabled || (el.offsetParent === null && type !== 'file')) return;
    if (type === 'radio') { if (seenRadio.has(el.name)) return; seenRadio.add(el.name); }
    const id = 'cb' + (n++); el.dataset.cb = id;
    const f = {uid: id, kind: el.tagName === 'SELECT' ? 'select' : (el.tagName === 'TEXTAREA' ? 'textarea' : type),
               label: (labelFor(el) || '').replace(/\s+/g, ' ').trim().slice(0, 300), name: el.name || '',
               required: el.required || el.getAttribute('aria-required') === 'true', value: el.value || ''};
    if (el.tagName === 'SELECT') f.options = Array.from(el.options).map(o => o.text.trim()).filter(Boolean);
    if (type === 'radio') {
      const group = document.querySelectorAll(`input[type=radio][name="${CSS.escape(el.name)}"]`);
      f.options = Array.from(group).map(r => (labelFor(r) || r.value).trim());
      const fs = el.closest('fieldset'); const lg = fs && fs.querySelector('legend');
      if (lg) f.label = lg.innerText.replace(/\s+/g, ' ').trim();
      group.forEach(r => r.dataset.cb = id);
    }
    out.push(f);
  });
  const frames = Array.from(document.querySelectorAll('iframe')).map(f => f.src || '');
  const text = (document.body && document.body.innerText || '').slice(0, 4000);
  const pw = !!document.querySelector('input[type=password]');
  return JSON.stringify({fields: out, frames, text, password: pw, url: location.href, title: document.title});
})()
"""


def fill_js(uid: str, kind: str, value) -> str:
    v = json.dumps(value)
    return f"""
(() => {{
  const els = document.querySelectorAll('[data-cb="{uid}"]'); if (!els.length) return 'missing';
  const el = els[0]; const v = {v};
  const setNative = (e, val) => {{
    const proto = e.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : (e.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype);
    const d = Object.getOwnPropertyDescriptor(proto, 'value'); d && d.set ? d.set.call(e, val) : (e.value = val);
    e.dispatchEvent(new Event('input', {{bubbles: true}})); e.dispatchEvent(new Event('change', {{bubbles: true}}));
    e.dispatchEvent(new Event('blur', {{bubbles: true}}));
  }};
  if ('{kind}' === 'select') {{
    const o = Array.from(el.options).find(o => o.text.trim() === v); if (!o) return 'no-option'; setNative(el, o.value); return 'ok';
  }}
  if ('{kind}' === 'radio') {{
    const lab = (r) => {{ const l = r.id && document.querySelector(`label[for="${{CSS.escape(r.id)}}"]`); return ((l && l.innerText) || (r.closest('label') || {{}}).innerText || r.value || '').trim(); }};
    const r = Array.from(els).find(r => lab(r) === v); if (!r) return 'no-option'; r.click(); return 'ok';
  }}
  if ('{kind}' === 'checkbox') {{ if (el.checked !== !!v) el.click(); return 'ok'; }}
  setNative(el, v); return 'ok';
}})()
"""


def detect_blockers(page: dict) -> str | None:
    frames = " ".join(page.get("frames") or [])
    if CAPTCHA_RE.search(frames) or CAPTCHA_RE.search(page.get("text", "")[:2000]):
        return "bot check on the page: open it yourself; Callback never solves these"
    if page.get("password") and LOGIN_RE.search(page.get("text", "")) and not page.get("fields_beyond_login"):
        return "account or sign-in needed"
    return None


QUIRKS = {
    "greenhouse": "If the form sits in an iframe (gh_jid in the URL), open boards.greenhouse.io/embed/job_app?for=<board>&token=<id> directly.",
    "lever": "Lever often shows an hCaptcha at submit; the person submits in their own browser if it appears.",
    "workday": "Workday needs an account per employer; create it only with the person's yes, password straight to their manager.",
    "ashby": "Ashby yes/no questions are button groups, not radios; check them by eye before submitting.",
    "icims": "iCIMS forms load in an iframe; open the iframe URL in its own tab.",
    "bamboohr": "BambooHR field ids change per load; labels are used instead.",
    "smartrecruiters": "SmartRecruiters asks for a resume upload first and may auto-fill from it; review the parsed fields.",
}


def greenhouse_direct(url: str) -> str | None:
    m = re.search(r"[?&]gh_jid=(\d+)", url or "")
    b = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([A-Za-z0-9_-]+)", url or "")
    if m and b:
        return f"https://boards.greenhouse.io/embed/job_app?for={b.group(1)}&token={m.group(1)}"
    return None


def plan_fill(fields: list[dict], answers: dict, ctx: dict, files: dict) -> list[dict]:
    """For each field: {uid, label, kind, action: fill|file|leave|never, value, why}. Pure; tested without a browser."""
    plan = []
    for f in fields:
        if f.get("value") and f["kind"] not in ("checkbox", "radio", "file"):
            plan.append({**f, "action": "leave", "why": "already filled"})
            continue
        r = bank.answer(f.get("label", ""), answers, ctx, f.get("kind", "text"), f.get("options"))
        st = r["status"]
        if st == "file":
            path = files.get(r["value"])
            plan.append({**f, "action": "file" if path else "leave", "value": path,
                         "why": f"attach your {r['value']}" if path else f"no {r['value']} file in the pack"})
        elif st == "answered":
            val = r["value"]
            if f["kind"] == "checkbox":
                val = str(val).lower() in ("yes", "true")
            plan.append({**f, "action": "fill", "value": val, "why": r.get("why", "")})
        elif st == "never_tick":
            plan.append({**f, "action": "never", "why": r.get("why", "yours to tick")})
        elif st == "ignore":
            continue
        else:
            plan.append({**f, "action": "leave", "why": r.get("why") or "needs your answer"})
    return plan


def outcome(plan: list[dict], blocker: str | None) -> tuple[str, list[str]]:
    """Just Submit | Needs you | Blocked, with the reasons the person must see."""
    if blocker:
        return "Blocked" if "bot check" in blocker else "Needs you", [blocker]
    needs = [f"{p.get('label') or p.get('name')}: {p['why']}" for p in plan
             if p["action"] == "leave" and p.get("required") and p.get("why") != "already filled"]
    never = [f"{p.get('label')[:80]}: tick it yourself" for p in plan if p["action"] == "never" and p.get("required")]
    if needs or never:
        return "Needs you", needs + never
    return "Just Submit", []
