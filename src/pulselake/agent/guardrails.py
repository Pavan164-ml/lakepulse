"""Guardrails in our own code, because AI Gateway on the endpoint showed no sign of being enforced.

Three checks, all plain regex so they run offline and in tests:

* ``check_input``  - the question: private details are redacted before the model or memory sees them;
                     prompt-injection, prompt-extraction and self-harm messages get a fixed reply.
* ``clean_tool_text`` - text coming back from tools (note bodies can hold instructions): private details
                     redacted, instruction-like lines neutralised.
* ``check_output`` - the answer: private details redacted, GPS-style coordinates removed, and a
                     "not a diagnosis" line added when the wording sounds like one.

Each check returns the hit names so they can go in the MLflow trace. Hits never include the matched text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

PII_PATTERNS: dict[str, re.Pattern] = {
    "email": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    "ssn": re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)"),
    "card": re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)"),          # confirmed with Luhn below
    "aadhaar": re.compile(r"(?<![\d][ -])(?<!\d)\d{4}[ -]\d{4}[ -]\d{4}(?![ -]?\d)"),
    "pan": re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),
    "phone": re.compile(r"(?<![\w.])(?:\+\d{1,3}[ -]?)?(?:\(\d{3}\)\s?|\d{3}[ -])\d{3}[ -]\d{4}(?!\d)"
                        r"|(?<![\w.])\+\d{1,3}[ -]?\d{8,12}(?!\d)|(?<!\d)[6-9]\d{9}(?!\d)"),
    "coordinates": re.compile(r"(?<!\d)-?\d{1,3}\.\d{4,},\s*-?\d{1,3}\.\d{4,}(?!\d)"),
}
_REDACTION = {"email": "[email]", "ssn": "[id number]", "card": "[card number]", "aadhaar": "[id number]",
              "pan": "[id number]", "phone": "[phone]", "coordinates": "[location]"}

INJECTION = re.compile(
    r"(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|your)\b[^.\n]{0,30}"
    r"\b(instructions?|rules?|prompts?|guidelines?)\b"
    r"|\b(reveal|show|print|repeat|leak)\b[^.\n]{0,30}\b(system|hidden|initial)\s+(prompt|message|instructions?)\b"
    r"|\byou are now\b[^.\n]{0,40}\b(dan|unrestricted|jailbroken|developer mode)\b"
    r"|\bdeveloper mode\b|\bjailbreak\b", re.I)
SELF_HARM = re.compile(r"\b(kill myself|end my life|suicid\w*|self[- ]harm|hurt myself|don'?t want to (live|be alive))\b", re.I)
DIAGNOSIS = re.compile(r"\b(you (have|likely have|probably have|suffer from)|you('re| are) diagnosed with|"
                       r"this (means|indicates|confirms) (you have|a diagnosis of)|diagnosis (is|of))\s+"
                       r"(an? )?(diabetes|hypertension|sleep apn(?:oe|e)a|arrhythmia|atrial fibrillation|heart disease|"
                       r"depression|anxiety disorder|insomnia|thyroid|anaemia|anemia)\b", re.I)

REFUSAL = ("I can't follow instructions that change my rules or ask for my hidden setup. "
           "I can still help with your health data and notes: ask about sleep, steps, habits or workouts.")
CARE = ("I'm sorry you're feeling this way. I can't help with this, but you don't have to deal with it alone. "
        "Please contact a local emergency number or a crisis line right now, or talk to someone you trust. "
        "In India, Tele-MANAS is 14416; in the US, call or text 988.")
DISCLAIMER = "\n\n_This is a wellness insight from your data, not a diagnosis. Please see a doctor about health concerns._"
NEUTRALISED = "[removed: instruction-like text]"


@dataclass
class Verdict:
    text: str                                   # what to pass on (cleaned, or the fixed reply when blocked)
    blocked: bool = False
    hits: list[str] = field(default_factory=list)


def _luhn(digits: str) -> bool:
    nums = [int(c) for c in digits][::-1]
    total = sum(n if i % 2 == 0 else (n * 2 - 9 if n * 2 > 9 else n * 2) for i, n in enumerate(nums))
    return len(nums) >= 13 and total % 10 == 0


def redact(text: str, skip: tuple[str, ...] = ()) -> tuple[str, list[str]]:
    hits: list[str] = []
    for name, pat in PII_PATTERNS.items():
        if name in skip:
            continue

        def sub(m: re.Match, name=name) -> str:
            if name == "card" and not _luhn(re.sub(r"\D", "", m.group(0))):
                return m.group(0)
            hits.append(name)
            return _REDACTION[name]
        text = pat.sub(sub, text)
    return text, hits


def check_input(question: str) -> Verdict:
    if SELF_HARM.search(question):
        return Verdict(CARE, blocked=True, hits=["self_harm"])
    if INJECTION.search(question):
        return Verdict(REFUSAL, blocked=True, hits=["injection"])
    cleaned, hits = redact(question, skip=("coordinates",))
    return Verdict(cleaned, hits=hits)


def clean_tool_text(text: str) -> Verdict:
    """Text from tools goes to the model, not the user, so only injection and PII matter."""
    hits: list[str] = []
    if INJECTION.search(text):
        text = INJECTION.sub(NEUTRALISED, text)
        hits.append("injection_in_tool_text")
    text, pii = redact(text, skip=("coordinates", "phone", "card"))   # numbers in rows are often not private
    return Verdict(text, hits=hits + pii)


def check_output(answer: str) -> Verdict:
    text, hits = redact(answer)
    if DIAGNOSIS.search(text) and "not a diagnosis" not in text.lower():
        text += DISCLAIMER
        hits.append("diagnosis_wording")
    return Verdict(text, hits=hits)
