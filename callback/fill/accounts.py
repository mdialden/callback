"""Job-site accounts (Workday, SuccessFactors, Taleo...). Only with the person's yes, per account or per ATS
family (answers.yaml `accounts`). The password is generated and saved to their password manager in the same
step (vault.py), filled into the page, and never printed. Terms boxes on the sign-up page are left for them;
Callback does not press Create Account or Sign In.

answers.yaml:
    accounts:
      consent: per_account        # per_account | per_family | no
      families: [workday]         # ATS families they said yes to (per_family)
      employers: [Example Corp]   # employers they said yes to (per_account)
    secrets:
      password_manager: bitwarden
"""
from __future__ import annotations

import json

from . import vault
from .cdp import FIND_JS

ACCOUNT_JS = "{" + FIND_JS + r"""
(() => {
  const vis = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const out = {email: null, pw: [], terms: [], create: false, create_link: null};
  let n = 0;
  for (const D of __cbDocs()) {
    const d = D.doc;
    const em = Array.from(d.querySelectorAll('input[type=email],input[autocomplete=email],input[name*=email i],input[id*=email i]')).find(vis);
    if (em && !out.email) { em.dataset.cbAcc = 'email'; out.email = 'email'; }
    Array.from(d.querySelectorAll('input[type=password]')).filter(vis).forEach(p => { const id = 'pw' + (n++); p.dataset.cbAcc = id; out.pw.push(id); });
    Array.from(d.querySelectorAll('input[type=checkbox]')).filter(vis).forEach(c => {
      const l = (c.closest('label') || {}).innerText || c.getAttribute('aria-label') || ''; if (l) out.terms.push(l.replace(/\s+/g, ' ').trim().slice(0, 120)); });
    const link = Array.from(d.querySelectorAll('a,button,[role=button]')).find(b => vis(b) && /^\s*create (an )?account\s*$/i.test(b.innerText || ''));
    if (link) { link.dataset.cbAcc = 'create'; out.create_link = 'create'; }
  }
  const t = (document.body.innerText || '');
  out.create = out.pw.length >= 2 || /verify (new )?password|confirm password|create (an )?account/i.test(t) && out.pw.length >= 1 && !/forgot (your )?password/i.test(t);
  return out;
})()
}"""


def set_value_js(acc_id: str, value: str) -> str:
    return "{" + FIND_JS + f"""(() => {{ const f = __cbFind('[data-cb-acc="{acc_id}"]'); if (!f) return 'missing'; const el = f.els[0];
  const W = el.ownerDocument.defaultView; const d = Object.getOwnPropertyDescriptor(W.HTMLInputElement.prototype, 'value');
  el.focus(); d.set.call(el, {json.dumps(value)}); el.dispatchEvent(new Event('input', {{bubbles: true}}));
  el.dispatchEvent(new Event('change', {{bubbles: true}})); el.dispatchEvent(new Event('blur', {{bubbles: true}})); return 'ok'; }})()""" + "}"


def consent_for(answers: dict, ats: str, employer: str) -> bool:
    acc = answers.get("accounts") or {}
    mode = str(acc.get("consent") or "").strip().lower()
    fams = {str(x).strip().lower() for x in acc.get("families") or []}
    emps = {str(x).strip().lower() for x in acc.get("employers") or []}
    if mode in ("", "no", "none", "never", "false"):
        return False
    if (ats or "").lower() in fams and mode in ("per_family", "family", "per_ats", "yes", "all"):
        return True
    return (employer or "").strip().lower() in emps


def account_step(tab, item: dict, answers: dict, ats: str, store=None) -> tuple[str, list[str], str | None]:
    """On a sign-in or sign-up page: fill email and a stored password when consent exists. Returns (state, reasons, secret_name)."""
    company = item.get("company") or ""
    if not consent_for(answers, ats, company):
        return "Needs you", [f"an account is needed on {ats or 'this site'} for {company or 'this employer'}: say yes to "
                             f"create it (this one, or all {ats or 'such'} sites), or create it yourself"], None
    try:
        store = store or vault.store_for(answers)
    except vault.SecretError as e:
        return "Needs you", [str(e)], None
    name = vault.secret_name(ats, company)
    info = tab.eval(ACCOUNT_JS) or {}
    if not info.get("create") and info.get("create_link") and not store.has(name):
        tab.click('[data-cb-acc="create"]')
        tab.wait_ready(15)
        info = tab.eval(ACCOUNT_JS) or {}
    email = (answers.get("identity") or {}).get("email") or ""
    if not info.get("pw"):
        return "Needs you", ["account page found but no password box: open the tab and sign up yourself"], None
    try:
        pw = store.create(name, username=email, url=item.get("apply_url") or item.get("url") or "") if info.get("create") else store.get(name)
    except vault.SecretError as e:
        return "Needs you", [str(e)], None
    if info.get("email") and email:
        tab.eval(set_value_js("email", email))
    for pid in info["pw"]:
        tab.eval(set_value_js(pid, pw))
    del pw
    terms = info.get("terms") or []
    press = "Create Account" if info.get("create") else "Sign In"
    msg = f"account form filled; password saved in {store.backend} as '{name}'. "
    if terms:
        msg += "Tick the terms box yourself if you agree, "
    msg += f"press {press}, confirm any email code, then run refill"
    return "Needs you", [msg], name
