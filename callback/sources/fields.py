"""Which field of work a title or a person belongs to, in a dozen plain groups. Used to choose employer boards."""
from __future__ import annotations

import re

from .. import titles

RULES: list[tuple[str, str]] = [
    ("lab", r"laboratory|phlebotomist|specimen|histolog|cytolog"),
    ("care", r"support worker|personal care|care (aide|worker|assistant|partner)|carer|nursing assistant|assistant in nursing|home health|"
             r"direct support|resident assistant|caregiver|disability"),
    ("health", r"nurse|nursing|clinic|patient|hospital|medical|health|therap|pharmac|radiolog|surgical|surgeon|dental|physician|imaging|sonograph|paramedic"),
    ("education", r"teach|tutor|educator|\bschool\b|instruction|professor|lecturer|childhood|child care|campus|student"),
    ("trades", r"electrician|plumb|hvac|refrigerat|carpent|welder|millwright|maintenance|mechanic|technician.*(field|service|building|facilit)|"
               r"facilities|handyman|construction|laborer|roofer|painter|pipefit|apprentice|installer|equipment operator|ironworker|foreman"),
    ("transport", r"\bdriver|courier|\bbus\b|\btransit\b|fleet|truck"),
    ("warehouse", r"warehouse|forklift|picker|packer|logistic|distribution|fulfillment|shipping|shipper|receiving|receiver|inventory|material handler|"
                  r"dispatcher|package handler|reach truck|goods in|order selector"),
    ("retail", r"cashier|\bstore\b|retail|sales associate|merchandis|grocery|stocker|sales advisor|\bshop\b|keyholder|sales assistant|produce clerk|deli"),
    ("food", r"\bcook\b|kitchen|chef|\bserver\b|barista|restaurant|food|dishwash|bartend|waiter|catering"),
    ("cleaning", r"cleaner|custodian|janitor|housekeep|caretaker|sanitation"),
    ("marketing", r"marketing|\bcrm\b|content|communications (specialist|manager|coordinator|officer)|social media|\bseo\b|brand|demand generation|copywrit|lifecycle"),
    ("tech", r"software|developer|devops|data (engineer|scientist|analyst)|\bcloud\b|cyber|network (engineer|admin|tech)|systems administrator|full stack|\bit\b|machine learning"),
    ("finance", r"accountant|accounting|finance|financial|payroll|bookkeep|audit|\btax\b|account payable"),
    ("office", r"administrative|receptionist|office|clerk|customer service|secretary|coordinator|human resources|executive assistant|call center"),
    ("security", r"security (guard|officer)|loss prevention"),
    ("public", r"\bcity\b|municipal|public works|\bcouncil|\bparks?\b|recreation|\blibrar"),
    ("manufacturing", r"production|assembl|machine operator|machinist|\bcnc\b|manufactur|plant operator|fabricat|quality inspector"),
]
_RX = [(f, re.compile(p)) for f, p in RULES]
PACKS = {"healthcare-lab": ["lab", "health"], "care-aide": ["care", "health"], "childcare": ["education"], "trades": ["trades"],
         "manufacturing": ["manufacturing", "warehouse"], "cleaning-facilities": ["cleaning", "trades"], "education": ["education"],
         "warehouse-logistics": ["warehouse"], "transport-driving": ["transport", "warehouse"], "retail-hospitality": ["retail", "food"],
         "retail": ["retail"], "hospitality": ["food"], "customer-service": ["office", "retail"], "admin": ["office"],
         "finance-accounting": ["finance", "office"], "public-sector": ["public", "office"], "security": ["security"],
         "first-job": ["retail", "food", "warehouse"], "creative": ["marketing"], "software": ["tech"], "marketing-ops": ["marketing"]}


def field_of(title: str) -> str | None:
    t = " ".join(titles.words(title or ""))
    return next((f for f, rx in _RX if rx.search(t)), None)


def fields_for(wanted_titles: list[str], pack_ids: list[str] | None = None) -> list[str]:
    """The person's fields, their own titles first."""
    out = [f for f in (field_of(t) for t in wanted_titles or []) if f]
    for p in pack_ids or []:
        out += PACKS.get(p, [])
    return list(dict.fromkeys(out))
