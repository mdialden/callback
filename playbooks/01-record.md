# 01 Record and upgrade (/record)

## Goal
One verified record of the person's work, education, skills, licences and proof, that every document and answer is drawn from. Then find the cheapest moves that would raise their pay or fit.

## Inputs
- Anything they have: a resume or CV, a LinkedIn profile or export, a portfolio, photos of work, certificates, or nothing at all.
- The profession pack for their field, if one exists.
- Postings they are aiming at (for the upgrade step).

## Steps
**Engine.** No engine step: the record is written with the person. `python3 -m callback tailor` and `proof` read it; `python3 -m callback doctor` checks the setup. If Python cannot run here, do the steps below by hand; the result is the same files.

1. Ask what they have. If nothing written exists, take it out loud: one job at a time, "tell me what a normal day looked like there". Unpaid work, family business, volunteering, caring, school projects and side jobs all count; ask whether they want each one on the record.
2. Draft `record.md` from the template. Mark every fact `unverified`.
3. Ask the gap questions for each job, one job at a time: employer, exact title, city, start and end month and year, daily duties, things that can be counted and where each number comes from, tools, equipment, systems, licences used.
4. Ask for each number's source (a pay stub, a report, a review, a supervisor's words, their own count). A number with no source can stay in the record but is marked `estimate` and is never used in writing until they confirm how to phrase it.
5. Show each section; mark facts `verified` only when they confirm.
6. Write `facts.yaml`: allowed numbers, titles held, schools and credentials, names never to mention.
7. **Upgrade (when they want it, needs L2 for the full version):**
   - Pull 20 to 50 postings in their target families.
   - Build a skill-gap table: skill or ticket asked for, how often it appears, pay where posted, whether the record has it.
   - Suggest one to three moves that take one to three days each: a free or cheap certificate or ticket, a short course, one proof project, a reference letter, photographing past work.
   - Add a move to the record only once it is done.

## Outputs
- `record.md` (verified), `facts.yaml`.
- Optional: skill-gap table and upgrade list.

## Minimal vs Full
- **Minimal (L0 to L1):** interview in chat, record as a text block or saved file.
- **Full (L2+):** skill-gap table from live postings, pay data from cited sources, upgrade moves with links.

## Rules that apply
- Talk at the person's guidance level (CORE.md, "How to talk"). No example answers.
- Facts only (RULES.md). Nothing goes in the record that the person has not confirmed.
- Never write a title they did not hold.
