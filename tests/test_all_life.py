"""Tests for decks across all of life: no root, Wikidata as the second source, and the catalog."""

import argparse
import json
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from pipeline import __main__ as cli
from pipeline.build import assemble, build, write_catalog
from pipeline.config import Store, load_config, load_deck, write_json_atomic
from pipeline.http import Http, Response
from pipeline.wiki import pick_link, resolve_anchor

KINGDOMS = ["Animalia", "Archaea", "Bacteria", "Chromista", "Fungi", "Plantae", "Protozoa", "Viruses"]
# Wikidata has an obsolete kingdom that COL does not, and it lacks Chromista.
WIKIDATA_KINGDOMS = ["Animalia", "Archaea", "Bacteria", "Fungi", "Monera", "Plantae", "Protozoa", "Viruses"]
ARTICLE_TITLES = {"Animalia": "Animal", "Plantae": "Plant", "Fungi": "Fungus", "Archaea": "Archaea",
                  "Bacteria": "Bacteria", "Protozoa": "Protozoa", "Chromista": "Chromista", "Monera": "Monera"}
KINGDOM = "http://www.wikidata.org/entity/Q36732"


def usage(id_, name, rank, classification=()):
    return {"id": id_, "classification": [{"id": c[0], "name": c[1], "rank": c[2]} for c in classification],
            "usage": {"id": id_, "status": "accepted", "name": {"scientificName": name, "rank": rank}}}


class World:
    def __init__(self):
        self.queries = []

    def __call__(self, method, url, headers, body, timeout):
        parts = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        ok = lambda d: Response(200, json.dumps(d).encode(), {})
        if parts.netloc == "api.checklistbank.org":
            if parts.path == "/dataset/3LR":
                return ok({"key": 7, "alias": "COL26.11", "title": "Catalogue of Life", "version": "26.11"})
            assert "TAXON_ID" not in q or q.get("limit") == "0", "a top-level deck must not filter by root"
            if q.get("limit") == "0":
                return ok({"total": 1000, "result": []})
            if q["rank"] == "kingdom":
                return ok({"total": 8, "result": [usage(f"K{i}", n, "kingdom") for i, n in enumerate(KINGDOMS)]})
            if q["rank"] == "phylum":
                return ok({"total": 2, "result": [usage("P1", "Chordata", "phylum", [("K0", "Animalia", "kingdom")]),
                                                  usage("P2", "Ascomycota", "phylum", [("K4", "Fungi", "kingdom")])]})
        if parts.netloc == "query.wikidata.org":
            query = urllib.parse.parse_qs(body.decode())["query"][0]
            self.queries.append(query)
            if "VALUES" not in query:  # the second-source name list
                assert "FILTER NOT EXISTS" in query and "wdt:P171+" not in query
                return ok({"results": {"bindings": [{"name": {"value": n}} for n in WIKIDATA_KINGDOMS]}})
            assert "FILTER(?rank = wd:Q36732)" in query
            rows = [{"item": {"value": f"http://www.wikidata.org/entity/Q{i}"}, "name": {"value": n},
                     "rank": {"value": KINGDOM}, "article": {"value": f"https://en.wikipedia.org/wiki/{t}"}}
                    for i, (n, t) in enumerate(ARTICLE_TITLES.items()) if f'"{n}"' in query]
            return ok({"results": {"bindings": rows}})
        if parts.netloc == "en.wikipedia.org":
            t = q["titles"]
            return ok({"query": {"pages": [{"title": t, "extract": f"{t} is a group of living things.",
                                            "revisions": [{"revid": 1}]}]}})
        raise AssertionError(url)


