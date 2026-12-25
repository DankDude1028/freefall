"""Tells talk apart from work, for the few cases that must not wait for or depend on the model.

The model decides whether an ordinary message is a question or a task (see `reply` in the prompt).
This module only covers what has to be instant and certain: stopping, holding, answering an
approval, and "are you there?" while a task is running.
"""

from __future__ import annotations

from collections import Counter
import re
from urllib.parse import quote_plus

_POLITE = r"(?:\s+(?:please|now|thanks|thank you|freefall|for now|it|that|this|the task|everything|there|right there))*"
_LEAD = r"(?:(?:ok|okay|no|hey|please|actually|just|wait|freefall|oh|um|uh)\s+)*"

_STOP_RE = re.compile(
    rf"{_LEAD}(?:stop|cancel|abort|quit it|never ?mind|forget (?:it|that|about it)|knock it off|that'?s enough|"
    rf"(?:stop|quit) (?:doing|working|what you'?re doing).{{0,24}}){_POLITE}"
)
_HOLD_RE = re.compile(
    rf"{_LEAD}(?:wait|hold on|hold up|hang on|pause|(?:give me |just )?(?:a|one) (?:sec|second|minute|moment)|not yet){_POLITE}"
)
_RESUME_RE = re.compile(
    rf"{_LEAD}(?:continue|resume|go on|go ahead|carry on|keep going|i'?m done|you can (?:continue|go on|keep going)){_POLITE}"
)
_STATUS_RE = re.compile(
    rf"{_LEAD}(?:(?:are )?you (?:still )?(?:there|alive|working|awake|with me|stuck|frozen)|still (?:there|working|going)|hello|hey|hi|"
    r"how'?s it (?:going|coming)(?: along)?|how is it going|(?:what'?s|what is) (?:the )?(?:status|progress|happening|going on)|"
    r"what are you doing|are you (?:done|finished|almost done|nearly done)(?: yet)?|(?:is it )?(?:done|finished)(?: yet)?|"
    rf"how (?:much longer|long(?: will (?:it|this) take)?)|any (?:progress|update|luck)){_POLITE}"
)

_YES_WORDS = set(
    "yes yeah yep yup sure ok okay confirm confirmed approve approved go ahead do it proceed please send that's thats fine good "
    "right correct looks perfect absolutely definitely thanks thank you for me allow run delete pay that this".split()
)
_YES_START = set("yes yeah yep yup sure ok okay confirm confirmed approve approved go do proceed absolutely definitely perfect".split())
_NO_WORDS = set(
    "no nope nah cancel stop deny denied abort dont don't do not it that this send delete run pay please never mind nevermind "
    "wait hold on thanks thank you forget about just actually way".split()
)
_NO_START = set("no nope nah cancel stop deny abort dont don't never nevermind forget wait hold".split())
_ASKS_RE = re.compile(r"(?:what|why|who|whom|which|where|when|how|is|are|does|did|will|would|should|can|could)\b|.*\?\s*$", re.S)

