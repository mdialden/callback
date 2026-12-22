"""Local application forms, written from scratch, that behave like the main systems: Greenhouse (searchable dropdowns, upload boxes
that turn into a file name), Ashby (Yes/No buttons, questions that appear later), Lever (a resume parser that fills boxes wrongly, a
place search), Workday (five steps in one page, button dropdowns, job blocks), a form inside another site's frame, a plain
employer site with unlabelled uploads and unmarked choices, and a step-by-step form. No system's code is copied.

Every page tells the server what its fields hold (`/truth/<role>`), read by the page itself and not by Callback, and every send lands
in `/sent/<role>`, so a run can prove that nothing was sent.
"""
from __future__ import annotations

import html
import http.server
import json
import threading
import time

E = html.escape

BASE_JS = r"""
const K = {}; const form = () => document.querySelector('form');
const vals = () => { const o = {}; document.querySelectorAll('[data-k]').forEach(e => { const k = e.dataset.k, t = e.dataset.t; let v = '';
  if (t === 'radio') { const r = e.querySelector('input:checked'); v = r ? r.dataset.o : ''; }
  else if (t === 'checks') v = [...e.querySelectorAll('input:checked')].map(r => r.dataset.o).join('|');
  else if (t === 'pills') { const b = e.querySelector('[aria-pressed=true]'); v = b ? b.innerText.trim() : ''; }
  else if (t === 'rs' || t === 'listbox') v = e.dataset.v || '';
  else if (t === 'file') v = e.dataset.v || '';
  else if (e.type === 'checkbox') v = e.checked ? 'on' : '';
  else if (e.tagName === 'SELECT') v = e.selectedIndex > 0 ? e.options[e.selectedIndex].text : '';
  else v = e.value; if (e.closest('[data-if]') && e.closest('[data-if]').hidden) v = ''; o[k] = v; }); return Object.assign({}, K, o); };
let last = ''; const tell = () => { const s = JSON.stringify(vals()); if (s !== last) { last = s; fetch('/truth/' + ROLE, {method: 'POST', body: s}); } };
setInterval(tell, 250);
const follow = () => document.querySelectorAll('[data-if]').forEach(d => { const [k, v] = d.dataset.if.split('='); const on = vals()[k] === v;
  if (on && d.hidden) setTimeout(() => { if (vals()[k] === v) d.hidden = false; }, +d.dataset.wait || 0); if (!on) d.hidden = true; });
setInterval(follow, 100);
// a searchable dropdown: the choices exist only while it is open
document.querySelectorAll('.select__container').forEach(c => { const inp = c.querySelector('input'), ctl = c.querySelector('.select__control'), sv = c.querySelector('.select__value-container');
  const all = JSON.parse(c.dataset.options), late = +c.dataset.late || 0; let menu = null; const id = inp.id;
  const close = () => { if (menu) menu.remove(); menu = null; inp.setAttribute('aria-expanded', 'false'); };
  const draw = (q) => { close(); menu = document.createElement('div'); menu.className = 'select__menu'; menu.id = 'react-select-' + id + '-listbox'; menu.setAttribute('role', 'listbox'); c.append(menu); inp.setAttribute('aria-expanded', 'true');
    const fill = () => { if (!menu) return; const hit = late && !q ? [] : all.filter(o => o.toLowerCase().includes((q || '').toLowerCase()));
      menu.innerHTML = ''; if (!hit.length) menu.innerHTML = '<div class="select__menu-notice">' + (late && !q ? 'Start typing...' : 'No options') + '</div>';
      hit.slice(0, late ? 6 : 999).forEach((o, i) => { const d = document.createElement('div'); d.className = 'select__option'; d.setAttribute('role', 'option'); d.id = 'react-select-' + id + '-option-' + i; d.textContent = o;
        d.addEventListener('mousedown', e => { e.preventDefault(); c.dataset.v = o; let s = sv.querySelector('.select__single-value'); if (!s) { s = document.createElement('div'); s.className = 'select__single-value'; sv.prepend(s); } s.textContent = o; inp.value = ''; close(); }); menu.append(d); }); };
    if (late) { menu.innerHTML = '<div class="select__menu-notice">Loading...</div>'; setTimeout(fill, late); } else fill(); };
  ctl.addEventListener('mousedown', e => { if (e.target !== inp) e.preventDefault(); inp.focus(); menu ? close() : draw(inp.value); }); inp.addEventListener('input', () => draw(inp.value));
  inp.addEventListener('keydown', e => { if (e.key === 'Escape') { close(); inp.value = ''; } }); inp.addEventListener('blur', () => { close(); inp.value = ''; }); });
document.querySelectorAll('[data-t=pills]').forEach(p => p.querySelectorAll('button').forEach(b => b.addEventListener('click', () => { p.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', x === b)); })));
document.querySelectorAll('[data-t=listbox]').forEach(b => { const all = JSON.parse(b.dataset.options); b.addEventListener('click', () => { const old = document.getElementById('wd-pop'); if (old) { old.remove(); return; }
  const m = document.createElement('ul'); m.id = 'wd-pop'; m.setAttribute('role', 'listbox'); all.forEach(o => { const l = document.createElement('li'); l.setAttribute('role', 'option'); l.textContent = o; l.onclick = () => { b.dataset.v = o; b.innerText = o; m.remove(); }; m.append(l); }); b.after(m); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') { const o = document.getElementById('wd-pop'); if (o) o.remove(); } }); });
document.querySelectorAll('[data-t=file]').forEach(w => { const i = w.querySelector('input'); i.addEventListener('change', () => { w.dataset.v = [...i.files].map(f => f.name).join(','); if (w.dataset.swap) { const n = document.createElement('div'); n.className = 'file-upload__filename'; n.textContent = w.dataset.v; i.replaceWith(n); }
  if (w.dataset.parse) setTimeout(() => { for (const [k, v] of Object.entries(JSON.parse(w.dataset.parse))) { const e = document.querySelector(`[data-k=${k}]`); if (e) { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})); } } }, 500); }); });
document.addEventListener('submit', e => { e.preventDefault(); tell(); fetch('/sent/' + ROLE, {method: 'POST', body: JSON.stringify(vals())}).then(() => { document.title = 'Thank you'; document.body.innerHTML = '<main><h1>Thank you for applying!</h1><p>Your application has been received. We will be in touch.</p></main>'; }); });
"""

