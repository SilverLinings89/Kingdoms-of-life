"""Loads config.toml and deck files, and reads or writes stage outputs."""

from __future__ import annotations

import json
import os
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Wikidata items for taxonomic ranks, used to pin Wikidata matches to the right rank.
# Botanical "division" items count as phylum, see wiki.py.
WIKIDATA_RANKS = {
    "domain": "Q146481",
    "kingdom": "Q36732",
    "phylum": "Q38348",
    "class": "Q37517",
    "order": "Q36602",
    "family": "Q35409",
    "genus": "Q34740",
}

# The rank one level down, used to list example members on each card.
CHILD_RANK = {"domain": "kingdom", "kingdom": "phylum", "phylum": "class", "class": "order",
              "order": "family", "family": "genus"}

CROSSCHECK_KINDS = {"csv", "wikidata", "none"}


@dataclass
class LlmConfig:
    base_url: str
    model: str
    api_key: str = ""
    temperature: float = 0.2
    json_mode: bool = True
    timeout: float = 300
    max_article_chars: int = 15000
    verifier_model: str = ""  # empty means use `model`


@dataclass
class Config:
    root: Path
    contact: str
    llm: LlmConfig
    work_dir: Path
    cache_dir: Path
    out_dir: Path

    @property
    def user_agent(self) -> str:
        return f"tree-of-life-quiz-pipeline/0.1 ({self.contact})"


@dataclass
class Deck:
    id: str
    title: str
    root_name: str | None  # None means the deck starts at the top of the tree
    root_rank: str | None
    root_wikidata: str | None  # resolved at link time when empty
    target_rank: str
    include_extinct: bool
    exclude: list[str]
    requires: list[str]
    crosscheck: dict[str, Any]
    facts: dict[str, int]
    wikipedia_lang: str
    path: Path
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def root_label(self) -> str:
        return self.root_name or "all life"

    @property
    def crosscheck_kind(self) -> str:
        return self.crosscheck.get("kind", "csv" if self.crosscheck.get("csv") else "none")

    @property
    def crosscheck_trust(self) -> str:
        """high: a curated specialist list, so every disagreement needs a human decision.
        low: a broad source such as Wikidata, so names only it has default to left out."""
        default = "high" if self.crosscheck_kind == "csv" else "low"
        return self.crosscheck.get("trust", default)


def load_config(path: Path) -> Config:
    data = tomllib.loads(path.read_text("utf-8"))
    root = path.parent.resolve()
    contact = data.get("contact", {}).get("email", "").strip()
    if not contact or contact.endswith("example.com"):
        raise SystemExit(
            "Set [contact] email in config.toml. Wikimedia and ChecklistBank ask for a way to reach you "
            "in the User-Agent header."
        )
    llm = data.get("llm", {})
    paths = data.get("paths", {})
    return Config(
        root=root,
        contact=contact,
        llm=LlmConfig(
            base_url=llm.get("base_url", "http://localhost:8000/v1").rstrip("/"),
            model=llm.get("model", ""),
            api_key=llm.get("api_key", "") or os.environ.get("LLM_API_KEY", ""),
            temperature=float(llm.get("temperature", 0.2)),
            json_mode=bool(llm.get("json_mode", True)),
            timeout=float(llm.get("timeout", 300)),
            max_article_chars=int(llm.get("max_article_chars", 15000)),
            verifier_model=llm.get("verifier_model", ""),
        ),
        work_dir=root / paths.get("work", "work"),
        cache_dir=root / paths.get("cache", "cache"),
        out_dir=root / paths.get("out", "out"),
    )


def load_deck(path: Path) -> Deck:
    data = tomllib.loads(path.read_text("utf-8"))
    root = data.get("root") or {}
    target = data["target_rank"]
    for rank in filter(None, [target, root.get("rank")]):
        if rank not in WIKIDATA_RANKS:
            raise SystemExit(f"Unsupported rank {rank!r} in {path}. Supported: {', '.join(WIKIDATA_RANKS)}")
    if bool(root.get("name")) != bool(root.get("rank")):
        raise SystemExit(f"{path}: [root] needs both name and rank, or leave [root] out for a top-level deck")
    cc = data.get("crosscheck", {})
    kind = cc.get("kind", "csv" if cc.get("csv") else "none")
    if kind not in CROSSCHECK_KINDS:
        raise SystemExit(f"{path}: crosscheck kind must be one of {', '.join(sorted(CROSSCHECK_KINDS))}")
    return Deck(
        id=data["id"],
        title=data["title"],
        root_name=root.get("name"),
        root_rank=root.get("rank"),
        root_wikidata=root.get("wikidata") or None,
        target_rank=target,
        include_extinct=bool(data.get("include_extinct", False)),
        exclude=list(data.get("exclude", [])),
        requires=list(data.get("requires", [])),
        crosscheck=cc,
        facts={"traits": 3, "fun": 2, "members": 1, **data.get("facts", {})},
        wikipedia_lang=data.get("wikipedia", {}).get("lang", "en"),
        path=path.resolve(),
        extra=data,
    )


class Store:
    """Stage outputs for one deck, as JSON files under work/<deck id>/."""

    def __init__(self, cfg: Config, deck: Deck):
        self.dir = cfg.work_dir / deck.id
        self.dir.mkdir(parents=True, exist_ok=True)

    def path(self, name: str) -> Path:
        return self.dir / f"{name}.json"

    def exists(self, name: str) -> bool:
        return self.path(name).exists()

    def read(self, name: str, default: Any = None) -> Any:
        p = self.path(name)
        if not p.exists():
            if default is not None:
                return default
            raise SystemExit(f"Missing {p}. Run the stage that writes '{name}' first.")
        return json.loads(p.read_text("utf-8"))

    def write(self, name: str, data: Any) -> Path:
        return write_json_atomic(self.path(name), data)


def write_json_atomic(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return path