_QUESTION_RE = re.compile(
    r"\W*(?:(?:hey|hi|hello|ok|okay|so|and|well|um|uh|freefall|quick question|cool|thanks)\W+)*"
    r"(?:what|what'?s|why|who|who'?s|whom|whose|which|where|where'?s|how|how'?s|"
    r"when'?s|when(?=\s+(?:is|are|was|were|do|does|did|will|can|should)\b)|"
    r"(?:is|are|am|was|were|does|did|has|had|should|isn'?t|aren'?t|doesn'?t|didn'?t)|"
    r"(?:will|would|can|could)(?=\s+(?!you\b)\w)|(?:do|have|don'?t)(?=\s+(?:i|we|they|people|these|those|any)\b)|"
    r"do you (?:know|think|remember|see|like|have)|can you (?:tell me|explain|see|hear)|"
    r"tell me (?:what|why|who|which|where|when|how|if|about)|any idea|i wonder|i'?m wondering|i was wondering|"
    r"tell me an?|explain|define|describe|summari[sz]e|translate|convert \d|read (?:this|it|that) (?:to|for) me|"
    r"help me (?:understand|decide|choose|think)|"
    r"(?:give|suggest|recommend)(?: me)? (?:an?|some|\d+|one|two|three|four|five|ten|a few)\b[^.]*\b"
    r"(?:names?|ways?|ideas?|reasons?|tips?|examples?|synonyms?|words?|recipes?|facts?|jokes?|suggestions?|titles?|questions?|quotes?)|"
    r"flip a coin|roll a (?:die|dice)|pick a (?:number|card|color))\b",
    re.I,
)
_OFFER_RE = re.compile(
    r"\b(?:look (?:that|it|this) up|search (?:for|the web|online|engine)|find (?:that|it|out) (?:online|for you)|check (?:online|the web)|"
    r"(?:real[- ]time|live|current|up[- ]to[- ]date|latest) (?:information|data|news|results?|updates?)|web search|browse)\b",
    re.I,
)
# Telling Freefall something, not asking for work: "I was going to buy it but…", "don't change anything, I'm just looking".
_REMARK_RE = re.compile(
    r"\W*(?:i (?:was (?:going|about) to|wanted to|would have|used to|almost|nearly|tried|might|may|think|guess|hope|wish|feel|love|hate)|"
    r"(?:don'?t|do not) (?:do|delete|click|touch|open|change|send|buy|close) (?:any|every)thing)\b",
    re.I,
)
# "Shorter", "why?", "another one": about the answer Freefall just gave.
_REDO_RE = re.compile(
    r"(?:(?:ok|okay|no|now|and|but|please|make (?:it|that)|say (?:it|that)|can you)\s+)*"
    r"(?:(?:a (?:bit|little)|much|even|way)\s+)?(?:shorter|longer|simpler|funnier|nicer|again|repeat (?:it|that)|more(?: detail(?:s)?| info)?|"
    r"another(?: one)?|one more|(?:in )?(?:plain|simple) (?:english|words)|in (?:english|spanish|french|german|italian|portuguese)|"
    r"explain(?: (?:it|that|more|why))?|elaborate|go on|really|you sure|seriously|like what|such as|for example|and|so)(?:\s+please)?"
)
_GO_RE = re.compile(
    r"\W*(?:(?:hey|yo|ok|okay|please|now|freefall|can you|could you)\s+)*(?:go to|open(?: up)?|pull up|bring up|visit|take me to|load)\s+"
    r"(?:the\s+|my\s+)?([\w. ]+?)(?:\s+(?:website|site|page|folder|please|for me|now))*\W*",
    re.I,
)
_ON_YOUTUBE_RE = re.compile(
    r"\W*(?:(?:can you|could you|please)\s+)*(?:find|search(?: for)?|look up|look for|show me)\s+(?:me\s+)?(.{2,80}?)\s+on\s+(?:youtube|you tube)\W*",
    re.I,
)
_DODGE_RE = re.compile(
    r"(?:I'?m sorry,? (?:but )?|Sorry,? (?:but )?|You asked .{0,20}but )?(?:I (?:can'?t|cannot|don'?t|do not|am unable|can see)\b.{0,60}"
    r"\b(?:see|tell|show|summari[sz]e|have|know|find|access)|(?:What|Who|Which|Where) (?:item|place|location|are you|is it|do you)\b)",
    re.I,
)
# Worded like a question, meant as a request: "why don't you open Spotify", "how about we close this".
_REQUEST_RE = re.compile(
    r"\b(?:why don'?t (?:you|we)|how about (?:you|we|opening|closing|playing|turning)|what about (?:opening|closing|playing|turning)|"
    r"(?:do|would) you mind|(?:can|could|would|will) you(?! (?:tell me|explain|see|hear))|are you able to|do you think you (?:can|could)|i need you to|go ahead)\b",
    re.I,
)
_VERB = (
    r"(?:open|launch|start|play|pause|close|click|press|type|write|search|find|go to|turn|switch|set|add|delete|remove|send|reply|"
    r"copy|paste|save|move|rename|download|scroll|show me|put|make|create|pick|choose|select|fix|do it|buy|order|book)"
)
# A question with a job attached: "which one is cheaper? add it to my cart".
_THEN_ACT_RE = re.compile(rf"(?:[?.!,;]|\b(?:and|then|so))\s+(?:(?:and|then|please|also|now|just|go|ahead)\s+)*{_VERB}\b", re.I)
_VAGUE_RE = re.compile(
    r"\W*(?:please\s+)?(?:delete|remove|send|close|move|rename|fix|change|share|post|buy|cancel|undo|archive|submit)\s+"
    r"(?:it|this|that|them|these|those)(?:\s+(?:to|for|with)\s+(?:him|her|them))?(?:\s+please)?\W*",
    re.I,
)
_CLAIM_RE = re.compile(
    r"\bI(?:'ve| have|'ll have)?\s+(?:just |now |already |successfully )*"
    r"(?:opened|closed|clicked|turned|switched|sent|deleted|removed|added|archived|saved|copied|typed|moved|renamed|created|"
    r"searched|started|launched|set|changed|enabled|disabled|played|submitted|updated)\b|"
    r"^\W*(?:done|all set|all done|completed)\b|"
    r"\b(?:has been|have been|is now|are now)\s+(?:successfully\s+)?(?:opened|closed|turned|switched|sent|deleted|removed|added|"
    r"archived|saved|copied|moved|renamed|created|enabled|disabled|on|off|open)\b",
    re.I,
)


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s']", " ", text.lower().replace("’", "'")).split())


