"""A stand-in for a headless AI: reads the prompt, answers a few questions from fixed lines of the two made-up records."""
import json
import re
import sys

p = sys.stdin.read()
body = p.split("# QUESTIONS", 1)[1]
qs = json.loads(body[body.index("["): body.rindex("]") + 1])
KNOW = [  # (question, answer or the pattern of options, words of the record)
    (r"hubspot instance|do in hubspot|want to work|maintenance experience", None, ""),
    (r"experience with hubspot", "Yes", "HubSpot (4 years), Salesforce (2 years, sync admin)"),
    (r"years of hubspot", "4", "HubSpot (4 years)"), (r"experience with salesforce", "Yes", "Salesforce (2 years, sync admin)"),
    (r"email list management", "Yes", "List management in Mailchimp"), (r"608", "Yes", "EPA Section 608 Universal"),
    (r"what year.*osha", "2021", "OSHA 10 | Training Provider (fictional) | XX-000000 | 03/2021"), (r"osha 10", "Yes", "OSHA 10 | Training Provider (fictional)"),
    (r"manifold", "Yes", "multimeter, manifold gauges, work order app"), (r"which of these have you repaired", ["Boilers", "Rooftop units", "Split systems"], "Repairs rooftop units, split systems and boilers"),
]
OFFICE = ("I run the HubSpot instance at Ridgeway Outdoor Supply: lead scoring, routing and lifecycle stages. I rebuilt routing so sales hear from new leads the same day, "
          "and I send weekly pipeline reports. I like fixing the system behind the work, and this role is that work.", "Runs the HubSpot instance: lead scoring, routing, lifecycle stages")
HANDS = ("I repair rooftop units, split systems and boilers across nine apartment buildings, and I handle plumbing, electrical and drywall work orders. I like finishing a shift knowing something works better.",
         "Repairs rooftop units, split systems and boilers across nine apartment buildings")
out = []
for q in qs:
    t = q["q"].lower()
    if re.search(KNOW[0][0], t) and q["kind"] == "textarea":
        v, src = HANDS if "Dale Ferrow" in p else OFFICE
        out.append({"id": q["id"], "value": v, "from": src})
        continue
    hit = next((k for k in KNOW[1:] if re.search(k[0], t)), None)
    out.append({"id": q["id"], "value": hit[1] if hit else None, "from": hit[2] if hit else ""})
print(json.dumps({"answers": out}))
