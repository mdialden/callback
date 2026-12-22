"""Documents: templates, wording rules, one-page fit, ATS gate, PDF read-back, keywords, claims table, proof page."""
import builtins
import shutil
from pathlib import Path

import pytest

from callback import ats, build
from callback.profile import load

ROOT = Path(__file__).resolve().parents[2]
CAN_PDF = bool(build.pdf_engine()) and bool(shutil.which("pdftotext"))

WAREHOUSE_JOB = {"id": "2", "company": "Acme Logistics", "title": "Warehouse Shift Lead",
                 "description": "Lead a night shift team. Must have: forklift and reach truck certification, WMS "
                                "experience, RF scanner, First Aid. Nice to have: CDL, HACCP."}
LAB_JOB = {"id": "3", "company": "City Lab", "title": "Laboratory Assistant",
           "description": "Requirements: phlebotomy, venipuncture, specimen accessioning, ECG, CPR certification, LIS, Epic EMR."}


def persona(tmp_path, name, extra_record=""):
    d = tmp_path / name
    shutil.copytree(ROOT / "examples" / f"demo-persona-{name}", d)
    if extra_record:
        with open(d / "record.md", "a", encoding="utf-8") as f:
            f.write(extra_record)
    return load(d)


# ---------------------------------------------------------------- renderer

def test_render_tags():
    tpl = "{{a}}|{{{a}}}|{{#xs}}[{{.}}]{{/xs}}|{{#flag}}yes{{/flag}}{{^flag}}no{{/flag}}|{{#o}}{{k}}{{/o}}|{{^xs}}empty{{/xs}}"
    out = build.render(tpl, {"a": "<b>", "xs": ["1", "2"], "flag": False, "o": {"k": "v"}})
    assert out == "&lt;b&gt;|<b>|[1][2]|no|v|"
    nested = build.render("{{#jobs}}{{title}}:{{#bullets}}-{{.}}{{/bullets}};{{/jobs}}",
                          {"jobs": [{"title": "A", "bullets": ["x", "y"]}, {"title": "B", "bullets": []}]})
    assert nested == "A:-x-y;B:;"
    with pytest.raises(ValueError):
        build.render("{{#open}}never closed", {"open": True})


# ---------------------------------------------------------------- wording rules

@pytest.mark.parametrize("skill,full", [
    ("WMS", "Warehouse Management System (WMS)"),
    ("warehouse management system", "Warehouse Management System (WMS)"),
    ("RF scanner", "Radio Frequency (RF) scanner"),
    ("CPR Level C", "Cardiopulmonary Resuscitation (CPR) Level C"),
    ("Google Analytics 4", "Google Analytics 4 (GA4)"),
    ("HubSpot", "HubSpot"),
    ("counterbalance forklift", "Counterbalance forklift"),
    ("Salesforce (sync admin)", "Salesforce (sync admin)"),
])
def test_spell_out(skill, full):
    assert build.spell_out(skill)[0] == full


def test_headline_is_a_held_title_and_short(tmp_path):
    prof = persona(tmp_path, "warehouse")
    h, warn = build.headline_for(prof.record, WAREHOUSE_JOB["description"], "Warehouse Shift Lead", ["reach truck", "RF scanner"])
    assert h.startswith("Warehouse Team Leader") and len(h) <= 64 and not warn
    h2, _ = build.headline_for(prof.record, "picking packing", "Warehouse Operative")
    assert h2 == "Warehouse Operative"
    prof.record.titles_held = ["Senior Coordinator of Regional Distribution Centre Safety and Training Programs, Nights"]
    h3, _ = build.headline_for(prof.record, "", "")
    assert h3 == prof.record.field_plain
    prof.record.titles_held, prof.record.field_plain = [], ""
    h4, warn4 = build.headline_for(prof.record, "", "")
    assert h4 == "" and warn4


