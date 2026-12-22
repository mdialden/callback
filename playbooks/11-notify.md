# 11 Notify (/notify)

## Goal
Tell the person what matters, when it matters, in the place they look.

## Inputs
- Alert channel: this computer (the default), phone (the free app ntfy), Slack, Discord, Telegram, or email to themselves.
- The briefing, inbox results.

## Steps
**Engine.** `callback connect alerts` lists the channels; `callback connect alerts <channel>` sets one up and sends a test. `callback notify --status` shows which channels are set up (setting names only); `notify --test` sends a test; `notify` sends the latest digest. If Callback cannot run here, do the steps below by hand; the result is the same files.

1. With a timer and no choice made, alerts show on this computer. Nothing to set up.
2. "Tell me on my phone": `callback connect alerts phone`. A window on their computer shows the topic to type in the app. Slack, Discord and Telegram ask for an address or token in a window. None of it goes through the chat.
3. Ask if the test arrived. Only then say that alerts work.
4. In the morning: one alert with counts, never a stream. In the evening: only when an employer needs an answer.
5. Alerts hold numbers only. No names from emails, no email text: phones show them on a locked screen.
6. Quiet hours (`preferences.quiet_hours`): nothing, except an interview or offer.

## Outputs
- Alerts and a daily digest.

## Minimal vs Full
- **Minimal (L0):** a summary at the start of each chat.
- **Full (L5):** scheduled push or email alerts.

## Rules that apply
- Sends: alerts go only to the person.
- Talk at the person's guidance level (ONBOARDING.md).
