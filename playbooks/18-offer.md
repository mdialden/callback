# 18 Offers and negotiation (/offer)

## Goal
Compare offers clearly against the person's own rules, and negotiate in their words.

## Inputs
- Offer letters or details. Their pay rules and priorities from `answers.yaml`.

## Steps
**Engine.** `python3 -m callback offer <file.yaml>` compares offers on total yearly value; `--counter <name> [--ask N]` drafts a counter from the person's target or a better written offer, never from invented market figures. If Python cannot run here, do the steps below by hand; the result is the same files.

1. Lay out each offer: base pay, overtime and shift premiums, bonus, tips, equity, benefits, pension, paid time off, schedule, commute, remote days, union, probation, start date, deadline.
2. Compare against their floor, target and must-haves.
3. Market pay from cited sources (L2), for their role and region.
4. Ask what they want to change and what they would accept. Draft the counter in their words, with one or two reasons from the record and market data.
5. Track the deadline; remind them before it.
6. Before acceptance, list anything to get in writing.

## Outputs
- Comparison table, negotiation script or email draft, deadline in the tracker.

## Minimal vs Full
- **Minimal (L0):** comparison and drafts from what they share.
- **Full (L2+):** cited market pay, multiple-offer comparison, deadline alerts.

## Rules that apply
- They accept or decline; the AI never does.
- Talk at the person's guidance level (ONBOARDING.md).
