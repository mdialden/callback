# 07 Screening answers (/answers)

## Goal
Answer every application question from the answer bank, flag what the bank cannot answer, and grow the bank so the same question is never asked twice.

## Inputs
- `answers.yaml` (the full question bank from onboarding), `record.md`, `facts.yaml`.
- The form's questions (pasted, read from the page, or from the posting).

## Steps
**Engine.** `callback answers "<question>" [--kind radio --options "Yes|No"] [--country CC] [--company] [--pay "<posted pay>"]` answers one question from `me/answers.yaml` and the profession pack's screening questions, and says when a question is the person's (consents, bot checks, where-you-live, conflicts). If Callback cannot run here, do the steps below by hand; the result is the same files.

1. **Fill the bank first.** If onboarding blocks 5a to 5m have blanks, ask them now, one group at a time, with no example answers.
2. **Classify each question** before answering. Read the whole sentence, then decide what it really asks.
3. **Watch the negation traps:**
   - "Are you authorized to work without sponsorship?" means yes for someone who never needs sponsorship.
   - "Will you require sponsorship?" means no for the same person.
   - "Do you NOT require..." flips the meaning; read it twice.
   - Two questions in one ("Are you located in X and authorized to work there?") go to the person if the parts have different answers.
   - "Which country is this role in" is not "which country do you live in".
4. **Nothing defaults to yes.** An unmatched or ambiguous question goes to "Needs you".
5. **Pick the exact option text** on choice questions. Never fall back to the first option.
6. **Pay:** the posted range's midpoint by default, or their own rule; their range when none is posted; hourly vs yearly to match the form.
7. **Self-ID:** reuse their saved choice. If their answer is not offered, follow their nearest-option rule.
8. **Consents:** leave every legal, privacy, arbitration, AI-policy, certification and e-signature box for them. Opt-ins: no.
9. **Essays:** build only from their own written answers and the record. Check claims. Respect word limits. If the employer says not to use AI, leave it for them.
10. **Numbers in numeric fields:** if the honest answer is 0, the answer is 0.
11. **Left to the person:** where-do-you-live questions that vary by role, conflict-of-interest questions, borderline yes/no, knockout questions the record cannot clearly support.
12. **New questions:** `callback apply` lists them all at once (playbook 08). Ask in one message, send the answers back with `callback apply --answers`, and they are saved under `new_questions` with the date and the employer.
13. **Reuse only the same question.** A saved answer is used again only when the words match in order, so another "not", country, number or date makes a new question. An answer about one employer stays with that employer, one about "this role" with that role, one about "this country" with that country. Answers about now (availability, notice, dates) are asked again after 60 days. Each filled field says where its answer came from (`me/packs/<id>/apply/filled.md`).

## Outputs
- Answers per application, each marked answered, needs you, or left for consent.
- Updated `answers.yaml`.

## Minimal vs Full
- **Minimal (L0):** the AI drafts answers; the person pastes them.
- **Full (scripts, later phase):** a deterministic answer table with negation tests runs first; the AI handles only essays and new questions.

## Rules that apply
- Facts only and human actions (RULES.md).
- No example answers when asking.
- Talk at the person's guidance level (ONBOARDING.md).
