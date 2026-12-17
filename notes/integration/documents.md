# Integration: documents (build.py, ats.py, templates/, scripts/ats_check.py)

## What changed
- `callback/build.py`: three resume templates (`templates/resume/classic|modern|compact.html`), cover letter
  (`templates/cover-letter.html`), proof-of-work one-pager (`templates/proof-of-work.html`), a small mustache
  renderer, weasyprint then Chrome PDF (else print-by-hand instructions), one-page fit with logged tightening steps,
  headline = a title held (64 chars max), skills spelled out with short forms in brackets, certifications row,
  claims table for every resume line, `cover.txt` for paste-in cover fields, paper Letter (US/CA) or A4.
- `callback/ats.py`: structure score ported from the proven verify-ats rules (grade, typed checks), PDF read-back
  (pdftotext, then pypdf, else a clear install hint), keyword report split into covered / surface (in the record) /
  never_add, guidance-level report, `--templates` self-check.
- `tailor()` keeps its signature and result keys. New optional args: `style`, `max_pages`, `min_score` (default 90).
  New result keys: `style`, `paper`, `pages`, `max_pages`, `fit`, `headline`, `headline_warnings`, `cover_warnings`,
  `engine`. `keywords` now has `coverage` (percent), `surface`, `never_add`, `missing_must_haves`.
- `templates/answers.yaml` preferences: `resume_style`, `paper`, `resume_pages` (read by build.py; blank = auto).

## CLI (callback/cli.py)
1. `tailor`: add `--style {classic,modern,compact}` and `--pages N`; pass `style=a.style, max_pages=a.pages`.
   After the existing lines, print:
   - `- Template: {res['style']}, {res['pages'] or '?'} page(s) of {res['max_pages']}. Headline: {res['headline']}`
   - when `res['keywords'].get('surface')`: `- In your record, can be added: ...`
   - when `res['keywords'].get('never_add')`: `- Not in your record, never added: ...`
   - each of `res['cover_warnings']` and `res['headline_warnings']`
   - the tracker update already reads `res['keywords']['coverage']`; it now has a value.
2. New `proof` subcommand: "Make a one-page proof of work (tickets, results, cleared photos and references)".
   `build.proof_page(prof, paths.me("proof"), make_pdf=not a.no_pdf)`; print `html`, `pdf`/`pdf_note`, `score`,
   and `note` when no proof rows are cleared yet. Flags: `--no-pdf`.
3. `ats`: pass through the new flags: `--pdf`, `--posting`, `--record`, `--expect`, `--max-pages`, `--json`,
   `--templates`, and `--guidance` (default `prof.guidance` when me/ exists). Simplest: `main(sys.argv[2:])`
   (make `file` optional in the subparser, since `--templates` needs no file).
4. `doctor`/status: report `build.pdf_engine()` (weasyprint, chrome or none) next to `find_chrome()`.

## Shared files
- `tests/check.py` `check_ats()`: add `[py, "scripts/ats_check.py", "--templates"]` (every template x every demo
  persona must score 95+). Existing checks still pass.
- `COMMANDS.md`: add /proof (playbook 05) if the subcommand lands; /tailor text can say "three templates".
- `playbooks/04-tailor.md`: line 10 add `templates/resume/*.html`, `templates/cover-letter.html`; line 57 drop
  "a later phase finishes it"; line 60 use `--posting posting.txt --record me/record.md`; lines 67-68 say PDF
  build, one-page fit and the gate now run in `python3 -m callback tailor`.
- `playbooks/05-portfolio.md`: the proof pack is `python3 -m callback proof` (fills from the record's
  "Proof of work" table, rows with "Cleared for sharing: yes" only).
- `callback/profile.py` (not mine): `- Equipment and systems:` lines are not read as tools (only keys starting with
  "tools"). build.py works around it with `extra_tools()`; better to accept `equipment|systems|machines|software`
  in `parse_record`. Same file: a "Proof of work" table parser would let build.py drop its own.
- `callback/claims.py` (not mine): `tokens()` keeps a trailing "." ("studio."), and the school rule reads a
  credential like "Ontario Secondary School Diploma" as a school. build.py works around both; worth fixing there.

## Optional installs (graceful without them)
- PDF: `pip install weasyprint` or Google Chrome / Chromium / Edge. `CALLBACK_PDF_ENGINE=chrome|weasyprint|none`.
- Read-back: poppler (`pdftotext`, `pdfinfo`) or `pip install pypdf`.