def test_plan_certs_row_and_first(tmp_path):
    prof = persona(tmp_path, "warehouse")
    plan = build.plan_resume(prof, WAREHOUSE_JOB["description"], job_title=WAREHOUSE_JOB["title"])
    assert plan["certs_first"] and "Counterbalance forklift (Training Provider, expires May 2027)" in plan["certs_row"]
    assert "Warehouse Management System (WMS)" in plan["skills_row"]  # from "Equipment and systems" in the record
    assert "fictional" not in plan["certs_row"]


# ---------------------------------------------------------------- templates

def test_every_template_scores_95_or_more():
    rows = build.check_templates(95)
    assert rows and all(r["pass"] for r in rows), [r for r in rows if not r["pass"]]
    assert {r["template"] for r in rows} >= {"resume/classic", "resume/modern", "resume/compact", "proof-of-work"}


def test_hand_fill_template_passes():
    s = ats.check_structure((ROOT / "templates" / "resume.html").read_text(), template=True)
    assert s["score"] >= 95 and not s["critical"]


def test_cli_templates_flag(capsys):
    assert ats.main(["--templates"]) == 0


# ---------------------------------------------------------------- structure rules

BASE = ("<html><head><meta charset='utf-8'><style>body{font-family: Arial}</style></head><body>"
        "<h1>Ana Diaz</h1><p>ana@example.com | +1 604 555 0100</p><h2>Summary</h2><p>" + "Reliable worker. " * 30 +
        "</p><h2>Experience</h2><h3>Cook, Diner</h3><p>Jan 2020 – Present</p><h2>Education</h2><p>School</p>"
        "<h2>Skills</h2><p>Cooking</p></body></html>")


def test_structure_clean_scores_100():
    s = ats.check_structure(BASE)
    assert s["score"] == 100 and s["grade"] == "A" and not s["critical"]


@pytest.mark.parametrize("change,cid,critical", [
    (("<h2>Skills</h2>", "<table><tr><td>x</td></tr></table><h2>Skills</h2>"), "layout-tables", True),
    (("body{font-family: Arial}", "body{font-family: Arial; column-count: 2}"), "multi-column", False),
    (("body{font-family: Arial}", "body{font-family: 'Fancy Script'}"), "fonts", False),
    (("<p>Cooking</p>", "<p style='color:#fff'>python</p>"), "hidden-text", False),
    (("<p>ana@example.com | +1 604 555 0100</p>", "<header><p>ana@example.com</p></header>"), "email-in-header-footer", True),
    (("<h2>Education</h2><p>School</p><h2>Skills</h2><p>Cooking</p>", ""), "section-headings", True),
    (("<meta charset='utf-8'>", ""), "charset", False),
])
def test_structure_rules(change, cid, critical):
    s = ats.check_structure(BASE.replace(*change))
    hit = [c for c in s["checks"] if c["id"] == cid]
    assert hit, s
    assert (hit[0]["severity"] == "critical") == critical
    assert s["score"] < 100


def test_accented_headings_and_job_lines():
    fr = BASE.replace("Experience</h2>", "Expérience</h2>").replace("Education</h2>", "Formation</h2>").replace("Skills</h2>", "Compétences</h2>")
    assert ats.check_structure(fr)["score"] == 100
    # a job line in <h3> mentioning "Education" must not stand in for a missing Education heading
    no_edu = BASE.replace("<h2>Education</h2><p>School</p>", "<h3>Clerk, Ministry of Education</h3>")
    assert any(c["id"] == "section-headings" for c in ats.check_structure(no_edu)["checks"])


def test_image_only_is_critical():
    src = "<html><head><meta charset='utf-8'></head><body><img src='cv.png'><p>a@example.com</p></body></html>"
    assert any(c["id"] == "images-text-baked" for c in ats.check_structure(src)["checks"])


# ---------------------------------------------------------------- keywords

def test_keyword_split_and_forms():
    posting = "Must have: WMS, forklift, Looker Studio and HACCP. Nice: RF scanner. CDL preferred."
    resume = "Warehouse Management System (WMS); Counterbalance forklift"
    record = "RF scanner used daily. Looker Studio dashboards."
    k = ats.keyword_report(posting, resume, record)
    assert "WMS" in k["covered"] and "forklift" in k["covered"]
    assert set(k["surface"]) == {"Looker Studio", "RF scanner"}
    assert {"HACCP", "CDL"} <= set(k["never_add"])
    assert "Looker" not in k["terms"] and "RF" not in k["terms"]  # counted once, inside the longer term
    assert "HACCP" in k["missing_must_haves"] and k["percent"] == round(100 * 2 / len(k["terms"]))


