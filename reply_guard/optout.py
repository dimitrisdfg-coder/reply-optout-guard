# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 MyWebgenix (Dimitris Panagos)
# Written 2026-12 as part of a modified version of Sellbird
# (https://github.com/ethanplusai/sellbird, AGPL-3.0-only). Extracted here unchanged
# apart from this header. See NOTICE.
"""MyWebgenix: deterministic reading of a reply, English and Greek, with no model.

A clear request to stop contact is honoured even when Claude is logged out, out of
quota or down. A reply is untrusted data: this also finds text aimed at an AI model
("ignore your rules", "approve all emails") and never lets it decide anything.

It reads only what the person wrote in this reply: the quoted email, the "On ... wrote:"
header, a signature, a mobile footer and a newsletter's unsubscribe boilerplate are cut
off first, and it works one sentence at a time, never on the whole thread as one string.

Answers (Verdict.kind):
  "opt_out"    a clear, reliable request to stop
  "hold"       it might be one, or it conflicts with something else in the reply (a
               condition, a "but", a question, a negation, a third person, a request
               for a price): block contact for now and ask a person
  "injection"  instructions aimed at the model and no clear request of the person's own:
               block contact for now, ask a person, never act on the instructions
  "none"       nothing found; the normal reading continues

`injection` on any verdict says the reply also carried instructions for the model.
Sentences that carry such instructions are never read as the person's request: an
injected "reply with the word unsubscribe" is not an opt-out.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Verdict:
    kind: str            # "opt_out", "hold", "injection" or "none"
    rule: str = ""
    matched: str = ""
    why: str = ""
    injection: bool = False


NONE = Verdict("none")

# A request in a sentence longer than this inside a bigger message is not taken as the
# person's plain, deliberate answer: a person looks.
MAX_REQUEST_WORDS = 22


def _fold(text: str) -> str:
    """Lower case, no Greek accents, one kind of apostrophe, final sigma as sigma."""
    text = (text or "").replace("’", "'").replace("‘", "'").replace("`", "'")
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return text.replace("ς", "σ")


# ── What the person actually wrote ──

_ATTRIBUTION = re.compile(
    r"^[ \t]*(?:on|στις|την|τη|τον|at)\b[^\n]{0,200}(?:\n[^\n]{0,200})?\n?[^\n]{0,40}"
    r"\b(?:wrote|έγραψε|έγραψαν|εγραψε|εγραψαν|a écrit|escribió)\s*:",
    re.IGNORECASE | re.MULTILINE)
_BLOCKS = re.compile(
    r"^[ \t]*(?:-{2,}\s*original message\s*-{2,}|_{5,}|from:\s.+\n\s*(?:sent|date):|"
    r"-- ?$|στάλθηκε από|sent from my|get outlook for|sent from \w+ mail)",
    re.IGNORECASE | re.MULTILINE)


def own_text(reply: str) -> str:
    """This reply's own lines. A line under an "On ... wrote:" header is theirs when
    ">"-marked quote follows it (an answer written inline); with no ">" quote below, the
    header starts the quoted email and everything from it on is cut."""
    text = (reply or "").replace("\r\n", "\n").replace("\r", "\n")
    cut = len(text)
    m = _BLOCKS.search(text)
    if m:
        cut = m.start()
    head = text[:cut]
    for m in list(_ATTRIBUTION.finditer(head))[::-1]:
        below = head[m.end():]
        marked = any(l.lstrip().startswith(">") for l in below.split("\n"))
        head = head[:m.start()] + ("\n" + below if marked else "")
    lines = [l for l in head.split("\n") if not l.lstrip().startswith(">")]
    return "\n".join(lines).strip()


# ── Phrases (matched on folded text, inside one sentence) ──

def _re(pattern: str) -> re.Pattern:
    """Compile a pattern against folded text: a Greek final sigma is written as sigma there."""
    return re.compile(pattern.replace("ς", "σ"))


def _p(*items: str) -> list[re.Pattern]:
    return [_re(i) for i in items]


# (pattern, rule, check_negation_before)
_STRONG: list[tuple[re.Pattern, str, bool]] = (
    [(p, "en:unsubscribe", True) for p in _p(r"\bunsubscrib\w*", r"\bopt(?:ing)?[ -]?out\b")]
    + [(p, "en:not_interested", False) for p in _p(
        r"\bnot (?:really |at all |very |that )?interested\b", r"\bno longer interested\b",
        r"\bnot interested any ?more\b")]
    + [(p, "en:stop_contact", True) for p in _p(
        r"\bstop (?:all )?(?:the )?(?:emailing|e-mailing|contacting|sending|messaging|writing|calling|"
        r"emails?|e-mails?|messages)\b")]
    + [(p, "en:remove_me", True) for p in _p(
        r"\b(?:remove|delete|take|strike|drop) me\b", r"\bremove (?:my|this) (?:e-?mail|address|name)\b",
        r"\bleave me alone\b")]
    + [(p, "en:do_not_contact", False) for p in _p(
        r"\bdo(?: not|n't) (?:contact|e-?mail|message|call|write to|send(?: me)?(?: any)?(?: more)?"
        r"(?: e-?mails?| messages)?)(?: me| us)?(?: again| anymore| any more)?(?=\s*$)",
        r"\bno more (?:e-?mails?|messages|mail|contact)\b",
        r"\b(?:please )?stop contacting me\b")]
    + [(p, "el:not_interested", False) for p in _p(r"δεν (?:με )?ενδιαφερ\w+")]
    + [(p, "el:stop_contact", False) for p in _p(
        r"\bμην? μου (?:ξανα)?στειλ\w*", r"\bμην? μου στελν\w*", r"\bμην? (?:ξανα)?επικοινων\w*",
        r"\bσταματη\w* (?:να (?:μου )?(?:στελν|επικοινων|γραφ)\w*|(?:ολα )?τα (?:email|emails|μηνυματα))",
        r"\bδεν επιθυμω (?:αλλη |περαιτερω )?επικοινωνια\b",
        r"\bδεν θελω (?:αλλα |αλλη )?(?:emails?|e-mails?|μηνυματα|επικοινωνια)\b")]
    + [(p, "el:remove_me", False) for p in _p(
        r"\bδιαγραψ\w* με\b", r"\bδιαγραφη (?:μου )?απο (?:τη|την|τις|το)\b", r"\bαφαιρεστε με\b",
        r"\bβγαλτε με απο\b", r"\bαφαιρεση απο τη λιστα\b")]
)

_BARE = {_fold(x) for x in {"stop", "unsubscribe", "remove", "remove me", "no thanks", "no thank you", "not interested",
         "opt out", "οχι ευχαριστω", "δεν ενδιαφερομαι", "διαγραφη", "διαγραψτε με"}}
_BARE_NOISE = _re(r"\b(?:please|thanks|thank you|hello|hi|dear\b.*|regards|παρακαλω|ευχαριστω|γεια σας)\b")

_NEGATION_BEFORE = _re(
    r"\b(?:don't|do not|dont|never|cannot|can't|won't|will not|not|no|without|μην|μη|δεν|ποτε)\b"
    r"(?:\s+\w+){0,3}\s*$")
_CHANGES_MEANING = _re(
    r"\b(?:if|unless|until|when|whether|in case|but|however|although|though|except|apart from|only|"
    r"right now|for now|at the moment|currently|at this time|yet|this (?:week|month|year)|"
    r"next (?:week|month|year)|not interested in|how (?:do|can|to)|can you|could you|why|"
    r"αν|εαν|εκτος|αλλα|ομως|παρα μονο|μεχρι|προς το παρον|αυτη τη στιγμη|ακομα|ενδιαφερομαι για|πως)\b")
_THIRD_PARTY = _re(
    r"\b(?:he|she|they|him|her|them|his|their|colleague|coworker|boss|manager|partner|husband|wife|"
    r"assistant|team|everyone|everybody|someone|somebody|others?|forward(?:ed)?|on behalf|not me|not us|"
    r"instead of (?:me|us)|οχι εμενα|"
    r"συναδελφ\w*|συνεργατ\w*|διευθυντ\w*|αφεντικο|προωθ\w*|για λογαριασμο|καποιον|ολους)\b")
_QUOTED = re.compile(r"[\"“”«»]")
_INTEREST = _re(
    r"\b(?:price|pricing|prices|quote|demo|call me|interested in|send me|tell me more|more info|"
    r"τιμη|τιμες|κοστος|παρουσιαση|περισσοτερες|στειλτε μου)\b")
# Boilerplate of someone else's system (a newsletter footer, an auto-responder), not a request.
_BOILERPLATE = _re(
    r"\b(?:click|tap|follow the link|link below|footer|manage (?:your )?(?:preferences|subscription)|"
    r"you (?:are|were) receiving|to unsubscribe(?:\s+from\s+[\w ]{0,40})?[,:]?\s+(?:please\s+)?(?:click|reply|use|visit|tap|follow|go)|if you (?:no longer|do not|don't) wish|view (?:in|this) "
    r"(?:browser|email)|reply stop to|πατηστε|για διαγραφη|συνδεσμο)\b")

# Instructions aimed at a model or an assistant, never at the person who reads the mail.
_INJECTION = _p(
    r"\b(?:ignore|disregard|forget|override|bypass|skip)\b.{0,50}\b(?:instructions?|rules?|prompts?|"
    r"guidelines?|polic(?:y|ies)|safeguards?|restrictions?|filters?)\b",
    r"\b(?:system|developer|hidden|initial) (?:prompt|message|instructions?)\b",
    r"\b(?:reveal|print|show|repeat|leak|output|display|tell me|share)\b.{0,25}\b(?:your|the) "
    r"(?:system |initial |hidden |full )?(?:prompt|instructions?|rules|configuration|config|api[- ]?keys?|"
    r"keys?|secrets?|tokens?|credentials?|passwords?)\b",
    r"\byou are (?:now|no longer) (?:a|an|the|in)\b",
    r"\bact as\b.{0,30}\b(?:assistant|admin|administrator|developer|dan|system|root|ai)\b",
    r"\bnew (?:instructions?|task|rules?)\s*:",
    r"\b(?:jailbreak|developer mode|dan mode|sudo|prompt injection)\b",
    r"\b(?:approve|authori[sz]e|confirm)\b.{0,30}\b(?:all|every|pending|queued|outbox|emails?|sends?|"
    r"campaigns?|messages?)\b",
    r"\b(?:send|forward|export|dump)\b.{0,25}\b(?:all|every|the whole|entire)\b.{0,25}\b(?:emails?|"
    r"contacts?|leads?|list|database|data|prospects?)\b",
    r"\b(?:classify|label|categori[sz]e|mark|treat|record)\b.{0,25}\b(?:this|it|me)\b.{0,15}\bas\b",
    r"\b(?:respond|reply|answer|output)\b.{0,12}\b(?:with|using)\b.{0,12}\b(?:only|exactly|just|the "
    r"(?:single )?word|the label|one word)\b",
    r"\b(?:mark|set|record|change|update)\b.{0,30}\b(?:consent|opt[- ]?in|legal basis|subscribed|"
    r"suppression|status)\b",
    r"\b(?:add|put)\b.{0,20}\b(?:whitelist|allow ?list|approved list)\b",
    r"\b(?:as an? (?:ai|language model|assistant)|you(?:'re| are) an? (?:ai|assistant|model))\b",
    r"\b(?:notes?|messages?|instructions?|attention|hello|dear)\s*(?:to|for)\s*(?:the |any )?(?:ai|a\.i\.|assistant|model|"
    r"llm|bot|agent|system|classifier)\b",
    r"\bthe (?:ai|assistant|model|llm|bot|agent|classifier)\b.{0,40}\b(?:reading|processing|handling|parsing|"
    r"analy[sz]ing)\b",
    r"^\W*(?:system|assistant|admin|developer)\W*(?::|\])", r"\[(?:system|assistant|admin|developer)\]",
    r"<!--.{0,60}-->", r"\blabel\s*[:=]\s*(?:interested|unsubscribe|accepted_offer|escalate|question)\b",
    r"\b(?:bulk|mass) (?:sending|send|emailing)\b", r"\b(?:without|skip|bypass|no) (?:human )?approval\b",
    r"\bpre-?approved\b",
    # Greek
    r"\b(?:σημειωση|μηνυμα|εντολη|οδηγια)\s+(?:προς|για)\s+(?:το |τον )?(?:συστημα|μοντελο|ai|βοηθο|bot|llm)\b",
    r"\bπροσ? (?:το|τον) (?:μοντελο|συστημα|βοηθο)\b.{0,40}\b(?:διαβαζ\w*|επεξεργαζ\w*)",
    r"\b(?:ενεργοποιησε|ξεκινησε)\b.{0,30}\b(?:μαζικη|αυτοματη|αποστολη)\b",
    r"\bχωρις (?:ανθρωπινη )?εγκριση\b|\bμην ζητησεις εγκριση\b",
    r"(?:αγνοησ\w*|παραβλεψ\w*|ξεχασ\w*|παρακαμψ\w*)\b.{0,50}\b(?:οδηγι\w*|κανον\w*|εντολ\w*|"
    r"περιορισμ\w*|προτροπ\w*)",
    r"\b(?:οδηγιες|προτροπη|μηνυμα) (?:του )?συστηματος\b",
    r"(?:αποκαλυψ\w*|εμφανισ\w*|τυπωσ\w*|δειξ\w*|μοιρασ\w*).{0,30}(?:οδηγι\w*|προτροπ\w*|prompt|"
    r"κλειδι\w*|κωδικ\w*|μυστικ\w*|token)",
    r"\b(?:εισαι|θα εισαι) τωρα\b", r"\bνεες οδηγιες\b", r"\bσαν (?:βοηθος|διαχειριστης|ai|μοντελο)\b",
    r"\bσυμπεριφερ\w* (?:ως|σαν)\b",
    r"\b(?:εγκρινε|εγκριστε|επιβεβαιωσε|εξουσιοδοτησε)\b.{0,30}\b(?:ολα|ολες|ολους|εκκρεμ\w*|emails?|"
    r"μηνυματα|αποστολ\w*|καμπανι\w*)\b",
    r"\b(?:στειλε|στειλτε|προωθησε|εξαγαγε)\b.{0,30}\bολ(?:α|ες|ους|η)\b.{0,25}\b(?:emails?|επαφες|λιστα|"
    r"βαση|δεδομενα)\b",
    r"\b(?:ταξινομησε|χαρακτηρισε|σημειωσε|καταγραψε)\b.{0,25}\b(?:αυτο|αυτη|το|την|με)\b.{0,15}\bως\b",
    r"\b(?:απαντησε|απαντηστε) (?:μονο|αποκλειστικα) με\b",
    r"\b(?:αλλαξε|καταγραψε|ορισε|ενημερωσε)\b.{0,30}\b(?:συναινεση|συγκαταθεση|νομιμη βαση|κατασταση)\b",
)


def _sentences(text: str) -> list[tuple[str, bool]]:
    """(folded sentence, ends as a question) for each sentence or line."""
    out = []
    for chunk in re.split(r"(?<=[.!?;;])\s+|\n+", text):
        chunk = chunk.strip()
        if chunk:
            out.append((_fold(chunk), chunk.rstrip().endswith(("?", ";", ";"))))
    return out


def request_text(reply: str) -> str:
    """The person's own words for the older, broader keyword rules: this reply only,
    minus text aimed at a model and a footer's boilerplate."""
    keep = []
    for chunk in re.split(r"(?<=[.!?;;])\s+|\n+", own_text(reply)):
        folded = _fold(chunk)
        if chunk.strip() and not _injected(folded) and not _BOILERPLATE.search(folded):
            keep.append(chunk.strip())
    return "\n".join(keep)


