# 04 Tailor (/tailor)

## Goal
A one-page resume (two pages only where the field or country expects a CV) and a short cover letter for one role, built only from the record, that pass the claims check and the ATS check before they are offered for an application.

## Inputs
- `record.md`, `facts.yaml`, `answers.yaml` (written answers in their own words).
- The posting text.
- Research brief from /research, if done.
- `templates/resume/*.html`, `templates/cover-letter.html`, `templates/resume.html` (hand-fill guide), `templates/cover.md`, country pack (CV vs resume norms, photo and date-of-birth norms).

## Steps
**Applying to several roles?** `callback apply <ids>` makes and checks the documents of each role on its way to the filled form (playbook 08). Use this playbook for one role, or when a check fails.

**Engine.** `callback tailor <id>` writes `me/packs/<id>/`: `resume.html` and `.pdf` (templates `templates/resume/classic|modern|compact.html`, one-page fit), `cover.md`, `cover.txt`, `cover.html` (`templates/cover-letter.html`), `claims.md` and `ats.txt`, and fails if a line has no source in the record or the ATS gate fails. `--style` and `--pages` override the person's preferences. If you edit the cover letter, edit `cover.md` only, then run `tailor <id> --cover-edited`: it checks every line again and remakes cover.txt, cover.html and the PDFs, so no stale PDF is left. If Callback cannot run here, do the steps below by hand; the result is the same files.

0. **Source of truth.** Build only from the latest state pack printed in this chat (or the saved files). If no pack is in view, ask the person to paste it. Never rebuild facts from memory of the conversation.
1. **Pull the must-haves** from the posting: required skills, tickets, years, tools, schedule. List them.
2. **Map** each must-have to a fact in the record. Mark covered, partly covered, or missing. Missing items are never added; they are listed as "missing, not added".
3. **Headline:** a title they actually held, or their field in plain words. Never a title they did not hold, and never "adjust title" notes.
4. **Pick and order** the jobs and lines that prove the must-haves. Use the posting's words only where a true fact backs them. Never take a skill, tool or keyword that appears only in the posting.
5. **Fill every captured fact.** Name, phone, email, city, every job (title, employer, dates), tickets with numbers and expiry. No `[placeholders]` for anything the pack holds; a fact the pack lacks becomes a question, not a placeholder.
6. **Print the claims table** before showing any document: one row per resume line, `resume line | record source (section and line) | verdict`. Cut any line with no source.
7. **ATS gate** (below). Print pass or fail per rule and the keyword coverage. Fix every failure before going on.
8. **Cover letter:** 150 to 250 words. Opening from their own "why this work" answer, two proofs from the record, one line about the employer from the research brief (cited), a plain close. Their written answers may be trimmed, never rewritten into claims they did not make.
9. Only now show both documents. Name the files `First-Last-Resume-Employer.pdf` and `First-Last-Cover-Employer.pdf`.

### Claims check
Every sentence is checked against `record.md` and `facts.yaml`:
- Numbers and percentages: in `facts.yaml` allowed numbers, or the record with a source.
- Years of experience: matches the record's dates.
- Titles: held titles only.
- Schools, credentials, licences: as recorded.
- Names never to mention: none appear.
- Employer conflicts: none.
- Claims about the target employer: each has a cited public source, or is removed.
Anything that fails is removed or turned into a "Needs you" question.

### ATS check (required gate)
A tailored resume is not offered for any application until it passes all three parts.

**Part 1. Structure, scored 0 to 100.**

| Check | Points | Pass when |
|---|---|---|
| Real text | 15 | The PDF has a selectable text layer with at least 300 characters, not an image |
| Standard sections | 20 | Plain headings the parser knows: Summary or Profile, Experience (or Work History), Education, Skills, and Certifications or Licences when present |
| Contact in the body | 15 | Name, email and phone are in the main text, not in a page header or footer |
| One column | 20 | No layout tables, no multi-column layout, no text boxes |
| No text in images | 10 | No logos, icons or graphics holding words; no photo unless the country pack expects one |
| Standard fonts | 10 | Fonts such as Arial, Calibri, Helvetica, Georgia, Times New Roman, Garamond, Verdana, Roboto, Lato, Open Sans, Noto Sans |
| UTF-8 | 5 | Encoding declared |
| No hidden text | 5 | No white or tiny text, no keyword stuffing |

Also check, and fix if found: dates in a parseable form (Mon YYYY to Mon YYYY, or Present), file name without spaces or odd characters, bullets as plain characters, no key facts in headers or footers. Critical issues (fail regardless of score): no text layer, no email in the body, layout tables or columns.

**Part 2. Parse test.** Extract the text from the final PDF (`pdftotext -layout` or equivalent; in a plain chat, ask the AI to read the uploaded PDF back and list what it sees). Confirm these come through, in order: name, email, phone, each job title, each employer, each date range, each section heading. Any missing or out-of-order item is a fail.

**Part 3. Keyword coverage.** List the posting's must-have terms as covered, rephrased (a synonym the parser may miss), or missing. For rephrased terms, use the posting's word where a true fact backs it. For missing terms, never add them: tell the person what is missing and whether /record could close the gap. Report coverage as a percentage of must-haves.

The stdlib checker for parts 1 to 3 is `scripts/ats_check.py`: `callback ats me/packs/<id>/resume.html --pdf me/packs/<id>/resume.pdf --posting posting.txt --record me/record.md`. `callback tailor` runs the PDF build, one-page fit and this gate for every pack. Where it is not installed, the AI runs the checks by hand from this list and shows the result table.

## Outputs
- With files: `me/packs/<id>/resume.html`, `cover.md`, `claims.md` (the claims table) and `ats.txt` (output of `callback ats me/packs/<id>/resume.html --keywords "<must-haves>"`). The tracker row points at them.
- Resume PDF (or HTML and Markdown to copy), cover letter.
- Claims check result (0 errors), ATS result (structure score, parse test pass, coverage list).
- Tracker: `resume_file`, `cover_file`, `resume_variant`, status `packed`.

## Minimal vs Full
- **Minimal (L0):** Markdown to copy into their own document; the AI gives the structure rules for their editor and reads back an uploaded PDF for the parse test.
- **L1:** HTML from `templates/resume.html` saved and printed to PDF.
- **Full (engine):** `callback tailor <id>` runs the PDF build, one-page fit, `ats_check.py`, keyword mapping and claims check for every pack.

## Rules that apply
- Facts only (RULES.md): held titles, verified numbers, keywords rephrased never added.
- No example answers; their written answers stay in their words.
- Talk at the person's guidance level (ONBOARDING.md).