def test_acronyms_and_case():
    terms, _ = ats.posting_terms("Experience with PLC and SCADA. Located in BC, USA. We say ai a lot.")
    assert "PLC" in terms and "SCADA" in terms and "BC" not in terms and "USA" not in terms
    assert not ats.has_term("AI", "we said ai")
    assert ats.has_term("Electrocardiogram", "ECG")


# ---------------------------------------------------------------- PDF read-back

TEXT = ("Ana Diaz\n+1 (604) 555-0100 | ana@example.com\nSUMMARY\n" + "Reliable. " * 40 +
        "\nEXPERIENCE\nCook, Diner\nVancouver | Jan 2020 – Present\nEDUCATION\nSchool\nSKILLS\nCooking\n")


def test_readback_pass_and_failures():
    ok = ats.readback(TEXT, ["Ana Diaz", "604-555-0100", "ana@example.com"], [{"title": "Cook", "employer": "Diner", "start": "Jan 2020"}],
                      ["Summary", "Experience", "Education", "Skills"], pages=1)
    assert ok["ok"], ok
    bad = ats.readback(TEXT, ["ana@example.com", "Ana Diaz"], [{"title": "Chef", "employer": "Hotel", "start": "Jan 2020"}],
                       ["Skills", "Experience"], pages=2)
    msgs = " ".join(bad["problems"])
    assert not bad["ok"] and "out of order: Ana Diaz" in msgs and "employer missing: Hotel" in msgs
    assert "heading out of order" in msgs and "2 pages" in msgs
    said = TEXT.replace("Reliable. ", "Tools and skills: till, education. ", 1)  # the same words in the summary are not the headings
    assert ats.readback(said, [], [], ["Summary", "Experience", "Education", "Skills"])["ok"]
    merged = ats.readback(TEXT + " Coordinatedloadingbayschedulesacrossshifts", pages=1)
    assert any("merged" in p for p in merged["problems"])
    assert ats.readback(TEXT.replace("Diaz", "Diaz ﬁne"), ["Ana Diaz fine"])["warnings"]


def test_no_pdf_reader_is_reported(tmp_path, monkeypatch):
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(b"%PDF-1.4\n/Type /Page\n" + b"0" * 2000)
    monkeypatch.setattr(ats.shutil, "which", lambda _: None)
    real_import = builtins.__import__

    def no_pypdf(name, *a, **k):
        if name == "pypdf":
            raise ImportError(name)
        return real_import(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_pypdf)
    text, hint = ats.extract_pdf_text(pdf)
    assert text is None and "poppler" in hint and "callback repair" in hint
    res = ats.gate(None, pdf, ["x"])
    assert res["parse"]["ok"] is None and res["pass"]


def test_report_respects_guidance():
    s = ats.check_structure(BASE.replace("body{font-family: Arial}", "body{font-family: 'Fancy Script'}"))
    r = {"pass": True, "structure": s, "keywords": ats.keyword_report("Must have CDL.", "", "")}
    step = ats.report(r, "step_by_step")
    terse = ats.report(r, "just_do_it")
    assert "What to do" in step and "What to do" not in terse and "never add: CDL" in terse


# ---------------------------------------------------------------- fit to one page