def is_stop(text: str) -> bool:
    return bool(_STOP_RE.fullmatch(_plain(text)))


def is_hold(text: str) -> bool:
    return bool(_HOLD_RE.fullmatch(_plain(text)))


def is_resume(text: str) -> bool:
    return bool(_RESUME_RE.fullmatch(_plain(text)))


def is_status_question(text: str) -> bool:
    return bool(_STATUS_RE.fullmatch(_plain(text)))


def is_question(text: str) -> bool:
    """A question to be answered with words. Requests and questions with a job attached do not count."""
    text = text.replace("’", "'")
    return bool(_QUESTION_RE.match(text)) and not _REQUEST_RE.search(text) and not _THEN_ACT_RE.search(text)


def is_remark(text: str) -> bool:
    text = text.replace("’", "'")
    return bool(_REMARK_RE.match(text)) and not _THEN_ACT_RE.search(text)


def is_noun_question(text: str) -> bool:
    """"Bitcoin price?" A short phrase with a question mark that does not start with a command word."""
    text = text.strip()
    return (
        text.endswith("?")
        and len(text) <= 60
        and not _REQUEST_RE.search(text)
        and not _THEN_ACT_RE.search(text)
        and not re.match(rf"\W*(?:(?:can|could|will|would) you|please|{_VERB})\b", text, re.I)
    )


# Any word that could be an order. Without one, "square root of 144" can only be a question.
_ANY_ORDER_RE = re.compile(
    rf"\b(?:{_VERB}|please|get|go|give|take|bring|use|run|stop|cancel|clear|check|mark|archive|enable|disable|increase|decrease|raise|lower|"
    r"zoom|maximi[sz]e|minimi[sz]e|resize|sort|filter|sign|log|submit|upload|export|print|install|update|refresh|reload|mute|unmute|skip|"
    r"replace|insert|add|undo|redo|enter|fill|dismiss|accept|decline|share|post|like|follow|subscribe|unsubscribe|join|leave|call|message|"
    r"email|text|remind|remember|look|look up|pull|fire|hit|tap|drag|expand|collapse|toggle|swap|convert|need|want|connect|disconnect|"
    r"restart|kill|lock|empty|format|highlight|note|schedule|volume|brightness)\b",
    re.I,
)
_FACT_PHRASE_RE = re.compile(r"\b(?:of|in|about|percent|per)\b(?!\s+(?:them|it|those|these|that|this|here|there)\b)|%", re.I)


