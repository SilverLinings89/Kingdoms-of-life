"""Join every stage output per taxon, apply human review decisions, and write the app bundle."""

from __future__ import annotations

import re
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import Deck, Store, write_json_atomic
from .textmatch import numbers_supported
from .wiki import first_paragraph

BUNDLE_SCHEMA = 1


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def empty_review() -> dict[str, Any]:
    return {"taxa": {}}


def default_include(row: dict[str, Any], link: dict[str, Any], trust: str) -> bool | None:
    """The starting decision before review. None means a human has to decide.

    Agreed taxa with a clean Wikipedia link are in. With a high-trust second source, every
    disagreement waits for a human. With a low-trust source, COL wins by default: names only
    COL has start included, and names only the second source has start left out.
    """
    if link.get("status") != "ok":
        return False if row["status"] == "checklist_only" and trust == "low" else None
    if row["status"] in {"both", "unchecked"}:
        return True
    if trust == "low":
        return row["status"] == "col_only"
    return None


def assemble(store: Store, deck: Deck) -> list[dict[str, Any]]:
    col = store.read("01_col")
    cross = store.read("02_crosscheck")
    links = store.read("03_links", default={"taxa": {}})["taxa"]
    articles = store.read("04_articles", default={})
    verified = store.read("06_verified", default={})
    review = store.read("review", default=empty_review())

    col_by_name = {t["name"]: t for t in col["taxa"]}
    trust = cross["source"].get("trust", "high")
    out = []
    for row in cross["rows"]:
        name = row["name"]
        link = links.get(name, {"status": "not_linked"})
        decision = review["taxa"].get(name, {})
        include = decision.get("include", default_include(row, link, trust))
        fact_decisions = decision.get("facts", {})
        facts = []
        for f in verified.get(name, []):
            d = fact_decisions.get(f["id"], {})
            facts.append({**f, "status": d.get("status"), "edited_text": d.get("text")})
        article = articles.get(name)
        out.append({
            "name": name,
            "rank": deck.target_rank,
            "col": col_by_name.get(name),
            "crosscheck": row,
            "link": link,
            "article": {k: v for k, v in article.items() if k != "text"} if article else None,
            "include": include,
            "include_is_default": "include" not in decision,
            "common_name": decision.get("common_name") or (link.get("common_names") or [""])[0],
            "note": decision.get("note", ""),
            "facts": facts,
        })
    return out


def apply_decision(review: dict[str, Any], taxon: str, field: str, value: Any, fact_id: str | None = None) -> None:
    t = review["taxa"].setdefault(taxon, {})
    if field == "include":
        if value is None:
            t.pop("include", None)
        else:
            t["include"] = bool(value)
    elif field in {"common_name", "note"}:
        t[field] = str(value or "").strip()
    elif field == "fact":
        if not fact_id:
            raise ValueError("fact decisions need a fact id")
        facts = t.setdefault("facts", {})
        if value is None:
            facts.pop(fact_id, None)
        else:
            status = value.get("status")
            if status not in {"approved", "rejected"}:
                raise ValueError("fact status must be 'approved' or 'rejected'")
            text = (value.get("text") or "").strip() or None
            facts[fact_id] = {"status": status, "text": text}
    else:
        raise ValueError(f"unknown field {field!r}")


