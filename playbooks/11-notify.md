# 11 Notify (/notify)

## Goal
Tell the person what matters, when it matters, in the place they look.

## Inputs
- Alert channel from onboarding: chat, email, phone push (such as ntfy), Slack, Telegram, WhatsApp, or SMS.
- Tracker, scored list, inbox results.

## Steps
**Engine.** `python3 -m callback notify --status` shows which channels are set up (setting names only); `notify --test` sends a test; `notify` sends the latest digest from `python3 -m callback digest`. If Python cannot run here, do the steps below by hand; the result is the same files.

1. Set up the channel at their guidance level. Send one test message.
2. Alert on: new A-tier matches, follow-ups due, closing dates within 3 days, any positive reply (interview, request), applications waiting on them.
3. Morning digest: one message with counts and links, never a stream.
4. Positive replies: alert within minutes if the inbox is connected.
5. Quiet hours: none outside the hours they chose.

## Outputs
- Alerts and a daily digest.

## Minimal vs Full
- **Minimal (L0):** a summary at the start of each chat.
- **Full (L5):** scheduled push or email alerts.

## Rules that apply
- Sends: alerts go only to the person.
- Talk at the person's guidance level (ONBOARDING.md).