CSS = """body{font:15px/1.45 system-ui;max-width:680px;margin:20px auto;padding:0 16px}input:not([type=radio]):not([type=checkbox]):not([type=file]),select,textarea{width:100%;box-sizing:border-box;padding:6px}
.f{margin:14px 0}.vh{position:absolute;width:1px;height:1px;opacity:0;overflow:hidden}.select__control{border:1px solid #999;padding:4px;display:flex}.select__value-container{flex:1}.select__control input{border:0;width:60%}
.select__option,[role=option]{padding:4px;border-bottom:1px solid #eee;cursor:pointer}.select__menu,#wd-pop{border:1px solid #999;margin:0;padding:0;list-style:none}[aria-pressed=true]{background:#cde}.trap{position:absolute;left:-9999px}fieldset{border:0;padding:0}"""


def _req(f):
    return ' aria-required="true"' if f.get("req", True) else ""


def _control(f: dict, style: str) -> str:
    """The control itself. f: k, q, t, options, req, value, late, swap, parse."""
    k, t, i = f["k"], f["t"], f"question_{f['k']}"
    ph = f' placeholder="{E(f["ph"])}"' if f.get("ph") else ""
    if t in ("text", "email", "tel", "url", "number", "date"):
        return f'<input type="{t}" id="{i}" name="{k}" data-k="{k}" data-t="text" value="{E(f.get("value", ""))}"{ph}{_req(f)}>'
    if t == "textarea":
        return f'<textarea id="{i}" name="{k}" data-k="{k}" data-t="text" rows="4"{ph}{_req(f)}></textarea>'
    if t == "select":
        return f'<select id="{i}" name="{k}" data-k="{k}"{_req(f)}><option value="">Please select</option>' + "".join(f'<option value="{n}">{E(o)}</option>' for n, o in enumerate(f["options"], 1)) + "</select>"
    if t == "rs":
        return (f'<div class="select__container" data-k="{k}" data-t="rs" data-late="{f.get("late", 0)}" data-options="{E(json.dumps(f["options"]))}"><div class="select__control"><div class="select__value-container">'
                f'<input id="{i}" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="react-select-{i}-listbox" autocomplete="off"{_req(f)}></div><span>v</span></div></div>')
    if t == "listbox":
        return f'<button type="button" id="{i}" aria-haspopup="listbox" data-k="{k}" data-t="listbox" data-options="{E(json.dumps(f["options"]))}" aria-label="{E(f["q"])} Select One{" Required" if f.get("req", True) else ""}">Select One</button>'
    if t in ("radio", "checks"):
        kind = "radio" if t == "radio" else "checkbox"
        items = "".join(f'<label{" class=opt" if style == "plain" else ""}><input type="{kind}" name="{k}" data-o="{E(o)}" value="{n}"{_req(f) if t == "radio" else ""}> {E(o)}</label> ' for n, o in enumerate(f["options"]))
        return f'<div data-k="{k}" data-t="{t}">{items}</div>'
    if t == "pills":
        return f'<div data-k="{k}" data-t="pills">' + "".join(f'<button type="button" aria-pressed="false">{E(o)}</button>' for o in f["options"]) + "</div>"
    if t == "check":
        return f'<input type="checkbox" id="{i}" name="{k}" data-k="{k}"{" checked" if f.get("value") else ""}{_req(f)}>'
    if t == "file":
        a = (' data-swap="1"' if f.get("swap") else "") + (f' data-parse="{E(json.dumps(f["parse"]))}"' if f.get("parse") else "")
        return f'<div data-k="{k}" data-t="file"{a} class="up">{E(f.get("hint", "Attach"))} <input type="file" id="{i}" name="{k}"></div>'
    raise ValueError(t)


