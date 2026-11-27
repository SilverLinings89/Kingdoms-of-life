"""Deterministic checks. No model is involved here, so these checks cannot hallucinate."""

from __future__ import annotations

import re
import unicodedata

_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
                         "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u00ab": '"', "\u00bb": '"',
                         "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u00a0": " "})

MIN_QUOTE_CHARS = 25
MAX_FACT_WORDS = 40


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES)
    text = re.sub(r"\s+", " ", text)
    return text.strip().lower()


def quote_in_text(quote: str, text: str) -> bool:
    q = normalize(quote).rstrip(".")
    return len(q) >= MIN_QUOTE_CHARS and q in normalize(text)


_NUM = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def numbers(text: str) -> set[str]:
    """Numbers in a text, with thousands separators removed: '1,400' and '1400' compare equal."""
    found = set()
    for m in _NUM.findall(unicodedata.normalize("NFKC", text)):
        n = m.rstrip(",").replace(",", "")
        if "." in n:
            n = n.rstrip("0").rstrip(".")
        found.add(n)
    return found


def numbers_supported(fact: str, quote: str) -> list[str]:
    """Return numbers in the fact that do not appear in the quote. Empty means the check passed."""
    return sorted(numbers(fact) - numbers(quote))


def check_fact(fact: str, quote: str, article_text: str) -> list[str]:
    """Return problems found by the deterministic checks. An empty list means the fact passed."""
    problems = []
    if "..." in quote or "\u2026" in quote:
        problems.append("quote contains an ellipsis, so it is not one contiguous passage")
    elif len(normalize(quote)) < MIN_QUOTE_CHARS:
        problems.append(f"quote is shorter than {MIN_QUOTE_CHARS} characters")
    elif not quote_in_text(quote, article_text):
        problems.append("quote does not appear in the article")
    missing = numbers_supported(fact, quote)
    if missing:
        problems.append(f"numbers not in the quote: {', '.join(missing)}")
    if len(fact.split()) > MAX_FACT_WORDS:
        problems.append(f"fact is longer than {MAX_FACT_WORDS} words")
    if not fact.strip():
        problems.append("fact is empty")
    return problems
