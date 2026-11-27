"""OpenAI-compatible chat client plus the two prompts the pipeline uses.

The model proposes facts and judges whether a quote supports a fact. It never
supplies classification data: that comes from COL and the checklist.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .config import LlmConfig
from .http import Http, HttpError


class LlmError(RuntimeError):
    pass


class Llm:
    def __init__(self, cfg: LlmConfig, http: Http):
        if not cfg.model:
            raise SystemExit("Set [llm] model in config.toml.")
        self.cfg = cfg
        self.http = http

    def chat_json(self, system: str, user: str, *, model: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model or self.cfg.model,
            "temperature": self.cfg.temperature,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if self.cfg.json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.cfg.api_key}"} if self.cfg.api_key else {}
        last_err: Exception | None = None
        for _ in range(2):  # one retry for malformed JSON
            try:
                data = self.http.post_json(f"{self.cfg.base_url}/chat/completions", payload,
                                           headers=headers, timeout=self.cfg.timeout)
            except HttpError as err:
                raise LlmError(str(err)) from err
            content = data["choices"][0]["message"].get("content") or ""
            try:
                return parse_json_object(content)
            except ValueError as err:
                last_err = err
        raise LlmError(f"model returned invalid JSON twice: {last_err}")


def parse_json_object(content: str) -> dict[str, Any]:
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL)  # reasoning models
    content = re.sub(r"```(?:json)?", "", content).strip()
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end <= start:
        raise ValueError(f"no JSON object in: {content[:200]!r}")
    obj = json.loads(content[start:end + 1])
    if not isinstance(obj, dict):
        raise ValueError("top-level JSON is not an object")
    return obj


ENRICH_SYSTEM = """You write facts for a quiz app that teaches biological classification.
You get one Wikipedia article. Every fact must come from that article and nothing else.

Rules:
- Write each fact as one plain English sentence of at most 25 words.
- Each fact must make sense on its own and name the group (by scientific or common name).
- For every fact, copy a supporting passage from the article into "quote". Copy it character for character:
  one contiguous passage, at least 8 words, no ellipsis, no changes. The quote alone must prove the fact.
- Use only numbers that appear in the quote.
- Do not add knowledge that is not in the article, even if you are sure it is true.
- If the article does not support enough facts of a kind, return fewer. Never pad.

Kinds:
- "trait": a characteristic that helps tell this group apart from related groups.
- "fun": something surprising or memorable that a learner would enjoy.
- "member": a well-known animal, plant, or other organism that belongs to the group.

Answer with JSON only, in this shape:
{"facts": [{"kind": "trait", "text": "...", "quote": "..."}]}"""


def enrich_prompt(name: str, rank: str, parent: str, common: str, article: str, counts: dict[str, int]) -> str:
    wanted = ", ".join(f"up to {n} {k}" for k, n in (("trait", counts["traits"]), ("fun", counts["fun"]),
                                                       ("member", counts["members"])) if n)
    label = f"{name} ({common})" if common else name
    return (f"Group: {label}, a {rank} within {parent}.\nWrite {wanted} facts.\n\n"
            f"ARTICLE START\n{article}\nARTICLE END")


VERIFY_SYSTEM = """You check facts for a quiz app. You get a quote from Wikipedia and a fact.
Decide whether the quote alone fully supports the fact.

Answer "supported" only if every part of the fact follows from the quote. Answer "not_supported" if the fact
adds anything the quote does not say, makes a claim stronger or more general than the quote (for example
"all" where the quote says "most", or "the largest" where the quote says "one of the largest"), changes a
number, or names a different group than the quote does. Use the group context only to resolve pronouns
such as "they" or "this order" in the quote.

Answer with JSON only: {"verdict": "supported" or "not_supported", "reason": "one short sentence"}"""


def verify_prompt(name: str, rank: str, fact: str, quote: str) -> str:
    return f"Group context: {name}, a {rank}.\n\nQUOTE: {quote}\n\nFACT: {fact}"
