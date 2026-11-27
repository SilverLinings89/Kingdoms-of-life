"""Stage 2: compare the COL list against a second source.

The second source is one of three kinds, set per deck:

- csv: a curated specialist checklist with one row per species, such as the
  Mammal Diversity Database. Trust is high, so every disagreement waits for a
  human decision.
- wikidata: the names Wikidata lists at the target rank. Available for every
  group, but noisier. Trust is low, so names that only Wikidata has default to
  left out, and names that only COL has default to included.
- none: no cross-check. Every row gets the status `unchecked`.

The stage never decides disagreements. It sorts every name into `both`,
`col_only`, `checklist_only`, or `unchecked`, and the review page shows them.
"""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


def _norm(name: str) -> str:
    name = (name or "").strip()
    return name[:1].upper() + name[1:].lower() if name else ""


def _column(fieldnames: list[str], wanted: str) -> str | None:
    for f in fieldnames:
        if f.strip().lower() == wanted.lower():
            return f
    return None


def read_checklist(path: Path, rank: str, child_rank: str | None) -> dict[str, Any]:
    """Count species per group in a species-level CSV with one column per rank."""
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        fields = reader.fieldnames or []
        rank_col = _column(fields, rank)
        if not rank_col:
            raise SystemExit(f"{path} has no '{rank}' column. Columns: {', '.join(fields)}")
        child_col = _column(fields, child_rank) if child_rank else None
        extinct_col = _column(fields, "extinct")

        species: Counter[str] = Counter()
        extant: Counter[str] = Counter()
        children: dict[str, set[str]] = defaultdict(set)
        for row in reader:
            group = _norm(row.get(rank_col, ""))
            if not group or group.upper() in {"NA", "INCERTAE SEDIS"}:
                continue
            species[group] += 1
            is_extinct = extinct_col is not None and str(row.get(extinct_col, "")).strip() in {"1", "true", "TRUE"}
            if not is_extinct:
                extant[group] += 1
            if child_col:
                child = _norm(row.get(child_col, ""))
                if child and child.upper() not in {"NA", "INCERTAE SEDIS"}:
                    children[group].add(child)

    return {
        "groups": {
            g: {
                "species": species[g],
                "extant_species": extant[g] if extinct_col else None,
                "children": sorted(children.get(g, [])),
            }
            for g in sorted(species)
        },
        "has_extinct_column": extinct_col is not None,
        "has_children": child_col is not None,
    }


def from_names(names: list[str]) -> dict[str, Any]:
    """Wrap a plain name list, such as the Wikidata names, in the shape read_checklist returns."""
    return {"groups": {n: {"species": None, "extant_species": None, "children": []} for n in names},
            "has_extinct_column": False, "has_children": False}


def unchecked(col_data: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
    rows = [{"name": t["name"], "status": "unchecked", "col_species": t["species_count_col"]}
            for t in col_data["taxa"]]
    return {"source": source, "summary": {"unchecked": len(rows)}, "rows": rows}


def crosscheck(col_data: dict[str, Any], checklist: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
    col_names = {t["name"]: t for t in col_data["taxa"]}
    groups = checklist["groups"]
    # Groups with zero extant species exist in the checklist only as recently extinct taxa.
    if checklist["has_extinct_column"]:
        groups = {g: v for g, v in groups.items() if v["extant_species"]}

    rows = []
    for name in sorted(set(col_names) | set(groups)):
        in_col, in_list = name in col_names, name in groups
        status = "both" if in_col and in_list else "col_only" if in_col else "checklist_only"
        row: dict[str, Any] = {"name": name, "status": status}
        if in_list:
            g = groups[name]
            count = g["extant_species"] if g["extant_species"] is not None else g["species"]
            if count is not None:
                row["checklist_species"] = count
            if checklist.get("has_children"):
                row["checklist_children"] = g["children"]
        if in_col:
            col_children = set(col_names[name]["children"])
            row["col_species"] = col_names[name]["species_count_col"]
            if in_list and checklist.get("has_children"):
                list_children = set(groups[name]["children"])
                row["children_only_in_col"] = sorted(col_children - list_children)
                row["children_only_in_checklist"] = sorted(list_children - col_children)
        rows.append(row)

    summary = Counter(r["status"] for r in rows)
    return {"source": source, "summary": dict(summary), "rows": rows}
