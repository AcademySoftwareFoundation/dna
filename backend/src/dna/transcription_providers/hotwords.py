"""Turn DNA's glossaries into hotwords for a Whisper-based transcriber.

Whisper mishears production shorthand ("comp" as "count", "roto" as
"Naruto"). Passing the glossary terms as hotwords biases it toward them. Only
the terms are sent, not their definitions: Whisper takes about 220 tokens of
hints and silently cuts the rest, so space goes to as many terms as possible.
"""

import re

# Whisper truncates hotwords at roughly 220 tokens. Production terms such as
# shot codes cost more tokens per character than prose, so stay well under.
MAX_HOTWORDS_CHARS = 500

# A glossary line with no definition is kept only if it reads like a term.
_MAX_BARE_TERM_CHARS = 40

# "term: definition", "term - definition" (also en/em dashes), "term = ...".
# A hyphen only separates when spaced, so "digi-doubles" stays whole.
_SEPARATOR = re.compile(r":\s|\s[-\u2013\u2014=]\s|\t")
_BULLET = re.compile(r"^(?:[-*\u2022]\s+|\d+[.)]\s+)")


def glossary_terms(text: str) -> list[str]:
    """Extract the terms from free-text glossary content, in order."""
    terms: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        line = _BULLET.sub("", line)
        match = _SEPARATOR.search(line)
        if match:
            term = line[: match.start()]
        elif line.endswith(":"):
            term = line[:-1]
        elif len(line) <= _MAX_BARE_TERM_CHARS:
            term = line
        else:
            continue
        term = term.strip(" \t\"'`*_")
        # Commas separate hotwords, so a term cannot contain one.
        if term and "," not in term and len(term) <= _MAX_BARE_TERM_CHARS:
            terms.append(term)
    return terms


def build_hotwords(
    glossary_project: str = "",
    glossary_global: str = "",
    max_chars: int = MAX_HOTWORDS_CHARS,
) -> str | None:
    """Return a comma-separated hotword string, or ``None`` if there are no terms.

    Project terms come first: they are the ones Whisper is least likely to
    know, so they are the last to be cut when the budget runs out.
    """
    chosen: list[str] = []
    seen: set[str] = set()
    used = 0
    for term in glossary_terms(glossary_project) + glossary_terms(glossary_global):
        key = term.casefold()
        if key in seen:
            continue
        cost = len(term) + (2 if chosen else 0)
        if used + cost > max_chars:
            continue
        seen.add(key)
        chosen.append(term)
        used += cost
    return ", ".join(chosen) or None
