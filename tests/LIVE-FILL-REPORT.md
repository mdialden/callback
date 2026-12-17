# Live fill report

The first supervised live run of the tabs method (`callback/fill/tabs.py`) on a real, open posting. Described
generically: no names, contact details or employer are kept in this repo.

## Setup (2026-12-17)
- Browser: the person's own job-search Chrome with remote debugging on, shared with another agent filling tabs at
  the same time. Callback opened new pages in the default context only and closed only the two tabs it had opened
  itself (a broken first attempt and a duplicate proof run). The page count only went up by the one tab it left.
- Person: a real job seeker's verified record copied into a temporary `me/` outside the repo (`CALLBACK_ME`),
  deleted after the run. Resume = their verified master resume; cover letter written from the record only.
- Role: a remote senior marketing operations role on a Greenhouse hosted job board (new UI), chosen as open, not
  already applied for (checked against their own ledger by company and title), and a fit of 8 against the record.
- Form: first and last name, email, phone with a country-code dropdown, resume and cover letter uploads,
  LinkedIn, website, one required yes/no dropdown (work documentation), and optional self-ID dropdowns (gender,
  Hispanic/Latino, a race question that only appears after the Hispanic/Latino answer, veteran status).
  reCAPTCHA Enterprise sits at Submit.

## Result
Status **Just Submit**. Final dump: 14 fields, 0 required empty, no field errors on the page, not submitted
(the confirmation text is absent and the page is still the form). The tab was left open at the form for the person.

| Run | What happened |
|---|---|
| 1 | 8 fields filled by the answer bank. Broke: the yes/no dropdown never opened, and its search text ("Yes") landed in the Website field; the uploads worked but the dump did not see them; a hidden validation input showed as an extra empty required field; typed search text counted as an answer. |
| fixes | See below. Then `fill set` picked the dropdown and the four self-ID answers on the same tab; `fill dump` showed 0 required empty and set the tab to Just Submit. |
| 2 | A fresh `fill tab` on a new tab with the fixes: Just Submit in one pass (9 filled by the bank, 13 fields, 0 required empty). Closed as a duplicate. |

## What broke and what changed
1. **Background tabs are hidden.** A tab opened in the background has `visibilityState = hidden`; Chrome dropped
   the mouse events, so react-select menus never opened. Fix: `Emulation.setFocusEmulationEnabled` on every attach
   (`cdp.Browser.attach`). No tab is brought to the front, so the person's view and other agents are not disturbed.
2. **Smooth scrolling.** The board sets `scroll-behavior: smooth`, so coordinates were read before the scroll
   finished (a click aimed 3,000 px below the viewport). Fix: every `scrollIntoView` uses `behavior: 'instant'`.
3. **Typing into the wrong field.** The engine typed a dropdown's search text without checking focus. Fix: it
   searches only if the dropdown's own input has focus, and first tries to pick from the options already shown.
4. **Dropdown toggling.** Clicking an open menu closes it. Fix: if no options show after the click, click again.
5. **Clicks hit the 3 px search input.** Fix: clicks aim at the dropdown's control box.
6. **Uploads replaced by a file-name chip.** Fix: the dump reads `.file-upload` chips as file fields.
7. **Hidden validation input** (`aria-hidden`, `tabindex=-1`) next to each dropdown. Fix: skipped in both dumps.
8. **Typed search text** is no longer reported as a value.
9. **Answer bank:** "Do you presently possess documentation to legally work in the U.S.?" was not recognised as a
   work-authorization question. Added to the pattern and to the negation-trap table.
10. **Phone read-back:** a phone box that reformats the number is accepted when the digits match.
11. **Stale reasons:** a reason about a field the dump now shows as filled is dropped.

All eleven are covered by unit tests with local fixtures (`tests/unit/test_fill_tabs.py`,
`tests/unit/test_fill_apply.py`).

## Not exercised live
Ashby pills, Workday listboxes and multi-step pages, cross-site iframes, `fill secret`, `fill nav` and the Indeed
check ran only against local fixtures in this pass.
