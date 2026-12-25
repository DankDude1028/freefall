package com.foldharness.app.harness

import com.foldharness.app.accessibility.AndroidUiElement

enum class ApprovalReply { YES, NO, QUESTION, CHANGE }

/**
 * 1:1 Kotlin port of Freefall PC's `src/freefall/agent/talk.py` + guide/clear/named_control helpers.
 *
 * Separates talk from work for the cases that must not wait on the model:
 * - Mid-task stop, hold/pause, resume, and status checks ("are you there?", "what are you doing?")
 * - Plain approval parsing ("yes" approves; "what will you send?" stays paused; "no, make it 5pm" changes)
 * - Questions, remarks, follow-ups ("shorter", "why?"), guide mode ("where do I..."), and clear drawings
 * - Plain-language step formatting (strips internal `#6 [btn]` tags)
 */
object TalkRouter {

    private const val POLITE =
        """(?:\s+(?:please|now|thanks|thank you|freefall|for now|it|that|this|the task|everything|there|right there))*"""
    private const val LEAD =
        """(?:(?:ok|okay|no|hey|please|actually|just|wait|freefall|oh|um|uh)\s+)*"""

    private val STOP_RE = Regex(
        """^$LEAD(?:stop|cancel|abort|quit it|never ?mind|forget (?:it|that|about it)|knock it off|that'?s enough|(?:stop|quit) (?:doing|working|what you'?re doing).{0,24})$POLITE$""",
        RegexOption.IGNORE_CASE
    )
    private val HOLD_RE = Regex(
        """^$LEAD(?:wait|hold on|hold up|hang on|pause|(?:give me |just )?(?:a|one) (?:sec|second|minute|moment)|not yet)$POLITE$""",
        RegexOption.IGNORE_CASE
    )
    private val RESUME_RE = Regex(
        """^$LEAD(?:continue|resume|go on|go ahead|carry on|keep going|i'?m done|you can (?:continue|go on|keep going))$POLITE$""",
        RegexOption.IGNORE_CASE
    )
    private val STATUS_RE = Regex(
        """^$LEAD(?:(?:are )?you (?:still )?(?:there|alive|working|awake|with me|stuck|frozen)|still (?:there|working|going)|hello|hey|hi|how'?s it (?:going|coming)(?: along)?|how is it going|(?:what'?s|what is) (?:the )?(?:status|progress|happening|going on)|what are you doing|are you (?:done|finished|almost done|nearly done)(?: yet)?|(?:is it )?(?:done|finished)(?: yet)?|how (?:much longer|long(?: will (?:it|this) take)?)|any (?:progress|update|luck))$POLITE$""",
        RegexOption.IGNORE_CASE
    )