def build(store: Store, deck: Deck, allow_pending: bool = False) -> tuple[dict[str, Any], list[str], list[str]]:
    col = store.read("01_col")
    cross = store.read("02_crosscheck")
    articles = store.read("04_articles", default={})
    taxa = assemble(store, deck)

    errors: list[str] = []
    warnings: list[str] = []
    out_taxa = []
    for t in taxa:
        if t["include"] is None:
            msg = f"{t['name']}: no include decision ({t['crosscheck']['status']}, link {t['link'].get('status')})"
            (warnings if allow_pending else errors).append(msg)
            continue
        if not t["include"]:
            continue
        article = articles.get(t["name"])
        if not article:
            errors.append(f"{t['name']}: included but has no Wikipedia article")
            continue

        facts = []
        for f in t["facts"]:
            if f["status"] != "approved":
                continue
            if not f["passed"]:
                errors.append(f"{t['name']}: fact {f['id']} is approved but failed verification")
                continue
            text = f["edited_text"] or f["text"]
            missing = numbers_supported(text, f["quote"])
            if missing:
                errors.append(f"{t['name']}: edited fact {f['id']} has numbers not in its quote: {', '.join(missing)}")
                continue
            facts.append({"id": f["id"], "kind": f["kind"], "text": text, "quote": f["quote"],
                          "edited": bool(f["edited_text"])})
        traits = sum(1 for f in facts if f["kind"] == "trait")
        if traits < 2:
            warnings.append(f"{t['name']}: {traits} approved trait {'fact' if traits == 1 else 'facts'}. Trait questions need at least 2")
        pending = sum(1 for f in t["facts"] if f["passed"] and f["status"] is None)
        if pending:
            warnings.append(f"{t['name']}: {pending} verified {'fact' if pending == 1 else 'facts'} not reviewed yet")

        c = t["col"] or {}
        row = t["crosscheck"]
        chain = [a["name"] for a in c.get("classification", []) if a["name"] != t["name"]]
        if not chain and deck.root_name:
            chain = [deck.root_name]
        species = row.get("checklist_species")
        species_source = cross["source"].get("name", "checklist")
        if species is None:
            species, species_source = row.get("col_species"), "Catalogue of Life"
        out_taxa.append({
            "id": slug(t["name"]),
            "name": t["name"],
            "rank": t["rank"],
            "common_name": t["common_name"],
            "authorship": c.get("authorship", ""),
            "col_id": c.get("id"),
            "classification": chain,
            "children": {"rank": c.get("children_rank"), "names": c.get("children", [])},
            "species_count": {"value": species, "source": species_source},
            "source_agreement": row["status"],
            "wikidata": t["link"].get("qid"),
            "wikipedia": {
                "title": article["title"],
                "url": article["url"],
                "revid": article["revid"],
                "intro": first_paragraph(article["lead"]),
            },
            "facts": facts,
            "note": t["note"],
        })

    rel = col["release"]
    bundle = {
        "schema": BUNDLE_SCHEMA,
        "deck": {
            "id": deck.id,
            "title": deck.title,
            "rank": deck.target_rank,
            "root": deck.root_name,
            "requires": deck.requires,
            "built": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
        "sources": [
            {"name": rel["title"], "role": "classification", "version": rel["version"] or rel["alias"],
             "issued": rel["issued"], "doi": rel["doi"], "license": rel["license"] or "CC BY 4.0",
             "retrieved": col["retrieved"]},
            {**cross["source"], "role": "cross-check and species counts"},
            {"name": "Wikidata", "role": "links and common names", "license": "CC0 1.0"},
            {"name": "Wikipedia", "role": "introductions and fact quotes", "license": "CC BY-SA 4.0",
             "note": "Each taxon lists the article revision its text came from."},
        ],
        "taxa": sorted(out_taxa, key=lambda x: x["name"]),
    }
    return bundle, errors, warnings


def write_catalog(out_dir: Path, decks: list[Deck] | None = None) -> Path:
    """List every built deck with its prerequisites, so the app can unlock decks in order.

    The catalog includes every deck that has a bundle in out_dir, including decks
    built in earlier runs, so building one deck never drops the others.
    """
    entries = []
    for path in sorted(out_dir.glob("*.json")):
        if path.name == "catalog.json":
            continue
        bundle = json.loads(path.read_text("utf-8"))
        meta = bundle.get("deck", {})
        entries.append({
            "id": meta.get("id"),
            "title": meta.get("title"),
            "rank": meta.get("rank"),
            "root": meta.get("root"),
            "requires": meta.get("requires", []),
            "taxa": len(bundle.get("taxa", [])),
            "file": path.name,
            "built": meta.get("built"),
        })
    built = {e["id"] for e in entries}
    for e in entries:
        e["missing_prerequisites"] = [r for r in e["requires"] if r not in built]
    by_id = {e["id"]: e for e in entries}

    def depth(deck_id: str, seen: frozenset[str] = frozenset()) -> int:
        e = by_id.get(deck_id)
        if not e or deck_id in seen:
            return 0
        return 1 + max((depth(r, seen | {deck_id}) for r in e["requires"]), default=0)

    for e in entries:
        e["level"] = depth(e["id"])
    entries.sort(key=lambda e: (e["level"], e["id"] or ""))
    return write_json_atomic(out_dir / "catalog.json", {"schema": BUNDLE_SCHEMA, "decks": entries})