class AllLife(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "config.toml").write_text('[contact]\nemail = "t@test.org"\n[llm]\nmodel = "fake"\n')
        self.cfg = load_config(self.tmp / "config.toml")
        self.deck = load_deck(Path(__file__).parents[1] / "decks" / "life_kingdoms.toml")
        self.store = Store(self.cfg, self.deck)
        self.world = World()
        self.http = Http("test (t@test.org)", None, transport=self.world, min_interval=0, sleep=lambda s: None)
        self.args = argparse.Namespace(force=False, only=None, allow_pending=False)

    def test_kingdom_deck_defaults_follow_col_when_second_source_is_broad(self):
        for stage in ["fetch", "crosscheck", "link", "articles"]:
            cli.COMMANDS[stage](self.cfg, self.deck, self.store, self.http, self.args)

        col = self.store.read("01_col")
        self.assertEqual(col["excluded_by_config"], ["Viruses"])
        self.assertIsNone(col["root"])
        animals = next(t for t in col["taxa"] if t["name"] == "Animalia")
        self.assertEqual(animals["children"], ["Chordata"])

        rows = {r["name"]: r["status"] for r in self.store.read("02_crosscheck")["rows"]}
        self.assertEqual(rows["Chromista"], "col_only")
        self.assertEqual(rows["Monera"], "checklist_only")
        self.assertNotIn("Viruses", rows)

        taxa = {t["name"]: t for t in assemble(self.store, self.deck)}
        self.assertIs(taxa["Chromista"]["include"], True)   # COL wins against a low-trust source
        self.assertIs(taxa["Monera"]["include"], False)     # Wikidata-only names start left out
        self.assertTrue(taxa["Monera"]["include_is_default"])

        _, errors, _ = build(self.store, self.deck)
        self.assertEqual(errors, [])

    def test_homonym_prefers_target_rank(self):
        order = "Q36602"
        plant_genus = {"qid": "Q1", "article_url": "u1", "ranks": ["Q34740"]}
        animal_order = {"qid": "Q2", "article_url": "u2", "ranks": [order]}
        self.assertEqual(pick_link("Proboscidea", [plant_genus, animal_order], order)["qid"], "Q2")
        self.assertEqual(pick_link("X", [plant_genus, {**animal_order, "ranks": []}], order)["status"], "ambiguous")

    def test_anchor_is_resolved_when_deck_gives_no_qid(self):
        deck = load_deck(Path(__file__).parents[1] / "decks" / "fungus_phyla.toml")

        def transport(method, url, headers, body, timeout):
            return Response(200, json.dumps({"results": {"bindings": [
                {"item": {"value": "http://www.wikidata.org/entity/Q764"}, "rank": {"value": KINGDOM}},
                {"item": {"value": "http://www.wikidata.org/entity/Q999"}},
            ]}}).encode(), {})
        http = Http("test (t@test.org)", None, transport=transport, min_interval=0, sleep=lambda s: None)
        self.assertEqual(resolve_anchor(http, deck), "Q764")

    def test_catalog_orders_decks_by_prerequisites(self):
        out = self.tmp / "out"
        for deck_id, requires in [("mammal-orders", ["chordate-classes"]), ("life-kingdoms", []),
                                  ("chordate-classes", ["animal-phyla"]), ("animal-phyla", ["life-kingdoms"])]:
            write_json_atomic(out / f"{deck_id}.json", {"deck": {"id": deck_id, "requires": requires}, "taxa": [1, 2]})
        catalog = json.loads(write_catalog(out).read_text())
        self.assertEqual([d["id"] for d in catalog["decks"]],
                         ["life-kingdoms", "animal-phyla", "chordate-classes", "mammal-orders"])
        self.assertEqual(catalog["decks"][-1]["missing_prerequisites"], [])

    def test_every_deck_file_loads_and_prerequisites_exist(self):
        decks = [load_deck(p) for p in sorted((Path(__file__).parents[1] / "decks").glob("*.toml"))]
        ids = {d.id for d in decks}
        self.assertEqual(len(ids), len(decks))
        for d in decks:
            self.assertTrue(set(d.requires) <= ids, f"{d.id} requires a deck that does not exist")


if __name__ == "__main__":
    unittest.main()
