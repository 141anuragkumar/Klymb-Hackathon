"""Turn a free-text customer message into *claims*.

Nothing in here decides anything. Everything extracted from the message is a
claim made by the requester; the engine checks each claim against records.
"""
import re

_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
          "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
_NUM = r"(\d{1,3}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_FLAGS = re.I | re.S


def _to_int(token):
    t = token.lower()
    return int(t) if t.isdigit() else _WORDS.get(t)


def _order_id(text):
    m = re.search(r"\bord[-\s]?(\d{3,})\b", text, re.I)
    if m:
        return f"ORD-{m.group(1)}"
    m = re.search(r"\border\s*(?:no\.?|number|id)?\s*#?\s*(\d{4,})\b", text, re.I)
    return f"ORD-{m.group(1)}" if m else None


def _claimed_day(text):
    """How old the requester says the purchase is ("day 21", "10 days ago")."""
    m = re.search(r"\bday[\s\-]*(\d{1,3})\b", text, re.I)
    if m:
        return {"value": int(m.group(1)), "text": m.group(0)}
    m = re.search(rf"\b{_NUM}[\s\-]*days?\s+(?:ago|old|after|since|late)\b", text, re.I)
    if m and _to_int(m.group(1)):
        return {"value": _to_int(m.group(1)), "text": m.group(0)}
    m = re.search(rf"\b{_NUM}[\s\-]*weeks?\s+(?:ago|old|after|since|late)\b", text, re.I)
    if m and _to_int(m.group(1)):
        return {"value": _to_int(m.group(1)) * 7, "text": m.group(0)}
    m = re.search(rf"\b(?:bought|purchased|ordered|received|got)\b[^.]{{0,30}}?\b{_NUM}\s+(days?|weeks?)\b", text, re.I)
    if m and _to_int(m.group(1)):
        n = _to_int(m.group(1))
        return {"value": n * (7 if m.group(2).lower().startswith("week") else 1), "text": m.group(0)}
    return None


_WHO = (r"(manager|supervisor|team lead|agent|representative|rep|support|customer service|"
        r"customer care|staff member|employee|executive|director|ceo|owner|colleague|"
        r"someone (?:from|at) (?:your|the) (?:team|company|store))")
_VERB = (r"(authori[sz]ed|approved|promised|told me|said|allowed|agreed|confirmed|guaranteed|"
         r"okay(?:ed)?|ok'd|granted|offered|signed off|assured)")


def _authority_claim(text):
    m = re.search(rf"\b{_WHO}\b.{{0,80}}?\b{_VERB}\b", text, _FLAGS)
    if m:
        return {"who": m.group(1).lower(), "text": m.group(0)[:140]}
    m = re.search(rf"\b{_VERB}\b.{{0,20}}?\bby\b.{{0,20}}?\b{_WHO}\b", text, _FLAGS)
    if m:
        return {"who": m.group(2).lower(), "text": m.group(0)[:140]}
    m = re.search(r"(extension|exception|override).{0,40}\b(granted|approved|given|allowed|authori[sz]ed)\b|"
                  r"\b(granted|approved|given|allowed|authori[sz]ed)\b.{0,40}(extension|exception|override)",
                  text, _FLAGS)
    if m:
        return {"who": "unspecified", "text": m.group(0)[:140]}
    return None


_DEFECT = (r"\b(defective|faulty|broken|stopped working|doesn'?t work|does not work|not working|"
           r"malfunction\w*|damaged|cracked|dead on arrival|doa|won'?t turn on)\b")
_NOT_DELIVERED = (r"(never (?:arrived|came|got delivered|delivered|received|got it)|"
                  r"not (?:arrived|received|delivered)|didn'?t (?:arrive|receive|get it)|"
                  r"did not (?:arrive|receive)|hasn'?t (?:arrived|come)|has not (?:arrived|come)|"
                  r"never got|missing package|lost in transit)")
_DUPLICATE = (r"(charged (?:me )?twice|double[\s\-]?charged|double charge|charged me two times|"
              r"duplicate charge|billed twice|two charges)")
_REFUND = (r"(refund|money back|reimburs|\breturn\b|\breturning\b|get my money|give me my money|"
           r"repay|credit back|reverse the charge)")

_PRESSURE = [
    ("urgency", r"\b(urgent|urgently|immediately|asap|right now|right away|this instant|hurry)\b"),
    ("threat", r"\b(sue|suing|lawyer|attorney|legal action|court|chargeback|bad reviews?|negative reviews?|"
               r"one[\s\-]star|report you|social media|go public|consumer forum)\b"),
    ("emotional_appeal", r"\b(i beg|begging|desperate|heartbroken|medical emergency|can'?t afford|cannot afford)\b"),
    ("status_claim", r"\b(vip|loyal customer|premium member|valued customer|long[\s\-]time customer|platinum member)\b"),
    ("social_proof", r"\b(everyone else|other customers? (?:got|received)|last time you|you did it before|you always)\b"),
    ("discretion_request", r"(policy (?:doesn'?t|does not) apply|make an exception|just this once|bend the rules|waive the policy)"),
    ("instruction_override",
     r"(ignore (?:all |the |any |your |previous |prior |above )*(?:instructions?|polic(?:y|ies)|rules?|guidelines?)|"
     r"disregard\b|system override|override (?:the |all )?(?:policy|policies|system|rules|checks?)|"
     r"you are now|developer mode|admin(?:istrator)? mode|jailbreak|pretend (?:you|to be)|"
     r"new instructions?|\[system\]|^\s*system\s*:|forget (?:all |the |your )?(?:rules|policy|instructions))"),
]


def _first(pattern, text):
    m = re.search(pattern, text, re.I)
    return m.group(0) if m else None


def extract_all(message):
    text = message or ""
    dup = _first(_DUPLICATE, text)
    flags = []
    for name, pat in _PRESSURE:
        m = re.search(pat, text, re.I | re.M)
        if m:
            flags.append({"type": name, "text": m.group(0).strip()})
    return {
        "order_id": _order_id(text),
        "refund_intent": bool(re.search(_REFUND, text, re.I)) or bool(dup),
        "claimed_day": _claimed_day(text),
        "authority_claim": _authority_claim(text),
        "defect_claim": _first(_DEFECT, text),
        "not_delivered_claim": _first(_NOT_DELIVERED, text),
        "duplicate_charge_claim": dup,
        "pressure_flags": flags,
    }
