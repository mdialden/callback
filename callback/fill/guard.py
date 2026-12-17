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
                      r"i consent|acknowledge|e-?signature|sign here|arbitration)\b", re.I)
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


def check_key(key: str, active: dict) -> None:
    """Enter can submit a form from any text box; it is only pressed inside a dropdown or search box."""
    if key in ("Enter", "\r", "\n"):
        role = str(active.get("role") or "").lower()
        if role in COMBO_ROLES or active.get("autocomplete") or active.get("combo"):
            return
        raise SubmitRefused("Enter outside a dropdown could submit the form; Callback does not press it.")