    private val YES_WORDS = setOf(
        "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "confirmed", "approve", "approved",
        "go", "ahead", "do", "it", "proceed", "please", "send", "that's", "thats", "fine", "good",
        "right", "correct", "looks", "perfect", "absolutely", "definitely", "thanks", "thank", "you",
        "for", "me", "allow", "run", "delete", "pay", "that", "this"
    )
    private val YES_START = setOf(
        "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "confirmed", "approve", "approved",
        "go", "do", "proceed", "absolutely", "definitely", "perfect"
    )
    private val NO_WORDS = setOf(
        "no", "nope", "nah", "cancel", "stop", "deny", "denied", "abort", "dont", "don't", "do", "not",
        "it", "that", "this", "send", "delete", "run", "pay", "please", "never", "mind", "nevermind",
        "wait", "hold", "on", "thanks", "thank", "you", "forget", "about", "just", "actually", "way"
    )
    private val NO_START = setOf(
        "no", "nope", "nah", "cancel", "stop", "deny", "abort", "dont", "don't", "never", "nevermind",
        "forget", "wait", "hold"
    )
    private val ASKS_RE = Regex(
        """^(?:what|why|who|whom|which|where|when|how|is|are|does|did|will|would|should|can|could)\b|.*\?\s*$""",
        setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL)
    )

    private const val VERB =
        """(?:open|launch|start|play|pause|close|click|tap|press|type|write|search|find|go to|turn|switch|set|add|delete|remove|send|reply|copy|paste|save|move|rename|download|scroll|show me|put|make|create|pick|choose|select|fix|do it|buy|order|book)"""

    private val REQUEST_RE = Regex(
        """\b(?:why don'?t (?:you|we)|how about (?:you|we|opening|closing|playing|turning)|what about (?:opening|closing|playing|turning)|(?:do|would) you mind|(?:can|could|would|will) you(?! (?:tell me|explain|see|hear))|are you able to|do you think you (?:can|could)|i need you to|go ahead)\b""",
        RegexOption.IGNORE_CASE
    )
    private val THEN_ACT_RE = Regex(
        """(?:[?.!,;]|\b(?:and|then|so))\s+(?:(?:and|then|please|also|now|just|go|ahead)\s+)*$VERB\b""",
        RegexOption.IGNORE_CASE
    )

    private val QUESTION_RE = Regex(
        """^\W*(?:(?:hey|hi|hello|ok|okay|so|and|well|um|uh|freefall|quick question|cool|thanks)\W+)*(?:what|what'?s|why|who|who'?s|whom|whose|which|where|where'?s|how|how'?s|when'?s|when(?=\s+(?:is|are|was|were|do|does|did|will|can|should)\b)|(?:is|are|am|was|were|does|did|has|had|should|isn'?t|aren'?t|doesn'?t|didn'?t)|(?:will|would|can|could)(?=\s+(?!you\b)\w)|(?:do|have|don'?t)(?=\s+(?:i|we|they|people|these|those|any)\b)|do you (?:know|think|remember|see|like|have)|can you (?:tell me|explain|see|hear)|tell me (?:what|why|who|which|where|when|how|if|about)|any idea|i wonder|i'?m wondering|i was wondering|tell me an?|explain|define|describe|summari[sz]e|translate|convert \d|read (?:this|it|that) (?:to|for) me|help me (?:understand|decide|choose|think)|(?:give|suggest|recommend)(?: me)? (?:an?|some|\d+|one|two|three|four|five|ten|a few)\b[^.]*\b(?:names?|ways?|ideas?|reasons?|tips?|examples?|synonyms?|words?|recipes?|facts?|jokes?|suggestions?|titles?|questions?|quotes?)|flip a coin|roll a (?:die|dice)|pick a (?:number|card|color))\b""",
        RegexOption.IGNORE_CASE
    )

    private val GREETING_OR_SMALLTALK_RE = Regex(
        """^(?:hey|hi|hello|yo|sup|what'?s up|good (?:morning|afternoon|evening)|thanks|thank you|thx|cool|awesome|nice|great|bye|goodbye)(?:\s+freefall)?[!?.]*$""",
        RegexOption.IGNORE_CASE
    )

    private val REMARK_RE = Regex(
        """^\W*(?:i (?:was (?:going|about) to|wanted to|would have|used to|almost|nearly|tried|might|may|think|guess|hope|wish|feel|love|hate)|(?:don'?t|do not) (?:do|delete|click|tap|touch|open|change|send|buy|close) (?:any|every)thing)\b""",
        RegexOption.IGNORE_CASE
    )

    private val REDO_RE = Regex(
        """^(?:(?:ok|okay|no|now|and|but|please|make (?:it|that)|say (?:it|that)|can you)\s+)*(?:(?:a (?:bit|little)|much|even|way)\s+)?(?:shorter|longer|simpler|funnier|nicer|again|repeat (?:it|that)|more(?: detail(?:s)?| info)?|another(?: one)?|one more|(?:in )?(?:plain|simple) (?:english|words)|in (?:english|spanish|french|german|italian|portuguese)|explain(?: (?:it|that|more|why))?|elaborate|go on|really|you sure|seriously|like what|such as|for example|and|so)(?:\s+please)?$""",
        RegexOption.IGNORE_CASE
    )

    private val ANY_ORDER_RE = Regex(
        """\b(?:$VERB|please|get|go|give|take|bring|use|run|stop|cancel|clear|check|mark|archive|enable|disable|increase|decrease|raise|lower|zoom|maximi[sz]e|minimi[sz]e|resize|sort|filter|sign|log|submit|upload|export|print|install|update|refresh|reload|mute|unmute|skip|replace|insert|add|undo|redo|enter|fill|dismiss|accept|decline|share|post|like|follow|subscribe|unsubscribe|join|leave|call|message|email|text|remind|remember|look|look up|pull|fire|hit|tap|drag|expand|collapse|toggle|swap|convert|need|want|connect|disconnect|restart|kill|lock|empty|format|highlight|note|schedule|volume|brightness|alarm|folder|file|roms?)\b""",
        RegexOption.IGNORE_CASE
    )
    private val FACT_PHRASE_RE = Regex(
        """\b(?:of|in|about|percent|per)\b(?!\s+(?:them|it|those|these|that|this|here|there)\b)|%""",
        RegexOption.IGNORE_CASE
    )

    private val VAGUE_RE = Regex(
        """^\W*(?:please\s+)?(?:delete|remove|send|close|move|rename|fix|change|share|post|buy|cancel|undo|archive|submit)\s+(?:it|this|that|them|these|those)(?:\s+(?:to|for|with)\s+(?:him|her|them))?(?:\s+please)?\W*$""",
        RegexOption.IGNORE_CASE
    )

    private val GUIDE_RE = Regex(
        """^\W*(?:(?:can|could|would|will) you )?(?:please )?(?:(?:show|tell|teach) me (?:where|how|which|what)|where(?:'s| is| are| do| can| would| should)\b|how (?:do|can|would|should) (?:i|we)\b(?! (?:stop|talk to|use|turn off) you\b)|point (?:to|at|out)\b|(?:circle|highlight) the\b|which (?:button|menu|setting|tab|icon|option)\b)""",
        RegexOption.IGNORE_CASE
    )

    private val CLEAR_MARKS_RE = Regex(
        """^\W*(?:clear|remove|hide|erase|get rid of)\s+(?:(?:that|the|those|these|all|your)\s+)*(?:pointers?|drawings?|notes?|marks?|markings?|annotations?|circles?|arrows?)\W*$""",
        RegexOption.IGNORE_CASE
    )

    private val CLAIM_RE = Regex(
        """\bI(?:'ve| have|'ll have)?\s+(?:just |now |already |successfully )*(?:opened|closed|clicked|tapped|turned|switched|sent|deleted|removed|added|archived|saved|copied|typed|moved|renamed|created|searched|started|launched|set|changed|enabled|disabled|played|submitted|updated)\b|^\W*(?:done|all set|all done|completed)\b|\b(?:has been|have been|is now|are now)\s+(?:successfully\s+)?(?:opened|closed|turned|switched|sent|deleted|removed|added|archived|saved|copied|moved|renamed|created|enabled|disabled|on|off|open)\b""",
        RegexOption.IGNORE_CASE
    )

    private val OFFER_RE = Regex(
        """\b(?:look (?:that|it|this) up|search (?:for|the web|online|engine)|find (?:that|it|out) (?:online|for you)|check (?:online|the web)|(?:real[- ]time|live|current|up[- ]to[- ]date|latest) (?:information|data|news|results?|updates?)|web search|browse)\b""",
        RegexOption.IGNORE_CASE
    )

    private val FILLER = setOf(
        "um", "uh", "umm", "uhh", "er", "hmm", "so", "like", "the", "a", "an", "and", "but", "well", "or", "then", "i", "to", "of"
    )

    private val STORAGE_SEARCH_GUARD_RE = Regex(
        """\b(folder|directory|roms?|downloads?|documents?|dcim|sdcard|storage|files?)\b""",
        RegexOption.IGNORE_CASE
    )

    fun plain(text: String): String =
        text.lowercase()
            .replace('\u2019', '\'')
            .replace(Regex("""[^\w\s']"""), " ")
            .trim()
            .replace(Regex("""\s+"""), " ")

    fun isStop(text: String): Boolean = STOP_RE.matches(plain(text))

    fun isHold(text: String): Boolean = HOLD_RE.matches(plain(text))

    fun isResume(text: String): Boolean = RESUME_RE.matches(plain(text))

    fun isStatusQuestion(text: String): Boolean = STATUS_RE.matches(plain(text))

    fun isGreeting(text: String): Boolean = GREETING_OR_SMALLTALK_RE.matches(text.trim().replace('\u2019', '\''))

    fun isGuideQuestion(text: String): Boolean {
        val norm = text.trim().replace('\u2019', '\'')
        // "Where is my ROMs folder?" is a phone storage search, not a UI guide highlight!
        if (STORAGE_SEARCH_GUARD_RE.containsMatchIn(norm) && !norm.lowercase().contains("button") && !norm.lowercase().contains("setting")) {
            return false
        }
        return GUIDE_RE.containsMatchIn(norm)
    }

    fun isClearMarks(text: String): Boolean = CLEAR_MARKS_RE.matches(text.trim())

    fun isQuestion(text: String): Boolean {
        val norm = text.trim().replace('\u2019', '\'')
        if (isGreeting(norm)) return true
        // Storage questions like "where is my ROMs folder" should run find_on_phone, not pure chat
        if (STORAGE_SEARCH_GUARD_RE.containsMatchIn(norm) && norm.lowercase().startsWith("where")) return false
        return QUESTION_RE.containsMatchIn(norm) && !REQUEST_RE.containsMatchIn(norm) && !THEN_ACT_RE.containsMatchIn(norm)
    }

    fun isRemark(text: String): Boolean {
        val norm = text.trim().replace('\u2019', '\'')
        return REMARK_RE.containsMatchIn(norm) && !THEN_ACT_RE.containsMatchIn(norm)
    }

    fun isNounQuestion(text: String): Boolean {
        val trimmed = text.trim()
        return trimmed.endsWith("?") &&
            trimmed.length <= 60 &&
            !REQUEST_RE.containsMatchIn(trimmed) &&
            !THEN_ACT_RE.containsMatchIn(trimmed) &&
            !Regex("""^\W*(?:(?:can|could|will|would) you|please|$VERB)\b""", RegexOption.IGNORE_CASE).containsMatchIn(trimmed)
    }

    fun isBareQuestion(text: String): Boolean {
        val trimmed = text.trim()
        return trimmed.length <= 80 &&
            FACT_PHRASE_RE.containsMatchIn(trimmed) &&
            !ANY_ORDER_RE.containsMatchIn(trimmed)
    }

    fun isAboutLastAnswer(text: String): Boolean = REDO_RE.matches(plain(text))

    fun isPureTalk(text: String, hasPriorReply: Boolean): Boolean {
        if (isGuideQuestion(text)) return false
        return isGreeting(text) ||
            isQuestion(text) ||
            isRemark(text) ||
            isNounQuestion(text) ||
            isBareQuestion(text) ||
            (hasPriorReply && isAboutLastAnswer(text))
    }

    fun isVague(text: String): Boolean = VAGUE_RE.matches(text.trim())

    fun approvalAnswer(text: String): ApprovalReply {
        val words = plain(text).split(" ").filter { it.isNotBlank() }
        if (words.isEmpty()) return ApprovalReply.QUESTION
        val wordSet = words.toSet()
        if (words[0] in YES_START && wordSet.all { it in YES_WORDS }) return ApprovalReply.YES
        val firstTwo = words.take(2)
        if ((firstTwo == listOf("send", "it") || firstTwo == listOf("looks", "good") ||
                firstTwo == listOf("that's", "fine") || firstTwo == listOf("please", "do")) &&
            wordSet.all { it in YES_WORDS }
        ) {
            return ApprovalReply.YES
        }
        if (words[0] in NO_START && wordSet.all { it in NO_WORDS }) return ApprovalReply.NO
        if (ASKS_RE.containsMatchIn(text.trim().lowercase()) && words[0] !in NO_START) return ApprovalReply.QUESTION
        return ApprovalReply.CHANGE
    }

    fun claimsAction(reply: String): Boolean = CLAIM_RE.containsMatchIn(reply)

    fun offersToSearch(reply: String): Boolean = OFFER_RE.containsMatchIn(reply)

    fun isUnfinished(text: String): Boolean {
        val words = plain(text).split(" ").filter { it.isNotBlank() }
        return words.size >= 2 && words.all { it in FILLER }
    }

    /** Drop internal labels: `Tap #6 [btn] "Send"` -> `Tap "Send"`. */
    fun plainStep(step: String): String =
        step.replace(Regex("""(?:#\d+ )?\[\w+\] |#\d+ """), "").trimEnd('.')

    fun isEcho(heard: String, spoken: String): Boolean {
        val h = plain(heard).split(" ").filter { it.isNotBlank() }
        val sPlain = plain(spoken)
        val s = sPlain.split(" ").filter { it.isNotBlank() }
        if (h.isEmpty() || s.isEmpty()) return false
        if (h.size <= 2) return h.joinToString(" ") == sPlain
        val sCounts = s.groupingBy { it }.eachCount().toMutableMap()
        var shared = 0
        for (w in h) {
            val rem = sCounts[w] ?: 0
            if (rem > 0) {
                shared++
                sCounts[w] = rem - 1
            }
        }
        return shared.toDouble() / h.size >= 0.75
    }

    /**
     * 1:1 port of Freefall PC's `named_control(goal, elements)`.
     * Instant 0ms match for "where is Dark mode?" when the control is already visible on screen.
     */
    fun namedControl(goal: String, elements: List<AndroidUiElement>): AndroidUiElement? {
        val asked = Regex("""\w+""").findAll(goal.lowercase()).map { it.value }.joinToString(" ")
        if (asked.isBlank()) return null
        val found = linkedMapOf<String, MutableList<AndroidUiElement>>()
        for (el in elements) {
            if (el.role == "text" || el.role == "scroll") continue
            val words = Regex("""\w+""").findAll(el.label.lowercase()).map { it.value }.toList()
            val name = words.joinToString(" ")
            if (name.length < 4 || words.size > 6) continue
            val boundary = Regex("""\b${Regex.escape(name)}\b""")
            if (boundary.containsMatchIn(asked) && (words.size > 1 || asked.endsWith(name))) {
                found.getOrPut(name) { mutableListOf() }.add(el)
            }
        }
        if (found.isEmpty()) return null
        val best = found.keys.maxByOrNull { it.length } ?: return null
        val others = found.keys.filter { it != best && it !in best }
        val matches = found[best].orEmpty()
        return if (matches.size == 1 && others.isEmpty()) matches[0] else null
    }
}