def is_bare_question(text: str) -> bool:
    """"Square root of 144" or "temperature in Phoenix": asks for a fact without a question word."""
    return len(text) <= 80 and bool(_FACT_PHRASE_RE.search(text)) and not _ANY_ORDER_RE.search(text)


def is_about_last_answer(text: str) -> bool:
    return bool(_REDO_RE.fullmatch(_plain(text)))


def direct_destination(text: str) -> dict[str, str] | None:
    """The one obvious way to reach a named site or user folder, when that is all that was asked."""
    from freefall.voice.speculative import KNOWN_SITES

    m = _ON_YOUTUBE_RE.fullmatch(text)
    if m:
        return {"op": "open_url", "url": f"https://www.youtube.com/results?search_query={quote_plus(m[1])}"}
    m = _GO_RE.fullmatch(text)
    if not m:
        return None
    name = m[1].strip().lower()
    if name in KNOWN_SITES:
        return {"op": "open_url", "url": KNOWN_SITES[name]}
    if name in ("downloads", "documents", "desktop", "pictures", "videos", "music"):
        return {"op": "open_app", "name": name} if name != "music" or "folder" in text.lower() else None
    if re.fullmatch(r"(?:[a-z0-9-]+\.)+(?:com|org|net|gov|edu|io|co|uk|tv|dev|app|me|us|ca)", name):
        return {"op": "open_url", "url": f"https://{name}"}
    return None


def is_vague(text: str) -> bool:
    """"Delete it" with nothing said before: worth asking which one."""
    return bool(_VAGUE_RE.fullmatch(text))


def approval_answer(text: str) -> str:
    """Read an answer to "may I?" as "yes", "no", "question" or "change".

    Only a plain yes approves. "Yes, but make it 5" and "no, say 5 instead" are both changes, so
    nothing goes ahead on a sentence that asks for something different.
    """
    words = _plain(text).split()
    if not words:
        return "question"
    if words[0] in _YES_START and set(words) <= _YES_WORDS:
        return "yes"
    if words[:2] in (["send", "it"], ["looks", "good"], ["that's", "fine"], ["please", "do"]) and set(words) <= _YES_WORDS:
        return "yes"
    if words[0] in _NO_START and set(words) <= _NO_WORDS:
        return "no"
    if _ASKS_RE.match(text.strip().lower()) and words[0] not in _NO_START:
        return "question"
    return "change"


def claims_action(reply: str) -> bool:
    """True when a reply says something was done, which must be backed by a real action."""
    return bool(_CLAIM_RE.search(reply))


def says_finished(reply: str) -> bool:
    return bool(re.search(r"\b(?:task|goal|request)\b.{0,40}\b(?:complete|completed|done|finished)\b|\balready (?:been )?\w+ed\b", reply, re.I))


def offers_to_search(reply: str) -> bool:
    """"I can look that up for you" is not an answer. Freefall should just look it up."""
    return bool(_OFFER_RE.search(reply))


_FILLER = set("um uh umm uhh er hmm so like the a an and but well or then i to of".split())


def is_unfinished(text: str) -> bool:
    """"Um, so like the" is someone still thinking, or a half-heard sentence. There is nothing to act on."""
    words = _plain(text).split()
    return len(words) >= 2 and set(words) <= _FILLER


def is_dodge(reply: str) -> bool:
    return bool(_DODGE_RE.match(reply))


def plain_step(step: str) -> str:
    """Drop the internal labels: 'Click #6 [btn] "Send"' reads better as 'Click "Send"'."""
    return re.sub(r"(?:#\d+ )?\[\w+\] |#\d+ ", "", step).rstrip(".")


def is_echo(heard: str, spoken: str) -> bool:
    """True when the microphone picked up Freefall's own voice rather than the person."""
    h, s = _plain(heard).split(), Counter(_plain(spoken).split())
    if not h or not s:
        return False
    shared = sum((Counter(h) & s).values())
    if len(h) <= 2:  # "yes" and "no" are too short to judge by overlap, so require the exact phrase
        return " ".join(h) == _plain(spoken)
    return shared / len(h) >= 0.75
