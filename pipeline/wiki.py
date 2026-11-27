"""Stages 3 and 4: link taxa to Wikidata, then fetch their Wikipedia articles.

Linking goes through Wikidata, never through a Wikipedia title search. A title
search for "Proboscidea" can land on the plant genus instead of the elephant
order. The query requires the scientific name and a parent chain that reaches
an anchor item, such as the deck root or its kingdom, so the article belongs to
the right organism. Wikidata ranks are a tiebreaker, not a filter, because
Wikidata does not use ranks the same way everywhere. Botanists often record a
"division" where COL has a phylum, and some groups carry a clade instead.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from .config import WIKIDATA_RANKS, Deck
from .http import Http

SPARQL = "https://query.wikidata.org/sparql"
FOSSIL_TAXON = "Q23038290"  # Wikidata class for taxa known only from fossils

# Sections that carry no facts about the taxon.
DROP_SECTIONS = {"see also", "references", "notes", "external links", "further reading",
                 "bibliography", "sources", "citations", "footnotes"}


def _sparql_string(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _qid(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


def sparql(http: Http, query: str) -> list[dict[str, Any]]:
    data = http.post_form_json(SPARQL, {"query": query}, accept="application/sparql-results+json")
    return data.get("results", {}).get("bindings", [])


def resolve_anchor(http: Http, deck: Deck) -> str | None:
    """The Wikidata item every linked taxon must descend from. None for top-level decks."""
    if deck.root_wikidata:
        return deck.root_wikidata
    if not deck.root_name:
        return None
    rows = sparql(http, f"""
SELECT DISTINCT ?item ?rank WHERE {{
  ?item wdt:P225 {_sparql_string(deck.root_name)} .
  OPTIONAL {{ ?item wdt:P105 ?rank }}
}}""")
    items = {_qid(r["item"]["value"]) for r in rows}
    ranked = {_qid(r["item"]["value"]) for r in rows
              if _qid(r.get("rank", {}).get("value", "")) == WIKIDATA_RANKS[deck.root_rank]}
    if len(items) == 1:
        return items.pop()
    if len(ranked) == 1:
        return ranked.pop()
    found = ", ".join(sorted(items)) or "no items"
    raise SystemExit(f"Could not pick one Wikidata item for {deck.root_name} ({found}). "
                     f"Set [root] wikidata in {deck.path}.")


def build_link_query(names: list[str], rank: str, anchor: str | None, lang: str) -> str:
    values = " ".join(_sparql_string(n) for n in names)
    # Without an anchor, the rank is the only guard against homonyms, so it becomes required.
    scope = (f"FILTER EXISTS {{ ?item wdt:P171+ wd:{anchor} }}\n  OPTIONAL {{ ?item wdt:P105 ?rank }}"
             if anchor else f"?item wdt:P105 ?rank . FILTER(?rank = wd:{WIKIDATA_RANKS[rank]})")
    return f"""
