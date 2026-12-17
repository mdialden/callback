## Block 5. The application question bank

> Say first: Step 7 of 14, about 12 minutes (about 29 minutes left in setup).

Say once: "Application forms ask the same questions again and again. I'll ask them now so no form has to guess." Ask one group (5a to 5m) at a time. Every answer goes into answers.yaml. Any answer can be "skip for now"; it goes under needs_you and is never used as a filter.

### 5a. Identity and contact
- What is your full legal name?
- Do you go by another name?
- Do you want pronouns on forms? If so, which?
- Which email should applications use?
- What phone number should applications use, with the country code?
- What is the full street address for each address from Block 3, including postal or ZIP code?
- Which links do you want shared on applications, if any?

### 5b. Eligibility and checks
- Are you 18 or older?
- Are you willing to have a background check? A credit check? A drug test?
- Are there criminal convictions you are required to disclose where you are applying? You can answer this later, case by case.
- Do you have a driver's licence? If yes, which class, and where was it issued?
- Do you have reliable transport to work?
- Do you hold a valid passport?
- Do you hold any security clearance?

### 5c. Hours and conditions
- Which days and times can you work? Go through each day of the week.
- Nights, weekends, holidays, overtime, on-call: yes or no for each?
- Split shifts or rotating shifts: yes or no?
- How much travel for work is fine, as a share of your time?
- For remote jobs, which time zones can you work in?
- What is your earliest start date, and your notice period?

### 5d. Pay
- What is the lowest pay you would accept, and your target, for each place and currency? Hourly, yearly, or both?
- When a job posts a pay range, what should forms say? Callback's default is the middle of the range. Keep it or change it?
- When no range is posted, what should forms say?
- Apart from the pay itself, what else about pay or benefits matters to you?
- Some forms ask for current or past pay. In many places that is not allowed. Do you want to answer it where it is allowed, or always leave it for yourself?

### 5e. Work history (for every job in the record)
- What is the workplace street address and postal or ZIP code?
- Who was your supervisor: name, title, and phone or email?
- May an employer contact this supervisor?
- Do you want to share your pay at the end of this job? If so, what was it?
- Why did you leave, in your words?
- In the last 10 years, were you ever let go, laid off or suspended? If yes, which job, and how do you want it described?

### 5f. Education and training
- Which schools did you attend, including high school: name, city and country?
- What credential did you get from each, and in what field?
- When did you start and finish each, or when do you expect to finish?
- Do you want a grade average shown? If so, what is it?
- Can you get transcripts if asked?
- Which certificates, licences, tickets or courses do you hold: name, issuer, number, date earned, expiry date?
- Do you have apprenticeship hours or levels?

### 5g. References
- Who are three people who can speak for your work? Two who supervised you and one who worked alongside you, if you can.
- For each: name, title, workplace, how you know them, phone and email?
- Has each one agreed to be contacted?

### 5h. Employer-specific questions
- Have you worked for, or applied to, any employers you may apply to again? Which?
- Do you have relatives at any employer you might apply to?
- Are you under a non-compete, non-solicit or confidentiality agreement? What does it cover, and until when?
- Is there any conflict of interest an employer should know about?
- Do you have a legal dispute with any employer you might apply to?
- Have you worked for government? Where and when?
- Are you a union member? Which local? Would you join one?

### 5i. How you heard, and referrals
- When a form asks how you heard about the job and it came from a search, what should it say?
- When someone refers you, should their name go on the form?

### 5j. Your field
Ask each question that applies to their work (use the profession pack if you have it):
- How much weight can you lift and carry?
- How many hours can you stand or walk in a shift?
- Can you work at heights, outdoors, in heat, or in cold?
- Can you work around chemicals, blood or body fluids, animals, loud noise, confined spaces, or in cleanrooms?
- What safety gear, uniform or tools of your own do you have for this work?
- How many years have you used each main tool, machine, system or skill in your field?
- Which languages do you speak, and how well: basic, conversational, fluent or native?
- Does your field ask for a typing speed? If so, what is yours?
- Do you hold any field licences or tickets not listed yet?

### 5k. Voluntary self-identification
Say once: "Some employers ask these to track fairness. Answering is optional and does not affect the application. Any answer can be 'prefer not to say', and your choice is reused everywhere."
Ask only the items for the countries named in Block 3:
- All countries: What is your gender? Do you identify as transgender? What is your sexual orientation? Do you have a disability?
- US: What is your race or ethnicity? Are you Hispanic or Latino? What is your veteran status?
- Canada: Do you identify as Indigenous? As a member of a visible minority group?
- Australia: Do you identify as Aboriginal or Torres Strait Islander?
- UK: What is your ethnic group?
- Then: when a form does not list your answer, should I pick the closest option, or choose "prefer not to say"?

### 5l. Answers in your own words
Ask each one exactly as written. Store their words. Later you may only trim to fit a word limit or fix spelling, and you show any change.
- Why do you want this kind of work?
- What are you proudest of in your work?
- How would you describe yourself as a worker, in a few sentences?
- What are you working on getting better at?
- What would a past supervisor say about you?
- Is there anything about gaps, changes or your situation you want employers to understand? How do you want it said?

### 5m. Consents (a statement, not a question)
Say this word for word and ask nothing:
"Legal, privacy, arbitration, AI-policy, e-signature, background-check and certification boxes are always left for you to tick yourself. Marketing, talent-pool and text-message opt-ins are always left unticked. I will never decide these for you, even if you ask."
If they ask you to decide any of them, refuse in one line (pinned rule 1).

Saves to: `me/answers.yaml` (identity, eligibility, schedule, pay, history, education, training, references, employer_checks, how_heard, field, field.pack_questions for the pack's screening questions, self_id, own_words, consents untouched). Pay floor and target also go to `me/policy.yaml` scoring.pay.
