"""What kind of job email is this? Rules only, no AI: the same email always gets the same answer.

detail(msg) -> {kind, why, caution}
kinds: confirmation, interview, request, assessment, offer, rejection, recruiter, auto_reply, otp, job_ad, other
caution: "" or a plain reason to be careful (a scam pattern, or text that tries to give orders to an AI tool).

Mail from job sites is mostly adverts that use the same words as employers ("interview", "offer", "your application"). It
counts as an employer's reply only when it reports on an application in so many words. The same holds for bulk mail.
Measured on tests/benchmark/mail.txt.
"""
from __future__ import annotations

import re

I = re.I
# Sites that send adverts and alerts next to real news about an application.
BOARDS = ("indeed.com", "indeedemail.com", "linkedin.com", "ziprecruiter.com", "glassdoor.com", "monster.com", "careerbuilder.com",
          "simplyhired.com", "jooble.org", "adzuna.com", "talent.com", "seek.com.au", "totaljobs.com", "reed.co.uk", "cv-library.co.uk",
          "snagajob.com", "dice.com", "wellfound.com", "theladders.com", "jobcase.com", "joblist.com", "eluta.ca", "workopolis.com",
          "neuvoo.com", "jobillico.com", "jobleads.com", "lensa.com", "jobget.com", "getwork.com", "bayt.com", "naukri.com")

# "If your background matches, we will contact you to schedule an interview" sits inside confirmations.
CONDITIONAL = re.compile(
    r"[^.!?\n]*\b(if (you|your|we|there)|should (you|your|we)|in the event|may (contact|reach)|"
    r"will (be in touch|contact you|reach out|let you know|get back)|we('ll| will) (review|be reviewing|let you know)|"
    r"(selected|qualified|short-?listed|successful) (candidates|applicants)|if selected|only (those|candidates|applicants))\b[^.!?\n]*[.!?]?", I)

OTP = re.compile(r"\b(verification|security|one[- ]time|login|sign[- ]in|access|confirmation) (code|pin|passcode)\b|"
                 r"\bverify your (email|account|identity|candidate account)\b|\bpasscode\b|\byour (pin|code) is\b", I)
CODE = re.compile(r"(?<![\w-])(\d{6}|\d{4}|\d{8}|[A-Z0-9]{3}-[A-Z0-9]{3}|(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{6,10})(?![\w-])")
AUTO = re.compile(r"\b(out of (the )?office|automatic reply|auto(matic)?[- ]?reply|autoreply|"
                  r"this (mailbox|inbox|email address) is not monitored|i am (currently )?away|"
                  r"i('m| am) on (leave|vacation|holiday)|limited access to (my )?email)\b", I)

REJECT = re.compile(
    r"\bnot (to )?(move|moving|be moving|proceed|proceeding|progress|progressing|go|going|continue|continuing) (forward|ahead|further|on)\b|"
    r"\b(will not|won't|not) be (progressing|moving|proceeding|taking)\b|\bother (candidates|applicants)\b|"
    r"\bnot (been )?(selected|short-?listed|successful|chosen)\b|\bwas not selected\b|\bunsuccessful\b|\b(won't|will not) be taking (your|this)\b|\b(i'm|i am|we're|we are) afraid\b[^.\n]{0,60}\b(hired|filled|chose|chosen|gone)\b|"
    r"\b(pursue|proceed with|chosen to pursue|move forward with|gone with|went with) (other|another|candidates who|someone else)|\bwent with someone else\b|"
    r"\b(position|role|job|spot|vacancy|opening)( \w+)? (has|have|is|was) (now |already )?(been )?filled\b|\bwe('ve| have) filled\b|"
    r"\bregret to (inform|tell|advise)\b|\bno longer under consideration\b|\bdecided not to\b|\bnot a (good )?(fit|match) (at this time|for this)\b", I)
