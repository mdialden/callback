#!/usr/bin/env python3
"""ATS check for a resume (playbook 04). Stdlib only. P3 finishes the PDF side; structure
checks on HTML work now.

Usage:
  python3 scripts/ats_check.py resume.html [--template] [--min 85] [--json]
  python3 scripts/ats_check.py resume.html --keywords "forklift,rf scanner,inventory"
  python3 scripts/ats_check.py resume.pdf --expect "Name,Employer A,Jan 2024"   (needs pdftotext)

Part 1 structure (0-100): text 15, sections 20, contact 15, layout 20, images 10, fonts 10,
charset 5, hidden 5. Critical: no text, no email in body, layout tables or columns.
Part 2 parse test: text from the final PDF must contain each --expect item, in order.
Part 3 keyword coverage: each --keywords term is covered or missing. Report only: never add
a keyword the record cannot back.
--template accepts {{email}} and {{phone}} placeholders, for checking templates/resume.html.
Exit 0 when the score >= --min and there is no critical issue (and parts 2-3 pass if asked).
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


def parse_test(pdf: Path, expect: list[str]) -> dict:
    if not shutil.which("pdftotext"):
        return {"ok": None, "note": "pdftotext not installed; read the PDF back by hand (playbook 04 part 2)"}
    out = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout
    flat = " ".join(out.split()).lower()
    pos, missing, order_ok = 0, [], True
    for item in expect:
        i = flat.find(item.lower())
        if i < 0:
            missing.append(item)
        elif i < pos:
            order_ok = False
        else:
            pos = i
    return {"ok": not missing and order_ok, "missing": missing, "in_order": order_ok, "chars": len(flat)}


def coverage(text: str, keywords: list[str]) -> dict:
    t = " " + " ".join(text.lower().split()) + " "
    covered = [k for k in keywords if re.search(r"(?<![a-z0-9])" + re.escape(k.lower()) + r"(?![a-z0-9])", t)]
    missing = [k for k in keywords if k not in covered]
    pct = round(100 * len(covered) / len(keywords)) if keywords else None
    return {"covered": covered, "missing": missing, "percent": pct,
            "note": "Close a gap only by rephrasing a true fact from the record; never add a keyword the record cannot back."}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--template", action="store_true")
    ap.add_argument("--min", type=int, default=85)
    ap.add_argument("--keywords", default="")
    ap.add_argument("--expect", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    p = Path(a.file)
    res: dict = {"file": str(p)}
    ok = True
    if p.suffix.lower() == ".pdf":
        res["parse"] = parse_test(p, [x.strip() for x in a.expect.split(",") if x.strip()])
        ok = res["parse"]["ok"] is not False
        text = ""
        if shutil.which("pdftotext"):
            text = subprocess.run(["pdftotext", str(p), "-"], capture_output=True, text=True).stdout
    else:
        src = p.read_text(encoding="utf-8")
        res["structure"] = check_structure(src, a.template)
        ok = res["structure"]["score"] >= a.min and not res["structure"]["critical"]
        text = visible_text(src)
    if a.keywords:
        res["keywords"] = coverage(text, [k.strip() for k in a.keywords.split(",") if k.strip()])
    res["pass"] = ok
    if a.json:
        print(json.dumps(res, indent=2))
    else:
        s = res.get("structure")
        if s:
            print(f"structure: {s['score']}/100  critical: {s['critical'] or 'none'}")
            for i in s["issues"]:
                print(f"  - {i}")
        if "parse" in res:
            print(f"parse test: {res['parse']}")
        if "keywords" in res:
            k = res["keywords"]
            print(f"keywords: {k['percent']}% covered; missing: {', '.join(k['missing']) or 'none'}")
        print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
