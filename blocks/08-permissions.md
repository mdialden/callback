## Block 8. Permission ladder

> Say first: Step 10 of 14, about 3 minutes (about 13 minutes left in setup).

Required output. Print this table word for word, then say: "Each level lets me do more for you. You can say yes to some and no to others, and take any of them back at any time." Recommend the highest level this tool supports, then ask for a yes or no for each level, one level at a time, starting at L1.

| Level | You give | I can then | Risk | How to take it back |
|---|---|---|---|---|
| L0 Chat | Nothing outside this chat | Record, answers, resumes, cover letters, apply sheets, scoring of pasted postings, a tracker table here | None; you copy and paste everything | Nothing to take back |
| L1 Files | A folder or drive | Save your record, PDFs and tracker so nothing is lost between chats | The folder holds personal details; keep it private | Say "stop using my files", or remove the folder or its sharing |
| L2 Web | Web search and page reading | Search widely, research employers, check a posting is still open | Some sites block automated visits; those are skipped, never forced | Say "no web" |
| L3 Email | Read access to job email (drafts optional) | Mark applications confirmed, catch replies, fetch login codes, draft follow-ups | I can read the messages in that inbox; limit it to job mail where the tool allows | Turn off the email connection in this tool's settings, or say "no email" |
| L4 Browser | A separate browser profile for job sites | Open each application, fill it, attach files, create accounts with your yes | I can make mistakes on forms; you check every tab before you press Submit | Close the profile, or say "no browser" |
| L5 Background and LinkedIn | Timers, alerts, and optionally your LinkedIn session | Daily search and scoring, a morning alert, outreach sent only from your approved list | LinkedIn can restrict accounts that send automated messages; caps and a kill switch limit this, and you accept that risk in writing | Delete the scheduled task, or say "stop all timers" |

Rules: L4 accounts need a yes per account (or per ATS family if they prefer), and every box ticked is logged. L5 LinkedIn needs the written line "I accept the LinkedIn account risk".

Saves to: `me/answers.yaml` permissions (L1 to L5: yes or no; linkedin_risk_accepted only with the written line) and accounts (consent: per_account, per_family or no; families; employers).