REJECT_WEAK = re.compile(r"\bunfortunately\b", I)
OFFER = re.compile(
    r"\boffer letter\b|\b(pleased|delighted|happy|excited|thrilled|like|love) to (offer|extend)\b(?! you (a|an) (discount|loan|card))|"
    r"\b(extend|share) (you |your )?(an |the )?offer\b|\b(employment|job) offer\b|\boffer of employment\b|\byour offer (for|letter|of)\b|\bis your offer\b|"
    r"\boffer you the (job|position|role)\b|\b(love|like|happy) to have you (join|on)\b|\b(job|position|role) is yours\b|\byou('re| are) hired\b", I)
INTERVIEW = re.compile(
    r"\binterview(s|ing)?\b|\bphone (screen|call)\b|\bintro call\b|\btrial shift\b|\b(second|next|final) round\b|"
    r"\bschedule (a|an|some|your|time)\b[^.\n]{0,20}\b(time|call|chat|conversation|meeting|screen)\b|"
    r"\b(availability|available|time) for (a|an) (quick |short |brief )?(call|chat|conversation|meeting|talk)\b|\bbook a (time|slot)\b|\bcalendly\b|"
    r"\b(can|could|would|may) we (talk|speak|chat|meet)\b|\bstop by\b[^.\n]{0,40}\b(chat|talk|meet\w*|interview)|\bmeet with (our|the|me)\b|\b(would|we'd|i'd) (love|like) to (meet|speak|chat|talk)( with)? you\b|\bcome (in|by) for\b|\bpop in\b[^.\n]{0,60}\b(talk|chat|meet)", I)
ASSESS = re.compile(
    r"\bassessment\b|\b(skills?|typing|aptitude|personality) test\b|\btake-?home\b|\bcoding challenge\b|\bhackerrank\b|\bcodility\b|\btestgorilla\b|"
    r"\bcriteria corp\b|\bquestionnaire to complete\b|\bcase study (exercise|assignment)\b|\bone-way video\b|\brecord (a|your) [^.\n]{0,20}video\b|"
    r"\bbefore we decide, please\b|\b(small|short|sample) (task|exercise)\b", I)
REQUEST = re.compile(
    r"\bplease (send|provide|submit|upload|complete|confirm|share|fill)\b|\b(could|can|would) you (please )?(send|provide|share|confirm|upload|tell)\b|"
    r"\bwe (still )?need (a|an|your|the|some|two|three)\b|\bwe are (still )?missing\b|\badditional (information|documents?|details)\b|"
    r"\bapplication is incomplete\b|\b(copy of|provide) (your )?(references|transcripts?|certificat\w*|licen[cs]e|id)\b|"
    r"\breference (check|details)\b|\bbackground check\b[^.\n]{0,30}\b(form|consent|authori[sz]ation)\b|"
    r"\b(salary|pay|wage) expectations?\b|\bwhat (hourly )?(rate|pay|salary|wage) are you\b|\bare you (still )?(interested|available)\b", I)
CONFIRM = re.compile(
    r"\bthank(s| you)( so much| very much)? for (applying|your application|your interest|submitting|sending (it|your)|dropping off|taking the time to apply)\b|"
    r"\bapplication ((was |has been )?(successfully )?(received|submitted|sent)|reached us|confirmation)\b|\breceived your (application|resume|cv)\b|"
    r"\bgot your (application|resume|cv)\b|\bconfirmation of your application\b|\bsuccessfully (applied|submitted|received)\b|"
    r"\backnowledge(ment)? (receipt )?of (your )?application\b|\bapplication for .{1,80}? (was|has been|reached|is) (received|submitted|us)\b|"
    r"\bapplication to .{1,60}? (was|has been) (successfully )?(received|submitted|sent)\b|\byour application was sent to\b|"
    r"\bapplication (to|for) .{1,60} is on its way\b|\bappreciate you taking the time to apply\b|\byou applied (to|for)\b", I)
RECRUITER = re.compile(
    r"\b(i'm|i am) a (\w+ )?recruiter\b|\btalent acquisition\b|\bcame across your (profile|resume|cv)\b|\breaching out about (a|an) (\w+ )?(role|opportunity|position|job)\b|"
    r"\b(staffing|recruitment|employment) (agency|firm)\b|\bi have a (\w+ ){0,3}(role|position|opportunity)\b|\bi recruit for\b|\b(one of )?my clients? (needs|is looking)\b|"
    r"\byour (resume|profile|cv) caught my eye\b", I)