def long_profile(tmp_path):
    d = tmp_path / "long"
    d.mkdir()
    shutil.copy(ROOT / "examples" / "demo-persona-warehouse" / "answers.yaml", d / "answers.yaml")
    lines = ["# Record: Sam Long", "", "SYNTHETIC", "", "## Headline", "- Titles held: Shift Supervisor, Forklift Operator",
             "- Field in plain words: Warehouse supervision", "", "## Summary (their words)",
             '"I keep warehouses safe and on time across many sites and shifts."', "", "## Experience"]
    for i in range(7):
        lines += [f"### Depot {i} (fictional), Leeds", f"- Title: {'Shift Supervisor' if i < 3 else 'Forklift Operator'}",
                  f"- Dates: 01/{2024 - 3 * i} to 12/{2026 - 3 * i}", "- Duties:"]
        lines += [f"  - Coordinated loading bay {i} schedules with carriers and drivers across every shift pattern, item {k} (verified)" for k in range(6)]
    lines += ["", "## Education", "### Leeds College (fictional), Leeds", "- Credential: Certificate", "- Dates: 09/2000 to 06/2001"]
    (d / "record.md").write_text("\n".join(lines) + "\n")
    return load(d)


def test_estimate_shrinks_with_each_step(tmp_path):
    prof = long_profile(tmp_path)
    plan = build.plan_resume(prof, "loading bay")
    est = [build.estimate_pages(build.tightened(plan, lv)[0], "classic", lv) for lv in range(len(build.TIGHTEN))]
    assert est[0] > 1 and est[-1] < est[0] and est == sorted(est, reverse=True)
    p3, css = build.tightened(plan, 3)
    assert all(len(j["bullets"]) <= 2 for j in p3["jobs"][2:]) and len(p3["jobs"]) == 7 and "font-size:10pt" in css


def test_fit_without_pdf_maker_uses_estimate(tmp_path, monkeypatch):
    monkeypatch.setenv("CALLBACK_PDF_ENGINE", "none")
    prof = long_profile(tmp_path)
    plan = build.plan_resume(prof, "loading bay")
    fit = build.fit_resume(prof, plan, tmp_path, "classic", 1, True)
    assert not fit["pdf_ok"] and fit["estimated_pages"] <= 1 and fit["level"] > 0 and "No PDF maker" in fit["note"]
    assert (tmp_path / "resume.html").is_file()


@pytest.mark.skipif(not CAN_PDF, reason="needs a PDF maker and pdftotext")
def test_fit_real_pdf_to_one_page(tmp_path):
    prof = long_profile(tmp_path)
    r = build.tailor(prof, {"id": "9", "company": "X", "title": "Shift Supervisor", "description": "forklift, loading bay"},
                     tmp_path / "p", style="classic")
    assert r["pages"] == 1 and "base" not in r["fit"][-1] and r["ats_pass"], r


@pytest.mark.skipif(not build.pdf_engine(), reason="needs a PDF maker")
@pytest.mark.parametrize("style", ["classic", "modern", "compact"])
def test_the_pdf_reads_back_without_poppler(tmp_path, monkeypatch, style):
    """Seen in a real session: wide letter spacing made "E X P E R I E N C E" for Callback's own reader, and every resume failed its check."""
    pytest.importorskip("pypdf")
    real = ats.shutil.which
    monkeypatch.setattr(ats.shutil, "which", lambda n, *a, **k: None if n in ("pdftotext", "pdfinfo") else real(n, *a, **k))
    for who in ("warehouse", "marketing"):
        r = build.tailor(persona(tmp_path / who, who), WAREHOUSE_JOB, tmp_path / who / "p", style=style)
        assert "heading missing" not in (tmp_path / who / "p" / "ats.txt").read_text(), r


def test_headings_are_not_spaced_out():
    import re
    for p in [*(ROOT / "templates").glob("*.html"), *(ROOT / "templates" / "resume").glob("*.html")]:
        for wide in re.findall(r"text-transform: uppercase; letter-spacing: ([\d.]+)pt", p.read_text()):
            assert float(wide) <= 0.8, f"{p.name}: the PDF reader that the installer brings reads this as single letters"


# ---------------------------------------------------------------- tailor, claims, cover