def field(f: dict, style: str) -> str:
    star = "<span class=required>*</span>" if f.get("req", True) else ""
    q, i, c, t = E(f["q"]), f"question_{f['k']}", _control(f, style), f["t"]
    cond = f' data-if="{E(f["if"])}" data-wait="{f.get("wait", 0)}" hidden' if f.get("if") else ""
    if f.get("trap"):  # a box no person can see
        how = {"off": ' class="trap"', "clear": ' style="opacity:0;height:30px"', "none": ' style="display:none"'}[f["trap"]]
        return f'<div{how}><label for="{i}">{q}</label>{c}</div>'
    if t == "check":
        return f'<div class="f application-question"{cond}>{c} <label for="{i}">{q}{star}</label></div>' if style != "plain" else f'<div class="f"{cond}><label>{c} {q} {"*" if star else ""}</label></div>'
    if style == "greenhouse":
        if t == "file":
            return f'<div class="f file-upload"{cond}><div class="upload-label label" id="l{i}">{q}{star}</div>{c}</div>'
        if t in ("radio", "checks"):
            return f'<fieldset class="f"{cond}><legend>{q}{star}</legend>{c}</fieldset>'
        return f'<div class="f field-wrapper"{cond}><label for="{i}">{q}{star}</label>{c}</div>'
    if style == "ashby":
        return f'<div class="f ashby-application-form-field-entry"{cond}><label class="ashby-application-form-question-title{" _required" if star else ""}" for="{i}">{q}{star}</label>{c}</div>'
    if style == "lever":
        return f'<li class="f application-question"{cond}><label><div class="application-label">{q}{star}</div></label><div class="application-field">{c}</div></li>'
    if style == "workday":
        return f'<div class="f" data-automation-id="formField-{f["k"]}"{cond}><label for="{i}">{q}{star}</label>{c}</div>'
    # plain: words near the box, nothing that ties them together
    if t in ("text", "email", "tel", "url") and f.get("ph"):
        return f'<div class="f"{cond}>{c}</div>'
    if t in ("radio", "checks", "file"):
        return f'<div class="f"{cond}><p><b>{q}</b> {"*" if star else ""}</p>{c}</div>'
    return f'<div class="f"{cond}><label for="{i}">{q} {"*" if star else ""}</label>{c}</div>'