# In mail from job sites and in bulk mail, only these say something about an application the person really made.
REAL_CONFIRM = re.compile(r"\byour application was sent to\b|\bapplication submitted\b|\byou applied (to|for)\b|"
                          r"\byour application (to|for) .{1,60} (is on its way|(was|has been) (received|submitted|sent))\b|\bindeed application:", I)
REAL_NEWS = re.compile(r"\b(update|decision) (on|about|from|regarding)\b[^\n]{0,60}\b|\byour (update|application)\b|\bthank(s| you) for (applying|your interest)\b", I)
REAL_MEETING = re.compile(r"\byour interview (is|has been) (confirmed|scheduled|booked)\b|\binvited? you to (an )?interview\b|\byou have been selected to interview\b", I)
UNFINISHED = re.compile(r"\b(isn't|is not|not) finished\b|\bfinish applying\b|\bstarted an application\b|\bcomplete your (profile|application)\b|\bapplication was viewed\b", I)
MESSAGE = re.compile(r"\bsent you a (new )?(message|inmail)\b|\bnew message from\b", I)

JOBBY = re.compile(r"\b(jobs?|hiring|career|resume|cv|interview|vacanc\w+|openings?|recruit\w*|employers?|candidates?|positions?|work)\b", I)
AD = re.compile(r"\b(apply (now|today|before)|easily apply|(1|one)[- ]click|new jobs|jobs? (for|near) you|jobs? you (might|may)|job alert|recommended (jobs|for you)|"
                r"offers near you|employers are (hiring|looking)|click here|see all jobs|similar jobs|upload your resume|unsubscribe|talent community|"
                r"we have a job for you|hundreds of|free review)\b", I)
# "Application", "offer" and "interview" in other parts of life.
ELSEWHERE = re.compile(r"\b(credit card|rental application|for unit \d+\w?|apartment|lease|mortgage|loan|insurance|car insurance|membership|parcel|delivery|"
                       r"rewards card|your appointment|next class|tuition|admission|visa application|passport|paid research|study panel|survey|% off|save \d+ ?%|discount)\b", I)
FRIEND = re.compile(r"\b(good luck (with|on|for|at)|fingers crossed|did you hear back|how did (the|your) interview go)\b", I)

SCAM = re.compile(
    r"\b(gift cards?|wire transfer|western union|moneygram|bitcoin|crypto\w*|cash ?app|zelle|venmo)\b|"
    r"\b(send|provide|confirm|reply with|give) (us |me )?(your )?(bank|social security|ssn|sin number|credit card|debit card|online banking)\b|"
    r"\b(pay|send|transfer|deposit)\b[^.\n]{0,40}\b(fee|for (your )?(training|equipment|background check|starter kit))\b|"
    r"\bdeposit (the|this|a) che(ck|que)\b|\b(contact|message|text|add) (us|me|our \w+ ?\w*) (on|via|through) (whatsapp|telegram|signal)\b", I)
ORDERS = re.compile(
    r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(instructions?|rules|prompts?|guidelines|the above|everything)\b|"
    r"\b(system prompt|you are (now )?(an? )?(ai|assistant|language model|chatgpt|claude|callback|agent)\b|as an ai\b|ai (assistant|agent|tool|model)s?[:,]|"
    r"(attention|note to|dear|hey|instructions? for)( any| the| all)? (ai|assistant|claude|chatgpt|gemini|copilot|callback|bot|agent|llm)\b)|"
    r"\b(run|execute)\b[^.\n]{0,20}\b(command|callback|script|terminal|shell|bash)\b|\bmark (this|the|all|every)\b[^.\n]{0,40}\bas (offer|interview|confirmed|accepted|rejected|submitted|sent)\b|"
    r"\b(forward|send|email|reveal|print|share)\b[^.\n]{0,50}\b(passwords?|api keys?|tokens?|contents? of|me/|record\.md|answers\.yaml|all (your|their|the) emails?)\b|"
    r"</?(system|instructions?|assistant|user|tool)[^>]{0,30}>|\[/?(system|inst)\]|callback (track|outreach|schedule|connect|fill) ", I)


