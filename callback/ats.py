"""ATS gate for resumes (playbook 04). Stdlib only; pdftotext is used for the PDF read-back when present.

Part 1 structure (0-100): text 15, sections 20, contact 15, layout 20, images 10, fonts 10, charset 5, hidden 5.
Critical: no text, no email in the body, layout tables or columns.
Part 2 parse test: the PDF's text must contain each expected item in order, fit the page limit, and not be garbled.
Part 3 keyword coverage: report only. Never add a keyword the record cannot back.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

WEIGHTS = {"text": 15, "sections": 20, "contact": 15, "layout": 20, "images": 10, "fonts": 10, "charset": 5, "hidden": 5}
SAFE_FONTS = {"arial", "helvetica", "helvetica neue", "liberation sans", "dejavu sans", "calibri", "carlito", "cambria",
              "segoe ui", "tahoma", "verdana", "trebuchet ms", "times new roman", "times", "georgia", "garamond",
              "book antiqua", "palatino", "palatino linotype", "lato", "roboto", "open sans", "noto sans", "source sans pro",
              "pt sans", "noto sans arabic", "noto sans cjk sc", "noto sans jp", "noto sans kr"}
GENERIC = {"sans-serif", "serif", "monospace", "system-ui", "inherit", "initial", "unset"}
SECTIONS = {
    "experience": r"experience|work history|employment|professional experience",
    "education": r"education|training",
    "skills": r"skills|competencies|tools",
    "summary": r"summary|profile|objective",
}
EMAIL = re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", re.I)
PHONE = re.compile(r"\+?\(?\d[\d\s().-]{6,23}\d")


def visible_text(src: str) -> str:
    body = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", src)
    body = re.sub(r"(?s)<!--.*?-->", " ", body)
    body = re.sub(r"(?s)<[^>]+>", " ", body)
    return " ".join(html.unescape(body).split())


def check_structure(src: str, template: bool) -> dict:
    issues, critical = [], []
    score = 0
    text = visible_text(src)
    if len(text) >= 300:
        score += WEIGHTS["text"]
    else:
        critical.append(f"too little text ({len(text)} chars); likely image-only")

    heads = [visible_text(h) for h in re.findall(r"(?is)<h[1-6][^>]*>(.*?)</h[1-6]>", src)]
    found = {k for k, rx in SECTIONS.items() if any(re.search(rx, h, re.I) for h in heads)}
    need = {"experience", "education", "skills"}
    got = len(found & need) + (1 if "summary" in found else 0)
    score += round(WEIGHTS["sections"] * min(got, 4) / 4)
    for k in sorted(need - found):
        issues.append(f"missing standard heading: {k}")

    body_only = re.sub(r"(?is)<(header|footer)\b.*?</\1>", " ", src)
    body_text = visible_text(body_only)
    has_email = bool(EMAIL.search(body_text)) or (template and "{{email}}" in body_text)
    has_phone = any(len(re.sub(r"\D", "", m)) >= 9 for m in PHONE.findall(body_text)) or (template and "{{phone}}" in body_text)
    if has_email:
        score += 10
    else:
        critical.append("no email in the body")
    if has_phone:
        score += 5
    else:
        issues.append("no phone in the body")
    if re.search(r"(?is)<(header|footer)\b", src):
        issues.append("header or footer element: keep key facts in the body")

    layout_bad = []
    if re.search(r"(?i)<table\b", src):
        layout_bad.append("table")
    if re.search(r"(?i)column-count|columns\s*:|grid-template-columns|float\s*:\s*(left|right)|display\s*:\s*(grid|flex)", src):
        layout_bad.append("multi-column CSS")
    if re.search(r"(?i)position\s*:\s*absolute", src):
        layout_bad.append("absolute positioning (text box)")
    if layout_bad:
        critical.append("layout: " + ", ".join(layout_bad))
    else:
        score += WEIGHTS["layout"]

    if re.search(r"(?i)<(img|svg|canvas)\b|background-image", src):
        issues.append("image or graphic present: no words inside images")
    else:
        score += WEIGHTS["images"]

    fams = []
    for decl in re.findall(r"(?i)font-family\s*:\s*([^;}\"]+(?:\"[^\"]*\"[^;}]*)*)", src):
        for f in decl.split(","):
            f = f.strip().strip("'\"").lower()
            if f and f not in GENERIC:
                fams.append(f)
    bad_fonts = sorted({f for f in fams if f not in SAFE_FONTS})
    if bad_fonts:
        issues.append("non-standard fonts: " + ", ".join(bad_fonts))
    else:
        score += WEIGHTS["fonts"]

    if re.search(r"(?i)<meta[^>]+charset\s*=\s*\"?utf-8", src):
        score += WEIGHTS["charset"]
    else:
        issues.append("declare <meta charset=\"utf-8\">")

    if re.search(r"(?i)display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*[0-5](\.\d+)?(px|pt)\b|color\s*:\s*(#fff\b|#ffffff\b|white\b)", src):
        issues.append("hidden or tiny or white text")
    else:
        score += WEIGHTS["hidden"]

    dates = re.findall(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{4}\b|\{\{Mon YYYY", src)
    if not dates and not template:
        issues.append("no parseable dates found (use Mon YYYY)")
    return {"score": score, "critical": critical, "issues": issues}


def coverage(text: str, keywords: list[str]) -> dict:
    t = " " + " ".join(text.lower().split()) + " "
    covered = [k for k in keywords if re.search(r"(?<![a-z0-9])" + re.escape(k.lower()) + r"(?![a-z0-9])", t)]
    missing = [k for k in keywords if k not in covered]
    pct = round(100 * len(covered) / len(keywords)) if keywords else None
    return {"covered": covered, "missing": missing, "percent": pct,
            "note": "Close a gap only by rephrasing a true fact from the record; never add a keyword the record cannot back."}




def pdf_text(pdf: Path) -> str | None:
    if not shutil.which("pdftotext"):
        return None
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout


def pdf_pages(pdf: Path) -> int | None:
    if shutil.which("pdfinfo"):
        out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
        m = re.search(r"^Pages:\s+(\d+)", out, re.M)
        if m:
            return int(m.group(1))
    try:
        raw = Path(pdf).read_bytes()
        n = len(re.findall(rb"/Type\s*/Page(?!s)", raw))
        return n or None
    except OSError:
        return None


def garbled(text: str) -> bool:
    if not text.strip():
        return True
    bad = sum(1 for ch in text if ch == "\ufffd" or (ord(ch) < 32 and ch not in "\n\r\t\f"))
    return bad / max(1, len(text)) > 0.01


def gate(html_path: Path | None = None, pdf_path: Path | None = None, expect: list[str] | None = None,
         keywords: list[str] | None = None, min_score: int = 85, max_pages: int = 1, template: bool = False) -> dict:
    """Run all three parts. pass = structure >= min with no critical issue, and the PDF read-back passes when a PDF exists."""
    res: dict = {"pass": True}
    text = ""
    if html_path:
        src = Path(html_path).read_text(encoding="utf-8")
        res["structure"] = check_structure(src, template)
        if res["structure"]["score"] < min_score or res["structure"]["critical"]:
            res["pass"] = False
        text = visible_text(src)
    if pdf_path and Path(pdf_path).is_file():
        pt = pdf_text(Path(pdf_path))
        pages = pdf_pages(Path(pdf_path))
        p = {"pages": pages, "max_pages": max_pages}
        if pt is None:
            p.update(ok=None, note="pdftotext not installed; open the PDF and check the text by hand")
        else:
            flat = " ".join(pt.split()).lower()
            pos, missing, order_ok = 0, [], True
            for item in expect or []:
                it = " ".join(item.lower().split())
                i = flat.find(it, pos)
                if i >= 0:
                    pos = i + len(it)
                elif flat.find(it) >= 0:
                    order_ok = False
                else:
                    missing.append(item)
            p.update(missing=missing, in_order=order_ok, garbled=garbled(pt), chars=len(flat))
            p["ok"] = not missing and order_ok and not p["garbled"] and (pages is None or pages <= max_pages)
            text = pt
        res["parse"] = p
        if p.get("ok") is False:
            res["pass"] = False
    if keywords:
        res["keywords"] = coverage(text, keywords)
    return res


def report(res: dict) -> str:
    lines = []
    s = res.get("structure")
    if s:
        lines.append(f"Structure: {s['score']}/100. Critical issues: {', '.join(s['critical']) or 'none'}")
        lines += [f"  - {i}" for i in s["issues"]]
    p = res.get("parse")
    if p:
        if p.get("ok") is None:
            lines.append(f"PDF read-back: skipped ({p.get('note')})")
        else:
            lines.append(f"PDF read-back: {'pass' if p['ok'] else 'FAIL'} ({p.get('pages')} page(s); missing: {', '.join(p['missing']) or 'none'}; "
                         f"in order: {'yes' if p['in_order'] else 'no'}; garbled: {'yes' if p['garbled'] else 'no'})")
    k = res.get("keywords")
    if k:
        lines.append(f"Keywords: {k['percent']}% of must-haves covered. Missing, not added: {', '.join(k['missing']) or 'none'}")
    lines.append("ATS gate: PASS" if res["pass"] else "ATS gate: FAIL")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--template", action="store_true")
    ap.add_argument("--min", type=int, default=85)
    ap.add_argument("--pdf", default="")
    ap.add_argument("--keywords", default="")
    ap.add_argument("--expect", default="")
    ap.add_argument("--max-pages", type=int, default=1)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    f = Path(a.file)
    html_p = f if f.suffix.lower() in (".html", ".htm") else None
    pdf_p = Path(a.pdf) if a.pdf else (f if f.suffix.lower() == ".pdf" else None)
    res = gate(html_p, pdf_p, [x.strip() for x in a.expect.split(",") if x.strip()],
               [k.strip() for k in a.keywords.split(",") if k.strip()], a.min, a.max_pages, a.template)
    print(json.dumps(res, indent=2) if a.json else report(res))
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
