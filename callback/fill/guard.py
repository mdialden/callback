"""The hard guard. Callback never presses the final button of an application, never accepts terms and never
signs for the person. Every click and key press the filler makes goes through `check_click` / `check_key`
first; a refusal raises SubmitRefused and the action does not happen.
"""
from __future__ import annotations

import re

FINAL_RE = re.compile(
    r"^\s*(submit|send|apply|apply now|submit application|send application|finish|complete( application)?|"
    r"accept|i accept|agree|i agree|agree and submit|confirm and submit|review and submit|sign|e-?sign|"
    r"sign and submit|place application|finalize|done)\b", re.I)
LEGAL_RE = re.compile(r"\b(i agree|i accept|accept (all|terms|and continue)|agree (and|&) continue|consent (and|&) continue|"
                      r"i consent|acknowledge|e-?signature|sign here|arbitrat\w*)\b", re.I)
NEXT_DEFAULT = re.compile(r"^(next|continue|save and continue|save & continue|next step)$", re.I)
COMBO_ROLES = {"combobox", "listbox", "option", "searchbox"}


class SubmitRefused(Exception):
    pass


def refuse_if_final(button_text: str) -> None:
    t = (button_text or "").strip()
    if FINAL_RE.search(t) or LEGAL_RE.search(t):
        raise SubmitRefused(f"Callback never presses '{t[:60]}'. You press it.")


def check_click(desc: dict, next_re: re.Pattern | None = None) -> None:
    """desc: {text, tag, type, role, aria}. Raises SubmitRefused for anything that could submit or accept."""
    text = str(desc.get("text") or desc.get("aria") or "").strip()
    typ = str(desc.get("type") or "").lower()
    role = str(desc.get("role") or "").lower()
    refuse_if_final(str(desc.get("text") or ""))
    refuse_if_final(str(desc.get("aria") or ""))
    if typ == "checkbox" and LEGAL_RE.search(str(desc.get("label") or "")):
        raise SubmitRefused("Callback never ticks a terms or consent box. You tick it.")
    if typ in ("submit", "image") and role not in COMBO_ROLES:
        rx = next_re or NEXT_DEFAULT
        if not rx.search(text.strip()):
            raise SubmitRefused(f"'{text[:60] or 'unnamed button'}' would send the form. You press it.")


def check_open(desc: dict | None) -> None:
    """The one Apply button Callback may press: plain (type=button), outside any form, on a page that shows no form yet, on a system known to
    open its form that way (quirks.json open_button). The page side (openButton in tabs.js) has checked the form part."""
    if not desc or desc.get("tag") != "button" or desc.get("type") != "button":
        raise SubmitRefused("not a plain button that opens the form. You press it.")


def check_key(key: str, active: dict) -> None:
    """Enter can submit a form from any text box; it is only pressed inside a dropdown or search box."""
    if key in ("Enter", "\r", "\n"):
        role = str(active.get("role") or "").lower()
        if role in COMBO_ROLES or active.get("autocomplete") or active.get("combo"):
            return
        raise SubmitRefused("Enter outside a dropdown could submit the form; Callback does not press it.")


# Questions whose "yes" is the person's own act: consents, terms, privacy notices, attestations, signatures.
CONSENT_Q_RE = re.compile(
    r"\b(privacy|terms|consent|acknowledg|certify|certifi|attest|i agree|agree to|gdpr|data processing|"
    r"process(ing)? (of )?(my |your )?(personal |candidate )?(data|information|details)\b|processing of (my |your )?personal|arbitrat|e-?signature|electronic signature|signature|truthful|"
    r"accurate and complete|true and (complete|correct)|ai (use )?polic|recording)", re.I)
# "Do you hold an EPA 608 certification?" asks for a fact. "I certify that my answers are true" is the person's own act.
HOLDS_RE = re.compile(r"^\W*(do|did) you (currently |already )?(hold|have|possess)\b[^?.!\n]*\?", re.I)


def consent_question(q: str) -> bool:
    """A question whose yes is the person's own act. Whether they hold a named certificate is not one."""
    q = q or ""
    if HOLDS_RE.match(q):
        q = re.sub(r"\bcertifi(cations?|cates?|ed)\b", "", q, flags=re.I)
    return bool(CONSENT_Q_RE.search(q))


NEGATIVE_RE = re.compile(r"^\s*(no|no,|decline|i decline|do not|don't|i do not|opt out|not now)\b", re.I)
SIGN_TEXT_RE = re.compile(r"\b(signature|sign your (full )?name|type your (full )?name to sign|initials|e-?sign|electronic(ally)? sign)\b", re.I)
REVIEW_TEXT_RE = re.compile(r"review (your|the) application|please review|review and submit|review your (answers|details)|before you submit", re.I)
ALWAYS_PERSON_NAV = re.compile(r"smartapply\.indeed\.com|indeed\.com/(apply|viewjob)|linkedin\.com/jobs", re.I)


def check_answer(question: str, kind: str, choice: str = "") -> None:
    """Refuse answers that are the person's own act. kind: text | radio | checkbox | pill | combo | select."""
    q = question or ""
    if kind == "text":
        if SIGN_TEXT_RE.search(q):
            raise SubmitRefused("Signatures are yours: Callback never types one.")
        return
    if kind in ("checkbox", "radio", "pill", "combo", "select", "listbox"):
        if (consent_question(q) or LEGAL_RE.search(choice or "")) and not NEGATIVE_RE.search(choice or ""):
            raise SubmitRefused(f"'{q[:70]}' is a consent, terms or attestation question: you answer it.")


def check_nav(button_text: str, page: dict | None = None, review_seen: bool = False, next_re: re.Pattern | None = None) -> None:
    """Before any Next / Continue click. Learned the hard way: on Indeed, once the review step has been reached,
    'Continue' on an earlier page submits the application. So Callback never advances a flow after a review
    page has been seen in that tab, never on a review or last step, and never on Indeed or LinkedIn at all."""
    page = page or {}
    t = (button_text or "").strip()
    refuse_if_final(t)
    if not (next_re or NEXT_DEFAULT).search(t):
        raise SubmitRefused(f"'{t[:60]}' is not a Next or Continue button. You press it.")
    url = str(page.get("url") or "")
    if ALWAYS_PERSON_NAV.search(url):
        raise SubmitRefused("On Indeed and LinkedIn, any Continue can submit: you step through these pages yourself.")
    if review_seen:
        raise SubmitRefused("A review page was already shown in this tab, so the next Continue may submit. You press it.")
    if page.get("review") or REVIEW_TEXT_RE.search(str(page.get("text") or "")[:4000]):
        raise SubmitRefused("This is the review step: the next button sends the application. You press it.")
    step = page.get("step") or []
    if len(step) == 2 and step[0] and step[0] >= step[1]:
        raise SubmitRefused(f"Step {step[0]} of {step[1]} is the last one: the next button sends the application.")