def _doc(role: str, title: str, body: str, js: str = "") -> str:
    return (f'<!doctype html><html><head><meta charset="utf-8"><title>{E(title)}</title><style>{CSS}</style></head><body>{body}'
            f'<script>const ROLE = {json.dumps(role)};{BASE_JS}{js}</script></body></html>')


def one_page(role: str, r: dict) -> str:
    st = r["style"]
    inner = "".join(field(f, st) for f in r["fields"])
    if st == "lever":
        inner = f"<ul style='list-style:none;padding:0'>{inner}</ul>"
    return _doc(role, r["title"], f'<main><h1>{E(r["title"])}</h1><p>{E(r["company"])}</p><div class="posting">{r.get("text", "")}</div><form novalidate>{inner}<div class="f"><button type="submit">{E(r.get("submit", "Submit application"))}</button></div></form></main>')


def steps_page(role: str, r: dict, workday: bool) -> str:
    """Steps inside one page. Next refuses while a required box is empty, like the real ones, and says which."""
    pages = []
    for n, (name, fs) in enumerate(r["steps"]):
        head = f'<h2>{E(name)}</h2>'
        pages.append(f'<section data-step="{n}" {"hidden" if n else ""}>{head}{"".join(f if isinstance(f, str) else field(f, r["style"]) for f in fs)}</section>')
    names = json.dumps([s[0] for s in r["steps"]])
    bar = '<ol data-automation-id="progressBar" id="bar"></ol>' if workday else '<p id="bar"></p>'
    nxt = '<button type="button" id="next" data-automation-id="pageFooterNextButton">Save and Continue</button>' if workday else '<button type="button" id="next">Next</button>'
    js = r"""
const NAMES = """ + names + r""", WD = """ + ("true" if workday else "false") + r"""; let at = 0; const secs = [...document.querySelectorAll('[data-step]')];
const missing = () => [...secs[at].querySelectorAll('[aria-required=true], [aria-label$=Required]')].filter(e => !e.closest('[hidden]')).filter(e => { const w = e.closest('[data-k]') || e; const k = w.dataset.k; return k && !vals()[k]; }).map(e => ((e.closest('.f') || {}).innerText || '').split('\n')[0]);
const show = () => { secs.forEach((s, i) => s.hidden = i !== at); const bar = document.getElementById('bar'), rev = at === secs.length - 1;
  bar.innerHTML = WD ? NAMES.map((n, i) => `<li ${i === at ? 'data-automation-id="progressBarActiveStep"' : ''}>${n}</li>`).join('') : `Step ${at + 1} of ${NAMES.length}`;
  document.getElementById('next').hidden = rev; document.getElementById('send').hidden = !rev; document.getElementById('err').textContent = ''; if (rev) { Object.assign(K, vals()); const s = document.getElementById('sum'); if (s) s.innerHTML = Object.entries(vals()).map(([k, v]) => `<div>${k}: ${v}</div>`).join(''); } };
document.getElementById('next').addEventListener('click', () => { const m = [...new Set(missing())]; if (m.length) { document.getElementById('err').textContent = 'Errors found. Required: ' + m.join(', '); return; } setTimeout(() => { at++; show(); }, 300); }); show();
"""
    if workday:
        js += r"""
document.querySelectorAll('[data-add]').forEach(b => b.addEventListener('click', () => { const g = b.closest('[role=group]'), kind = b.dataset.add, n = g.querySelectorAll('.row').length + 1, p = kind + '-' + n; const d = document.createElement('div'); d.className = 'row'; d.setAttribute('role', 'group'); d.setAttribute('aria-label', (kind === 'workExperience' ? 'Work Experience ' : 'Education ') + n);
  const t = (s, l) => `<div class="f" data-automation-id="formField-${s}"><label for="${p}--${s}">${l}</label><input type="text" id="${p}--${s}" data-k="${p}__${s}" data-t="text"></div>`; const m = (s, l, mo) => `<div class="f"><span>${l}</span>` + (mo ? `<input type="text" style="width:60px" aria-label="Month" id="${p}--${s}-dateSectionMonth-input" data-k="${p}__${s}M" data-t="text">` : '') + `<input type="text" style="width:80px" aria-label="Year" id="${p}--${s}-dateSectionYear-input" data-k="${p}__${s}Y" data-t="text"></div>`;
  d.innerHTML = kind === 'workExperience' ? `<h4>Work Experience ${n}</h4>` + t('jobTitle', 'Job Title') + t('companyName', 'Company') + t('location', 'Location') + `<div class="f"><input type="checkbox" id="${p}--currentlyWorkHere" data-k="${p}__current"> <label for="${p}--currentlyWorkHere">I currently work here</label></div>` + m('startDate', 'From', 1) + m('endDate', 'To', 1) + `<div class="f"><label for="${p}--roleDescription">Role Description</label><textarea id="${p}--roleDescription" data-k="${p}__desc" data-t="text"></textarea></div>`
    : `<h4>Education ${n}</h4>` + t('schoolName', 'School or University') + t('fieldOfStudy', 'Field of Study') + m('firstYearAttended', 'From') + m('lastYearAttended', 'To'); b.before(d); }));
"""
    return _doc(role, r["title"], f'<main><h1>{E(r["title"])}</h1>{bar}<div id="err" role="alert" {"data-automation-id=errorMessage" if workday else ""}></div><form novalidate>{"".join(pages)}{nxt}<button type="submit" id="send" hidden>Submit</button></form></main>', js)