def test_tailor_warehouse_pack(tmp_path, monkeypatch):
    monkeypatch.setenv("CALLBACK_PDF_ENGINE", "none")
    prof = persona(tmp_path, "warehouse")
    r = build.tailor(prof, WAREHOUSE_JOB, tmp_path / "p")
    d = tmp_path / "p"
    assert r["claims_errors"] == 0 and r["ats_score"] >= 95 and len(r["headline"]) <= 64
    html = (d / "resume.html").read_text()
    assert "size: A4" in html and "Tom Wren" in html and html.index("Certifications and Licences") < html.index("Experience</h2>")
    claims_md = (d / "claims.md").read_text()
    for section in ("| headline |", "| experience |", "| certifications |", "| skills |", "| languages |", "| education |"):
        assert section in claims_md
    assert (d / "cover.txt").read_text().startswith("Dear ")
    kw = r["keywords"]
    assert "CDL" in kw["never_add"] and "WMS" in kw["covered"]
    assert "Not in your record, never add" in (d / "ats.txt").read_text()


def test_claims_row_flags_unsourced_line(tmp_path):
    prof = persona(tmp_path, "marketing")
    plan = build.plan_resume(prof, "")
    plan["jobs"][0]["bullets"].append("Managed a 2 million dollar paid media budget across five countries.")
    rows = build.claims_rows(prof, plan)
    assert any(r["verdict"] != "ok" and "paid media" in r["line"] for r in rows)
    assert all(r["verdict"] == "ok" for r in rows if "paid media" not in r["line"])


def test_cover_letter_html_and_lab_school_claim(tmp_path, monkeypatch):
    monkeypatch.setenv("CALLBACK_PDF_ENGINE", "none")
    prof = persona(tmp_path, "lab")
    r = build.tailor(prof, LAB_JOB, tmp_path / "p", style="modern")
    assert r["claims_errors"] == 0, (tmp_path / "p" / "claims.md").read_text()
    cover = (tmp_path / "p" / "cover.html").read_text()
    assert "Re: Laboratory Assistant" in cover and "Cardiopulmonary Resuscitation (CPR)" in cover and "Arial" in cover
    assert r["paper"] == "letter"  # Canada


def test_paper_size(tmp_path):
    assert build.paper_for(persona(tmp_path, "marketing")) == "letter"
    assert build.paper_for(persona(tmp_path, "warehouse")) == "A4"
    from callback.profile import Profile
    for cc, paper in (("US", "letter"), ("GB", "A4")):  # no address yet: the country they want to work in
        p = Profile.__new__(Profile)
        p.answers, p.search = {"places": {"countries": [cc]}}, {}
        assert build.paper_for(p) == paper
        p.answers, p.search = {"places": {"countries": cc}, "identity": {"addresses": [{"label": None, "country": None}]}}, {}
        assert build.paper_for(p) == paper  # an AI wrote one word instead of a list, and the address is still empty
    p.answers = {"places": {"countries": ["U.S."]}}
    assert build.paper_for(p) == "letter"


@pytest.mark.skipif(not CAN_PDF, reason="needs a PDF maker and pdftotext")
@pytest.mark.parametrize("style", build.STYLES)
def test_every_style_real_pdf(tmp_path, style):
    prof = persona(tmp_path, "warehouse")
    r = build.tailor(prof, WAREHOUSE_JOB, tmp_path / style, style=style)
    assert r["ready"] and r["pages"] == 1 and r["ats_score"] >= 95, r
    assert (tmp_path / style / "Tom-Wren-Resume-Acme-Logistics.pdf").is_file()


# ---------------------------------------------------------------- proof of work

PROOF = """
## Proof of work
| Item | What it shows | Link or file | Cleared for sharing |
|---|---|---|---|
| Site safety board photo | No lost-time injuries on his shift in 2025 | proof/safety-board.jpg | yes |
| Private appraisal | Internal review | proof/appraisal.pdf | no |
"""


def test_proof_page(tmp_path, monkeypatch):
    monkeypatch.setenv("CALLBACK_PDF_ENGINE", "none")
    prof = persona(tmp_path, "warehouse", PROOF)
    r = build.proof_page(prof, tmp_path / "proof")
    html = Path(r["html"]).read_text()
    assert r["items"] == 1 and r["score"] >= 95
    assert "Site safety board photo" in html and "Private appraisal" not in html and "Work I Can Show" in html
    empty = build.proof_page(persona(tmp_path, "lab"), tmp_path / "proof2")
    assert empty["items"] == 0 and "Proof of work table" in empty["note"]
