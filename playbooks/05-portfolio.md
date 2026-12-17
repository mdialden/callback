# 05 Proof of work (/portfolio)

## Goal
Gather proof that the person can do the work, in the form their field trusts, and make it easy to share.

## Inputs
- `record.md`, the profession pack's `proof_formats`.
- Whatever they have: photos of finished work, tickets and certificates, reference letters, performance reviews, awards, logbooks and apprenticeship hours, samples, case studies, code, designs.

## Steps
**Engine.** `python3 -m callback proof` makes a one-page proof of work in `me/proof/` from the record's "Proof of work" table, using only rows with "Cleared for sharing: yes" (template `templates/proof-of-work.html`). If Python cannot run here, do the steps below by hand; the result is the same files.

1. Ask which kinds of proof their field asks for (from the pack, then confirm with them). Trades and care work lean on tickets, logbooks, photos and references; office and creative work lean on samples and case studies.
2. List what they already have. Ask for any missing pieces they can get quickly (a reference letter, a photo of a past job, a copy of a ticket).
3. For each piece, write a one-line caption from the record: what, where, when, their part. No claims beyond the record.
4. Remove private information: client names on the never-mention list, customer details, addresses, faces without consent, employer-confidential material.
5. Package it in the form that fits:
   - A single PDF "proof pack" to attach or print.
   - A shared folder link.
   - Case studies in Markdown (problem, what they did, result with source).
   - A simple static site, deployed only with their yes.
6. For each skill gap from /record, suggest one proof project that would close it in a few days, if they want one.

## Outputs
- Proof pack (PDF or folder), captions, optional site.
- Links saved in `answers.yaml` (identity.links) for forms.

## Minimal vs Full
- **Minimal (L0 to L1):** captions and a checklist; they assemble the PDF or folder.
- **Full (L2+):** the AI builds the PDF or site from their files and deploys with consent.

## Rules that apply
- Facts only and privacy (RULES.md): no confidential names or customer data.
- Deploying anything public needs their explicit yes.
- Talk at the person's guidance level (ONBOARDING.md).
