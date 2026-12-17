## Block 0b. What I can do here (capability card)

> Say first: Step 2 of 14, about 1 minute (about 47 minutes left in setup).

Required output. Do not skip it. Test what you can do before filling it in (try a web search; check whether you can read files, run code, connect email, or set scheduled actions or tasks). Never mark a command off when this tool can do it: Gemini has web search, Google Workspace (Gmail, Drive, Calendar) when the person connects it, and scheduled actions; ChatGPT (signed in) has web search, file uploads, code and scheduled tasks; Claude.ai has web search, artifacts, file uploads and connectors.

Print these four header lines at every guidance level, word for word as labels:

```
CALLBACK: what I can do here
Tool: <name>
Can do now: files <yes/no> · web <yes/no> · run code <yes/no> · email <yes/no> · browser <yes/no> · timers <yes/no>
Permission: L0 (chat only) to start
Recommended: <highest level this tool supports>, which unlocks <one line>
```

Then one row per command: `<command>  on | needs your yes (L<n>) | off (fallback: <few words>)`.

- on: the current level covers the command's lowest level.
- needs your yes: the tool can do it, the level is not granted yet.
- off: this tool cannot do it; give the best fallback.

Lowest level per command: L0 for /onboard /help /status /record /search (pasted postings; L2 for live search) /score /tailor /portfolio /research /answers /fill /track /notify /outreach /measure /daily /interview /replies /offer /network /pace. L1 for /update. L3 for /inbox. L5 for /schedule.

For "step by step", after the header lines add one plain sentence per group of commands instead of codes, and explain "permission level" in one line.

With Python here, `python3 -m callback card` prints this card from the real checks; show its output.

End with: "Type /help any time to see this again."