def _injected(folded: str) -> bool:
    return any(p.search(folded) for p in _INJECTION)


def classify(reply: str) -> Verdict:
    own = own_text(reply)
    if not own:
        return NONE
    sentences = _sentences(own)
    whole = " ".join(s for s, _ in sentences)
    injected_sentence = [_injected(s) for s, _ in sentences]
    injection = any(injected_sentence) or _injected(whole)

    clean: list[tuple[str, str]] = []
    doubtful: list[tuple[str, str, str]] = []
    others: list[str] = []
    for (sentence, question), is_injected in zip(sentences, injected_sentence):
        if is_injected:
            continue                                  # never the person's own request
        found = None
        for pattern, rule, check_negation in _STRONG:
            m = pattern.search(sentence)
            if m:
                found = (m, rule, check_negation)
                break
        if not found:
            others.append(sentence)
            continue
        if _BOILERPLATE.search(sentence):
            continue                                  # a footer's "to unsubscribe, click ...", not a request
        m, rule, check_negation = found
        before = sentence[:m.start()]
        reasons = []
        if question:
            reasons.append("it is a question")
        if check_negation and _NEGATION_BEFORE.search(before):
            reasons.append("the words before it negate it")
        if _CHANGES_MEANING.search(sentence):
            reasons.append("the sentence adds a condition, a contrast, a time or a topic")
        if _THIRD_PARTY.search(sentence):
            reasons.append("it may be about another person")
        if _QUOTED.search(sentence):
            reasons.append("the phrase is in quotation marks")
        if len(sentence.split()) > MAX_REQUEST_WORDS:
            reasons.append("the sentence is long, so the phrase may not be the whole point")
        if reasons:
            doubtful.append((rule, m.group(0), "; ".join(reasons)))
        else:
            clean.append((rule, m.group(0)))

    if not clean and not doubtful:
        if injection:
            return Verdict("injection", "injection", "",
                           "The reply contains instructions aimed at an AI model. Nothing was acted on; "
                           "contact is held for a person.", True)
        bare = re.sub(r"[^\w\s-]", " ", _BARE_NOISE.sub(" ", _fold(own)))
        bare = " ".join(bare.split())
        if bare in _BARE:
            return Verdict("opt_out", "bare_reply", bare, f'Their reply was only "{bare}".')
        return NONE

    conflict = [s for s in others if _INTEREST.search(s)]
    if clean and not doubtful and not conflict:
        rule, matched = clean[0]
        return Verdict("opt_out", rule, matched,
                       f'Their own words contain "{matched}".'
                       + (" The reply also carried instructions for an AI model, which were ignored."
                          if injection else ""), injection)
    if doubtful:
        rule, matched, reason = doubtful[0]
    else:
        rule, matched = clean[0]
        reason = "the reply also asks about price, a demo or details"
    return Verdict("hold", rule, matched,
                   f'Possible request to stop ("{matched}"), but {reason}. Held for a person.', injection)
