"""What is removed from a note before it leaves your machine.

* A note with ``private: true`` or a ``private`` tag in its properties is never uploaded.
* ``%%private%% ... %%/private%%`` is cut out. Without the closing mark, everything after it is cut.
* A heading containing ``#private`` drops its whole section.
* Emails, phone numbers, card, Aadhaar and PAN numbers are masked. Only things with a recognisable
  shape: a sentence about your health or another person is not detected, so mark that private.

Standard library only: the vault's GitHub Action runs this.
"""
from __future__ import annotations

import re

BLOCK = re.compile(r"%%\s*private\s*%%.*?(?:%%\s*/\s*private\s*%%|\Z)", re.S | re.I)
HEADING = re.compile(r"^(#{1,6})\s")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
CARD = re.compile(r"(?<![\w-])(?:\d{4}([ -])\d{4}\1\d{4}\1\d{1,7}|3\d{3}[ -]\d{6}[ -]\d{5}|\d{13,19})(?![\w-])")
AADHAAR = re.compile(r"(?<![\w-])[2-9]\d{3}([ -])\d{4}\1\d{4}(?![\w-])")
PHONE = re.compile(r"(?<![\w-])(?:\+\d{1,3}[ -]?\d(?:[ -]?\d){7,11}|[6-9]\d{4}[ -]?\d{5})(?![\w-])")


def is_private(meta: dict) -> bool:
    tags = meta.get("tags") or []
    tags = tags.split() if isinstance(tags, str) else tags
    return str(meta.get("private", "")).lower() in ("true", "yes", "1") or any(
        str(t).lstrip("#").lower() == "private" for t in tags)


def strip_private(text: str) -> str:
    kept, level = [], 0
    for line in BLOCK.sub("", text).splitlines():
        heading = HEADING.match(line)
        if level and heading and len(heading.group(1)) <= level:
            level = 0
        if not level and heading and "#private" in line.lower():
            level = len(heading.group(1))
        if not level:
            kept.append(line)
    return "\n".join(kept)


def _luhn(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()][::-1]
    total = sum(digits[0::2]) + sum(sum(divmod(2 * d, 10)) for d in digits[1::2])
    return total % 10 == 0


def mask(text: str) -> str:
    text = EMAIL.sub("[email]", text)
    text = PAN.sub("[id number]", text)
    text = CARD.sub(lambda m: "[card number]" if _luhn(m.group(0)) else m.group(0), text)
    text = AADHAAR.sub("[id number]", text)
    return PHONE.sub("[phone]", text)


def mask_value(value):
    """Mask every string (and long number) inside a note's properties."""
    if isinstance(value, dict):
        return {k: mask_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_value(v) for v in value]
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, int) and not isinstance(value, bool) and mask(str(value)) != str(value):
        return mask(str(value))
    return value
