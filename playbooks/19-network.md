# 19 Network and people channels (/network)

## Goal
Use people to open doors: referrals, recruiters, agencies, unions, associations, and events.

## Inputs
- Names the person supplies, top roles, field and region.

## Steps
**Engine.** `python3 -m callback network` lists agencies, unions and events for the field; `network add|update|due|draft` tracks referral and intro asks in `me/network.csv`. If Python cannot run here, do the steps below by hand; the result is the same files.

1. For each top role, ask whether they know anyone there or near it. Draft a referral ask in their voice for each name they give.
2. List recruiters and staffing agencies for their field and region (L2), with how to register.
3. List unions, trade associations, professional bodies and newcomer or settlement services with job boards or dispatch.
4. List upcoming job fairs, hiring events and open houses with dates.
5. Track asks and responses in the tracker (as events or a `network` tab).

## Outputs
- Referral drafts, an agency and union list, an events calendar.

## Minimal vs Full
- **Minimal (L0):** drafts from names they give.
- **Full (L2 to L5):** researched lists, event dates, sends from an approved queue.

## Rules that apply
- Sends (RULES.md): approved queue only.
- Talk at the person's guidance level (ONBOARDING.md).