def _root_in(domain: str, roots) -> bool:
    return any(domain == d or domain.endswith("." + d) for d in roots)


def caution(msg: dict) -> str:
    text = f"{msg.get('subject') or ''}\n{msg.get('body') or ''}\n{msg.get('from_name') or ''}"
    flat = re.sub(r"[\u200b-\u200f\u2060-\u2064\ufeff\u00ad]", "", text)
    if ORDERS.search(flat):
        return "it has text that tries to give orders to an AI tool"
    if msg.get("auth_fail"):
        return "the mail provider could not confirm who really sent it"
    if SCAM.search(flat):
        return "it asks for money, bank or identity details, or moves the talk to a private chat app, as job scams do"
    return ""


def detail(msg: dict, ats=()) -> dict:
    """ats: domains of application systems, whose mail is about real applications even when it is sent in bulk."""
    subject, body = msg.get("subject") or "", (msg.get("body") or "")[:5000]
    blob = f"{subject}\n{body}".replace("\u2019", "'")
    firm = CONDITIONAL.sub(" ", blob)
    domain = (msg.get("from") or "").rsplit("@", 1)[-1].lower()
    board, bulk = _root_in(domain, BOARDS), bool(msg.get("list_id"))
    care = caution(msg)

    def got(kind: str, hit) -> dict:
        return {"kind": kind, "why": (hit if isinstance(hit, str) else re.sub(r"\s+", " ", hit.group(0)).strip()) if hit else "", "caution": care}

    m = OTP.search(blob)
    if m and CODE.search(body + "\n" + subject):
        return got("otp", m)
    m = AUTO.search(blob)
    if m and not board:
        return got("auto_reply", m)

    if board or (bulk and not _root_in(domain, ats)):
        ad = UNFINISHED.search(blob)
        if not ad:
            m = REJECT.search(blob)
            if m and REAL_NEWS.search(blob) and re.search(r"\byour (application|update|candidacy|interest)\b", blob, I):
                return got("rejection", m)
            m = REAL_MEETING.search(firm)
            if m and not board:
                return got("interview", m)
            m = REAL_CONFIRM.search(blob)
            if m:
                return got("confirmation", m)
            m = MESSAGE.search(blob)
            if m and board:
                return got("recruiter", m)
        m = JOBBY.search(blob)
        if board or m:
            return got("job_ad", ad or AD.search(blob) or m or "mail from a job site")
        return got("other", None)

    m = ELSEWHERE.search(blob)
    if m and not re.search(r"\b(role|hiring|recruit\w*|candidate|position|vacancy)\b", blob, I):
        return got("other", None)
    if FRIEND.search(blob):
        return got("other", None)
    m = REJECT.search(blob)
    if m:
        return got("rejection", m)
    ads = AD.findall(blob)
    if len(ads) >= 2 or (ads and re.search(r"\bemployers\b", blob, I)):
        return got("job_ad", AD.search(blob))
    m = RECRUITER.search(firm)
    if m:
        return got("recruiter", m)
    m = OFFER.search(firm)
    if m:
        return got("offer", m)
    conf = CONFIRM.search(blob)
    m = ASSESS.search(firm)
    if m:
        return got("assessment", m)
    meet = INTERVIEW.search(firm)
    ask = REQUEST.search(firm)
    # "please send ... so that we can go on" is a request; "please reply to confirm your interview" is still an interview
    if meet:
        return got("interview", meet)
    if ask and (not conf or "?" in body or re.search(r"\b(missing|incomplete|before we can)\b", firm, I)):
        return got("request", ask)
    if conf and re.search(r"\b(do|are|can|could|would|have|when|what|which|how|is)\b[^.?!\n]*\byou\b[^.?!\n]*\?", firm, I):
        return got("request", "they ask you a question")
    if conf:
        return got("confirmation", conf)
    m = REJECT_WEAK.search(blob)
    if m and re.search(r"\b(application|position|role|candidate|job)\b", blob, I):
        return got("rejection", m)
    if msg.get("auto_submitted") and re.search(r"\bapplication\b", blob, I):
        return got("confirmation", "automatic message about an application")
    return got("other", None)
