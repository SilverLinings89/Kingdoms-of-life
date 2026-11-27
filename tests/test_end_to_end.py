"""Runs every stage against fake APIs and a fake model. Needs no network.

The fake responses follow the shapes of the real ChecklistBank, Wikidata, and
Wikipedia APIs. The taxon data in them is simplified test data.
"""

import argparse
import json
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from pipeline import __main__ as cli
from pipeline.build import apply_decision, assemble, build
from pipeline.config import load_config, load_deck, Store
from pipeline.http import Http, Response

ORDERS = {
    "O1": ("Chiroptera", False), "O2": ("Carnivora", False),
    "O3": ("Proboscidea", False), "O4": ("Multituberculata", True),
}
FAMILIES = [("F1", "Pteropodidae", "O1"), ("F2", "Felidae", "O2"), ("F3", "Elephantidae", "O3")]
ARTICLES = {
    "Bat": "Bats are mammals of the order Chiroptera.\n\n== Biology ==\n"
           "Bats are the only mammals capable of true and sustained flight. "
           "With more than 1,400 species, bats are the second largest order of mammals after rodents.\n\n"
           "== References ==\nSmith 2020.",
    "Carnivora": "Carnivora is an order of placental mammals specialized in eating meat.\n\n== Description ==\n"
                 "Carnivorans have teeth called carnassials that slice meat like scissors.",
    "Proboscidea": "Proboscidea is a taxonomic order of afrotherian mammals containing one living family, "
                   "Elephantidae.\n\n== Description ==\nProboscideans have a trunk formed from the nose and upper lip.",
}
TITLES = {"Chiroptera": "Bat", "Carnivora": "Carnivora", "Proboscidea": "Proboscidea", "Dermoptera": "Colugo"}


def usage(id_, name, rank, extinct=False, classification=()):
    return {"id": id_, "classification": [{"id": c[0], "name": c[1], "rank": c[2]} for c in classification],
            "usage": {"id": id_, "status": "accepted", "extinct": extinct,
                      "name": {"scientificName": name, "rank": rank, "authorship": "Author, 1800"}}}


def page(results, total=None):
    return {"offset": 0, "limit": 1000, "total": len(results) if total is None else total, "result": results}