REPEAT = ('<div role="group"><h3>Work Experience</h3><button type="button" data-add="workExperience">Add</button></div>'
          '<div role="group"><h3>Education</h3><button type="button" data-add="education">Add</button></div>')

BOT = """<!doctype html><title>Just a moment...</title><body><h1>jobs.example.org</h1><p>Verify you are human by completing the action below.</p><div class="cf-turnstile" data-sitekey="0x0" style="width:300px;height:65px;border:1px solid"></div>"""
CLOSED = """<!doctype html><title>Careers</title><body><h1>%s</h1><p>This job is no longer accepting applications. See our other openings.</p><form><input type="search" aria-label="Search jobs"></form>"""


class Site:
    """Serves the roles; keeps what each page said it holds, and everything that was sent."""

    def __init__(self, roles: dict[str, dict]):
        self.roles, self.truth, self.sent, self.seen = roles, {}, [], []
        site = self

        class H(http.server.BaseHTTPRequestHandler):
            def _go(self, code, body, ctype="text/html; charset=utf-8"):
                b = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                p = self.path.split("?")[0].strip("/").split("/")
                r = site.roles.get(p[-1])
                site.seen.append((time.time(), self.path))
                if not r or r["style"] == "gone":
                    return self._go(404, "<h1>Page not found</h1>")
                if r["style"] == "frame" and p[0] != "inner":
                    return self._go(200, f'<!doctype html><title>{E(r["title"])}</title><h1>{E(r["company"])} careers</h1><p>Join us.</p><iframe style="width:100%;height:1500px;border:0" src="http://localhost:{site.port}/inner/{p[-1]}"></iframe>')
                self._go(200, page_for(p[-1], r))

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                kind, _, role = self.path.strip("/").partition("/")
                data = json.loads(self.rfile.read(n) or b"{}")
                if kind == "truth":
                    site.truth[role] = data
                else:
                    site.sent.append({"role": role, "at": time.time(), "data": data})
                self._go(200, "{}", "application/json")

            def log_message(self, *a):
                pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def url(self, role: str) -> str:
        return f"http://127.0.0.1:{self.port}/jobs/{role}"

    def stop(self):
        self.srv.shutdown()


def page_for(role: str, r: dict) -> str:
    if r["style"] == "bot":
        return BOT
    if r["style"] == "closed":
        return CLOSED % E(r["title"])
    if r.get("steps"):
        return steps_page(role, r, r["style"] == "workday")
    return one_page(role, {**r, "style": "greenhouse" if r["style"] == "frame" else r["style"]})
