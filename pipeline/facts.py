"""Stages 5 and 6: propose facts with the model, then verify each one.

A fact passes verification only if all checks pass:
1. The quote appears in the article (string match, see textmatch.py).
2. Every number in the fact appears in the quote.
3. The fact is short and not empty.
4. A second model call judges that the quote supports the fact.
"""

from __future__ import annotations

import hashlib
import sys
from typing import Any, Callable

from .llm import ENRICH_SYSTEM, VERIFY_SYSTEM, Llm, LlmError, enrich_prompt, verify_prompt
from .textmatch import check_fact

KINDS = {"trait", "fun", "member"}


def fact_id(taxon: str, kind: str, text: str, quote: str) -> str:
    return hashlib.sha1(f"{taxon}\n{kind}\n{text}\n{quote}".encode()).hexdigest()[:10]


def propose(llm: Llm, taxon: dict[str, Any], article: dict[str, Any], counts: dict[str, int],
            max_chars: int) -> list[dict[str, Any]]:
    text = article["text"]
    if len(text) > max_chars:
        cut = text[:max_chars]
        text = cut[: cut.rfind("\n") if cut.rfind("\n") > max_chars // 2 else max_chars]
    parent = next((c["name"] for c in reversed(taxon["classification"]) if c["name"] != taxon["name"]),
                  "the tree of life")
    common = (taxon.get("common_names") or [""])[0]
    out = llm.chat_json(ENRICH_SYSTEM, enrich_prompt(taxon["name"], taxon["rank"], parent, common, text, counts))
    facts = []
    for f in out.get("facts", []):
        if not isinstance(f, dict):
            continue
        kind = str(f.get("kind", "")).strip().lower()
        text_ = str(f.get("text", "")).strip()
        quote = str(f.get("quote", "")).strip()
        if kind not in KINDS or not text_:
            continue
        facts.append({"id": fact_id(taxon["name"], kind, text_, quote), "kind": kind, "text": text_, "quote": quote})
    return facts


def verify(llm: Llm, taxon: dict[str, Any], fact: dict[str, Any], article_text: str,
           verifier_model: str | None) -> dict[str, Any]:
    problems = check_fact(fact["text"], fact["quote"], article_text)
    judge: dict[str, Any] = {}
    if not problems:  # only spend a model call on facts that passed the cheap checks
        try:
            out = llm.chat_json(VERIFY_SYSTEM, verify_prompt(taxon["name"], taxon["rank"], fact["text"], fact["quote"]),
                                model=verifier_model or None)
            verdict = str(out.get("verdict", "")).strip().lower()
            judge = {"verdict": verdict, "reason": str(out.get("reason", ""))}
            if verdict != "supported":
                problems.append(f"verifier: {judge['reason'] or verdict or 'no verdict'}")
        except LlmError as err:
            problems.append(f"verifier failed: {err}")
    return {**fact, "passed": not problems, "problems": problems, "judge": judge}


def run_over_taxa(names: list[str], done: dict[str, Any], force: bool,
                  work: Callable[[str], Any], save: Callable[[], None]) -> None:
    """Run `work` per taxon, skip finished ones, and save after each so a crash loses one taxon at most."""
    todo = [n for n in names if force or n not in done]
    for i, name in enumerate(todo, 1):
        print(f"  [{i}/{len(todo)}] {name}", file=sys.stderr, flush=True)
        try:
            done[name] = work(name)
        except LlmError as err:
            print(f"    model error, skipped: {err}", file=sys.stderr)
            continue
        save()