class FakeWorld:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append(url)
        assert "User-Agent" in headers and "@" in headers["User-Agent"]
        parts = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        if parts.netloc == "api.checklistbank.org":
            return self.col(parts.path, q, urllib.parse.parse_qs(parts.query))
        if parts.netloc == "query.wikidata.org":
            return self.wikidata(urllib.parse.parse_qs(body.decode())["query"][0])
        if parts.netloc == "en.wikipedia.org":
            return self.wikipedia(q["titles"])
        if parts.path.endswith("/chat/completions"):
            return self.llm(json.loads(body))
        raise AssertionError(f"unexpected call {url}")

    def ok(self, data):
        return Response(200, json.dumps(data).encode(), {})

    def col(self, path, q, multi):
        if path == "/dataset/3LR":
            return self.ok({"key": 999, "alias": "COL26.11", "title": "Catalogue of Life", "version": "26.11",
                            "issued": "2026-11-12", "doi": "10.48580/test", "license": "cc by 4.0"})
        assert path == "/dataset/999/nameusage/search", path
        assert set(multi["status"]) == {"accepted", "provisionally accepted"}
        if q.get("q") == "Mammalia":
            return self.ok(page([usage("MAM", "Mammalia", "class")]))
        if q.get("limit") == "0":
            return self.ok(page([], total={"O1": 1480, "O2": 300, "O3": 3}[q["TAXON_ID"]]))
        if q["rank"] == "order":
            return self.ok(page([usage(k, n, "order", e, [("MAM", "Mammalia", "class")]) for k, (n, e) in ORDERS.items()]))
        if q["rank"] == "family":
            return self.ok(page([usage(f, n, "family", False, [("MAM", "Mammalia", "class"), (o, ORDERS[o][0], "order")])
                                 for f, n, o in FAMILIES]))
        raise AssertionError(q)

    def wikidata(self, query):
        assert "wd:Q7377" in query and "VALUES" in query
        bindings = []
        for i, (name, title) in enumerate(TITLES.items()):
            if f'"{name}"' in query:
                bindings.append({"item": {"value": f"http://www.wikidata.org/entity/Q{100 + i}"},
                                 "name": {"value": name},
                                 "rank": {"value": "http://www.wikidata.org/entity/Q36602"},
                                 "article": {"value": f"https://en.wikipedia.org/wiki/{title}"},
                                 "commons": {"value": "bats|bat" if name == "Chiroptera" else ""}})
        return self.ok({"results": {"bindings": bindings}})

    def wikipedia(self, title):
        text = ARTICLES.get(title, f"{title} is a mammal.\n\n== Description ==\nThey glide between trees in forests.")
        return self.ok({"query": {"pages": [{"title": title, "extract": text, "fullurl": f"https://en.wikipedia.org/wiki/{title}",
                                             "revisions": [{"revid": 123, "timestamp": "2026-11-01T00:00:00Z"}]}]}})

    def llm(self, payload):
        user = payload["messages"][1]["content"]
        if user.startswith("Group:"):
            if "Chiroptera" in user:
                facts = [
                    {"kind": "trait", "text": "Chiroptera are the only mammals capable of true, sustained flight.",
                     "quote": "Bats are the only mammals capable of true and sustained flight."},
                    {"kind": "fun", "text": "Chiroptera has more than 1,500 species.",  # wrong number
                     "quote": "With more than 1,400 species, bats are the second largest order of mammals after rodents."},
                    {"kind": "fun", "text": "Bats can see in ultraviolet light.",  # invented quote
                     "quote": "Bats can see ultraviolet light better than any other mammal group."},
                    {"kind": "trait", "text": "All bats eat insects.",  # overstated, caught by the verifier
                     "quote": "Bats are the only mammals capable of true and sustained flight."},
                ]
            else:
                facts = []
            out = {"facts": facts}
        else:
            out = ({"verdict": "not_supported", "reason": "The quote says nothing about diet."}
                   if "All bats eat insects" in user else {"verdict": "supported", "reason": "The quote states it."})
        return self.ok({"choices": [{"message": {"content": "```json\n" + json.dumps(out) + "\n```"}}]})


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "decks").mkdir()
        (self.tmp / "data").mkdir()
        (self.tmp / "config.toml").write_text(
            '[contact]\nemail = "tester@test.org"\n[llm]\nbase_url = "http://llm.local/v1"\nmodel = "fake"\n')
        deck_src = (Path(__file__).parents[1] / "decks" / "mammal_orders.toml").read_text()
        (self.tmp / "decks" / "mammal_orders.toml").write_text(deck_src)
        (self.tmp / "data" / "MDD.csv").write_text(
            "sciName,order,family,extinct\n"
            "Pteropus_vampyrus,CHIROPTERA,PTEROPODIDAE,0\n"
            "Panthera_leo,CARNIVORA,FELIDAE,0\n"
            "Loxodonta_africana,PROBOSCIDEA,ELEPHANTIDAE,0\n"
            "Cynocephalus_volans,DERMOPTERA,CYNOCEPHALIDAE,0\n")
        self.cfg = load_config(self.tmp / "config.toml")
        self.deck = load_deck(self.tmp / "decks" / "mammal_orders.toml")
        self.store = Store(self.cfg, self.deck)
        self.world = FakeWorld()
        self.http = Http(self.cfg.user_agent, self.cfg.cache_dir / "http", transport=self.world,
                         min_interval=0, sleep=lambda s: None)
        self.args = argparse.Namespace(force=False, only=None, allow_pending=False, port=0)

    def run_stages(self):
        for name in cli.STAGES:
            cli.COMMANDS[name](self.cfg, self.deck, self.store, self.http, self.args)

    def test_full_pipeline(self):
        self.run_stages()

        col = self.store.read("01_col")
        self.assertEqual([t["name"] for t in col["taxa"]], ["Carnivora", "Chiroptera", "Proboscidea"])
        self.assertEqual(col["excluded_extinct"], ["Multituberculata"])
        self.assertEqual(col["release"]["key"], 999)
        chir = next(t for t in col["taxa"] if t["name"] == "Chiroptera")
        self.assertEqual((chir["children"], chir["species_count_col"]), (["Pteropodidae"], 1480))

        cross = {r["name"]: r for r in self.store.read("02_crosscheck")["rows"]}
        self.assertEqual(cross["Dermoptera"]["status"], "checklist_only")
        self.assertEqual(cross["Chiroptera"]["status"], "both")

        articles = self.store.read("04_articles")
        self.assertNotIn("Smith 2020", articles["Chiroptera"]["text"])  # references dropped

        verified = {f["text"]: f for f in self.store.read("06_verified")["Chiroptera"]}
        self.assertTrue(verified["Chiroptera are the only mammals capable of true, sustained flight."]["passed"])
        self.assertIn("numbers not in the quote: 1500", verified["Chiroptera has more than 1,500 species."]["problems"])
        self.assertIn("quote does not appear in the article", verified["Bats can see in ultraviolet light."]["problems"])
        self.assertFalse(verified["All bats eat insects."]["passed"])

        taxa = {t["name"]: t for t in assemble(self.store, self.deck)}
        self.assertIs(taxa["Chiroptera"]["include"], True)
        self.assertIsNone(taxa["Dermoptera"]["include"])  # disagreement waits for a human
        self.assertEqual(taxa["Chiroptera"]["common_name"], "bat")

        # Build refuses while a decision is missing.
        _, errors, _ = build(self.store, self.deck)
        self.assertTrue(any("Dermoptera" in e for e in errors))

        review = self.store.read("review", default={"taxa": {}})
        apply_decision(review, "Dermoptera", "include", False)
        good = verified["Chiroptera are the only mammals capable of true, sustained flight."]
        apply_decision(review, "Chiroptera", "fact", {"status": "approved"}, good["id"])
        bad = verified["All bats eat insects."]
        apply_decision(review, "Chiroptera", "fact", {"status": "approved"}, bad["id"])
        self.store.write("review", review)

        _, errors, _ = build(self.store, self.deck)
        self.assertEqual(errors, [f"Chiroptera: fact {bad['id']} is approved but failed verification"])

        apply_decision(review, "Chiroptera", "fact", {"status": "rejected"}, bad["id"])
        apply_decision(review, "Chiroptera", "fact",
                       {"status": "approved", "text": "Bats are the only flying mammals, with 2 wings."}, good["id"])
        self.store.write("review", review)
        _, errors, _ = build(self.store, self.deck)
        self.assertIn("numbers not in its quote: 2", errors[0])

        apply_decision(review, "Chiroptera", "fact",
                       {"status": "approved", "text": "Bats are the only mammals capable of true, sustained flight."}, good["id"])
        self.store.write("review", review)
        bundle, errors, warnings = build(self.store, self.deck)
        self.assertEqual(errors, [])
        names = [t["name"] for t in bundle["taxa"]]
        self.assertEqual(names, ["Carnivora", "Chiroptera", "Proboscidea"])
        bat = bundle["taxa"][1]
        self.assertEqual(bat["species_count"], {"value": 1, "source": "Mammal Diversity Database"})
        self.assertEqual(bat["wikipedia"]["revid"], 123)
        self.assertEqual([f["edited"] for f in bat["facts"]], [True])
        self.assertTrue(any("1 approved trait fact" in w for w in warnings))

    def test_rerun_uses_cache_and_skips_finished_work(self):
        self.run_stages()
        before = len(self.world.calls)
        self.run_stages()
        new_calls = self.world.calls[before:]
        # Fetch stage checks the release key again on purpose. Nothing else hits the network.
        self.assertEqual([u for u in new_calls if "3LR" not in u], [])


if __name__ == "__main__":
    unittest.main()