SELECT ?item ?name ?rank ?article (GROUP_CONCAT(DISTINCT ?common; separator="|") AS ?commons) WHERE {{
  VALUES ?name {{ {values} }}
  ?item wdt:P225 ?name .
  {scope}
  OPTIONAL {{ ?article schema:about ?item ;
                       schema:isPartOf <https://{lang}.wikipedia.org/> . }}
  OPTIONAL {{ ?item wdt:P1843 ?common . FILTER(LANG(?common) = "{lang}") }}
}}
GROUP BY ?item ?name ?rank ?article
"""


def pick_link(name: str, candidates: list[dict[str, Any]], rank_qid: str) -> dict[str, Any]:
    with_article = [c for c in candidates if c["article_url"]]
    same_rank = [c for c in with_article if rank_qid in c["ranks"]]
    if len(same_rank) == 1:
        return {"status": "ok", **same_rank[0]}
    if len(with_article) == 1:
        note = "" if not with_article[0]["ranks"] else f"Wikidata rank differs: {', '.join(with_article[0]['ranks'])}"
        return {"status": "ok", **with_article[0], **({"note": note} if note else {})}
    if not candidates:
        return {"status": "missing", "candidates": []}
    if not with_article:
        return {"status": "no_article", "candidates": candidates}
    return {"status": "ambiguous", "candidates": candidates}


def link(http: Http, deck: Deck, names: list[str]) -> dict[str, Any]:
    anchor = resolve_anchor(http, deck)
    found: dict[str, dict[str, dict[str, Any]]] = {}
    for start in range(0, len(names), 50):
        query = build_link_query(names[start:start + 50], deck.target_rank, anchor, deck.wikipedia_lang)
        for b in sparql(http, query):
            name, qid = b["name"]["value"], _qid(b["item"]["value"])
            article = b.get("article", {}).get("value", "")
            c = found.setdefault(name, {}).setdefault(qid, {
                "qid": qid,
                "article_url": article,
                "article_title": urllib.parse.unquote(article.rsplit("/wiki/", 1)[-1]).replace("_", " ") if article else "",
                "common_names": sorted({x for x in b.get("commons", {}).get("value", "").split("|") if x},
                                       key=lambda x: (len(x), x)),
                "ranks": [],
            })
            rank = _qid(b.get("rank", {}).get("value", ""))
            if rank and rank not in c["ranks"]:
                c["ranks"].append(rank)
    rank_qid = WIKIDATA_RANKS[deck.target_rank]
    return {"anchor": anchor,
            "taxa": {n: pick_link(n, list(found.get(n, {}).values()), rank_qid) for n in names}}


def second_source_names(http: Http, deck: Deck) -> list[str]:
    """Names Wikidata lists at the target rank under the anchor, without fossil-only taxa."""
    anchor = resolve_anchor(http, deck)
    scope = f"?item wdt:P171+ wd:{anchor} ." if anchor else ""
    rows = sparql(http, f"""
SELECT DISTINCT ?name WHERE {{
  ?item wdt:P105 wd:{WIKIDATA_RANKS[deck.target_rank]} ;
        wdt:P225 ?name .
  {scope}
  FILTER NOT EXISTS {{ ?item wdt:P31 wd:{FOSSIL_TAXON} }}
}}""")
    return sorted({r["name"]["value"] for r in rows} - set(deck.exclude))


def split_sections(extract: str) -> list[tuple[int, str, str]]:
    """Split a TextExtracts plain-text page (exsectionformat=wiki) into (level, heading, body)."""
    parts = re.split(r"^(={2,6})\s*(.+?)\s*\1\s*$", extract, flags=re.MULTILINE)
    sections = [(1, "", parts[0])]
    for i in range(1, len(parts), 3):
        body = parts[i + 2] if i + 2 < len(parts) else ""
        sections.append((len(parts[i]), parts[i + 1].strip(), body))
    return sections


def clean_article(extract: str) -> tuple[str, str]:
    """Return (lead, text). Drops reference-style sections and their subsections."""
    sections = split_sections(extract)
    lead = sections[0][2].strip()
    kept = [lead]
    drop_below: int | None = None
    for level, heading, body in sections[1:]:
        if drop_below is not None and level > drop_below:
            continue
        drop_below = None
        if heading.lower() in DROP_SECTIONS:
            drop_below = level
            continue
        marks = "=" * level
        kept.append(f"{marks} {heading} {marks}\n{body.strip()}".rstrip())
    text = "\n\n".join(k for k in kept if k.strip())
    return lead, re.sub(r"\n{3,}", "\n\n", text)


def fetch_article(http: Http, lang: str, title: str) -> dict[str, Any]:
    data = http.get_json(f"https://{lang}.wikipedia.org/w/api.php", {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "redirects": "1",
        "prop": "extracts|revisions|info",
        "explaintext": "1",
        "exsectionformat": "wiki",
        "rvprop": "ids|timestamp",
        "inprop": "url",
        "titles": title,
    })
    pages = data.get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing"):
        raise SystemExit(f"Wikipedia ({lang}) has no page titled {title!r}")
    page = pages[0]
    lead, text = clean_article(page.get("extract", ""))
    rev = (page.get("revisions") or [{}])[0]
    return {
        "title": page.get("title", title),
        "url": page.get("fullurl") or f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}",
        "revid": rev.get("revid"),
        "rev_timestamp": rev.get("timestamp"),
        "lead": lead,
        "text": text,
    }


def first_paragraph(lead: str, max_chars: int = 700) -> str:
    para = next((p.strip() for p in lead.split("\n") if p.strip()), "")
    if len(para) <= max_chars:
        return para
    cut = para[:max_chars]
    end = cut.rfind(". ")
    return cut[: end + 1] if end > 200 else cut.rstrip() + "…"
