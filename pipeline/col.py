"""Stage 1: fetch the deck's taxa from the Catalogue of Life Base Release.

The stage resolves the alias `3LR` (latest Base Release) to a fixed integer
dataset key once, records it, and makes every later call against that key, so
one run never mixes two releases.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import CHILD_RANK, Deck
from .http import Http

API = "https://api.checklistbank.org"
LATEST_BASE_RELEASE = "3LR"
PAGE = 1000
ACCEPTED = ["accepted", "provisionally accepted"]


def _name(obj: dict[str, Any] | None) -> str:
    """ChecklistBank nests names differently per endpoint. Return the plain scientific name."""
    if not obj:
        return ""
    name = obj.get("name")
    if isinstance(name, dict):
        return name.get("scientificName") or name.get("label") or ""
    if isinstance(name, str):
        return name
    return obj.get("scientificName") or obj.get("label") or ""


def _rank(obj: dict[str, Any] | None) -> str:
    if not obj:
        return ""
    name = obj.get("name")
    if isinstance(name, dict) and name.get("rank"):
        return str(name["rank"]).lower()
    return str(obj.get("rank", "")).lower()


def parse_hit(hit: dict[str, Any]) -> dict[str, Any]:
    """Turn one /nameusage/search result into the flat record the pipeline stores."""
    usage = hit.get("usage") or hit
    authorship = ""
    if isinstance(usage.get("name"), dict):
        authorship = usage["name"].get("authorship", "") or ""
    classification = [
        {"id": c.get("id"), "name": _name(c), "rank": _rank(c)}
        for c in hit.get("classification") or []
    ]
    return {
        "id": usage.get("id") or hit.get("id"),
        "name": _name(usage),
        "authorship": authorship,
        "rank": _rank(usage),
        "status": str(usage.get("status", "")).lower(),
        "extinct": bool(usage.get("extinct", False)),
        "classification": classification,
    }


class ColClient:
    def __init__(self, http: Http, dataset_key: str | int = LATEST_BASE_RELEASE):
        self.http = http
        self.key = dataset_key

    def release(self) -> dict[str, Any]:
        meta = self.http.get_json(f"{API}/dataset/{self.key}", cache=False)
        return {
            "key": meta.get("key"),
            "alias": meta.get("alias", ""),
            "title": meta.get("title", "Catalogue of Life"),
            "version": meta.get("version", ""),
            "issued": meta.get("issued", ""),
            "doi": meta.get("doi", ""),
            "license": meta.get("license", ""),
        }

    def search(self, **params: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = self.http.get_json(
                f"{API}/dataset/{self.key}/nameusage/search",
                {**params, "limit": PAGE, "offset": offset},
            )
            results = page.get("result") or []
            out.extend(parse_hit(h) for h in results)
            offset += len(results)
            if not results or offset >= int(page.get("total", 0)) or page.get("last") is True:
                return out

    def count(self, **params: Any) -> int:
        page = self.http.get_json(f"{API}/dataset/{self.key}/nameusage/search", {**params, "limit": 0})
        return int(page.get("total", 0))

    def find_accepted(self, name: str, rank: str) -> dict[str, Any]:
        hits = self.search(q=name, rank=rank, status=ACCEPTED, type="EXACT")
        exact = [h for h in hits if h["name"] == name and h["rank"] == rank and h["status"] in ACCEPTED]
        if len(exact) != 1:
            found = ", ".join(f"{h['name']} [{h['rank']}, {h['id']}]" for h in hits) or "nothing"
            raise SystemExit(f"Expected one accepted {rank} named {name} in COL, found: {found}")
        return exact[0]


def fetch(http: Http, deck: Deck) -> dict[str, Any]:
    resolver = ColClient(http)
    release = resolver.release()
    if not release["key"]:
        raise SystemExit("ChecklistBank did not return a dataset key for the latest COL Base Release.")
    col = ColClient(http, release["key"])

    # A deck without a root, such as the kingdoms deck, searches the whole release.
    root = col.find_accepted(deck.root_name, deck.root_rank) if deck.root_name else None
    scope = {"TAXON_ID": root["id"]} if root else {}

    members = col.search(**scope, rank=deck.target_rank, status=ACCEPTED)
    members = [m for m in members if m["rank"] == deck.target_rank and m["status"] in ACCEPTED]
    excluded_by_config = sorted(m["name"] for m in members if m["name"] in deck.exclude)
    members = [m for m in members if m["name"] not in deck.exclude]

    excluded_extinct = [m["name"] for m in members if m["extinct"]]
    if not deck.include_extinct:
        members = [m for m in members if not m["extinct"]]

    # Child groups one rank down give the cards real examples, straight from COL.
    child_rank = CHILD_RANK.get(deck.target_rank)
    children_by_parent: dict[str, list[str]] = {}
    if child_rank:
        for child in col.search(**scope, rank=child_rank, status=ACCEPTED):
            if child["extinct"] and not deck.include_extinct:
                continue
            for anc in child["classification"]:
                if anc["rank"] == deck.target_rank:
                    children_by_parent.setdefault(anc["id"], []).append(child["name"])

    taxa = []
    for m in sorted(members, key=lambda t: t["name"]):
        taxa.append({
            **m,
            "children_rank": child_rank,
            "children": sorted(children_by_parent.get(m["id"], [])),
            "species_count_col": col.count(TAXON_ID=m["id"], rank="species", status=ACCEPTED),
        })

    return {
        "retrieved": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "release": release,
        "root": root,
        "children_rank": child_rank,
        "excluded_extinct": sorted(excluded_extinct),
        "excluded_by_config": excluded_by_config,
        "taxa": taxa,
    }
