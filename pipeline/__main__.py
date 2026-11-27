"""Command line: python -m pipeline <stage> --deck decks/mammal_orders.toml"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from . import col, crosscheck, wiki
from .build import assemble, build
from .config import Config, Deck, Store, load_config, load_deck, write_json_atomic
from .build import write_catalog
from .facts import propose, run_over_taxa, verify
from .http import Http, HttpError
from .llm import Llm, LlmError

STAGES = ["fetch", "crosscheck", "link", "articles", "enrich", "verify"]


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def taxon_record(name: str, store: Store, deck: Deck) -> dict[str, Any]:
    col_by_name = {t["name"]: t for t in store.read("01_col")["taxa"]}
    rec = col_by_name.get(name) or {
        "name": name, "rank": deck.target_rank,
        "classification": [{"id": None, "name": deck.root_name, "rank": deck.root_rank}] if deck.root_name else [],
    }
    link = store.read("03_links", default={"taxa": {}})["taxa"].get(name, {})
    return {**rec, "common_names": link.get("common_names", [])}


def stage_fetch(cfg: Config, deck: Deck, store: Store, http: Http, args: argparse.Namespace) -> None:
    data = col.fetch(http, deck)
    store.write("01_col", data)
    rel = data["release"]
    log(f"COL {rel['alias'] or rel['version']} (dataset {rel['key']}): {len(data['taxa'])} accepted "
        f"{deck.target_rank} taxa in {deck.root_label}")
    if data["excluded_by_config"]:
        log(f"  left out by the deck file: {', '.join(data['excluded_by_config'])}")
    if data["excluded_extinct"]:
        log(f"  left out as extinct: {', '.join(data['excluded_extinct'])}")


def stage_crosscheck(cfg: Config, deck: Deck, store: Store, http: Http, args: argparse.Namespace) -> None:
    cc = deck.crosscheck
    col_data = store.read("01_col")
    source = {k: cc[k] for k in ("name", "version", "url", "doi", "license") if cc.get(k)}
    source.update(kind=deck.crosscheck_kind, trust=deck.crosscheck_trust)
    if deck.crosscheck_kind == "none":
        result = crosscheck.unchecked(col_data, {**source, "name": "none"})
    elif deck.crosscheck_kind == "wikidata":
        try:
            names = wiki.second_source_names(http, deck)
        except HttpError as err:
            raise SystemExit(f"The Wikidata cross-check failed ({err}). Large groups can time out. "
                             f"Set [crosscheck] kind to \"csv\" or \"none\" in {deck.path}.") from err
        result = crosscheck.crosscheck(col_data, crosscheck.from_names(names), {**source, "name": "Wikidata"})
    else:
        if not cc.get("csv"):
            raise SystemExit(f"Set [crosscheck] csv in {deck.path}")
        path = (deck.path.parent / cc["csv"]).resolve()
        if not path.exists():
            raise SystemExit(f"Checklist file not found: {path}. See README for where to download it.")
        checklist = crosscheck.read_checklist(path, deck.target_rank, col_data.get("children_rank"))
        result = crosscheck.crosscheck(col_data, checklist, source)
    store.write("02_crosscheck", result)
    log(f"Cross-check against {result['source'].get('name')}: {result['summary']}")
    for r in result["rows"]:
        if r["status"] not in {"both", "unchecked"}:
            log(f"  {r['status']}: {r['name']}")


def stage_link(cfg: Config, deck: Deck, store: Store, http: Http, args: argparse.Namespace) -> None:
    names = [r["name"] for r in store.read("02_crosscheck")["rows"]]
    links = wiki.link(http, deck, names)
    store.write("03_links", links)
    bad = {n: v["status"] for n, v in links["taxa"].items() if v["status"] != "ok"}
    log(f"Linked {len(names) - len(bad)} of {len(names)} taxa to Wikidata and {deck.wikipedia_lang}.wikipedia")
    for n, s in bad.items():
        log(f"  {s}: {n}")


def stage_articles(cfg: Config, deck: Deck, store: Store, http: Http, args: argparse.Namespace) -> None:
    links = store.read("03_links")["taxa"]
    articles = store.read("04_articles", default={}) if not args.force else {}
    for name, link in links.items():
        if link["status"] != "ok" or name in articles:
            continue
        articles[name] = wiki.fetch_article(http, deck.wikipedia_lang, link["article_title"])
        log(f"  {name}: {articles[name]['title']} (revision {articles[name]['revid']}, "
            f"{len(articles[name]['text']):,} characters)")
    store.write("04_articles", articles)
    log(f"{len(articles)} articles stored")


def stage_enrich(cfg: Config, deck: Deck, store: Store, http: Http, args: argparse.Namespace) -> None:
    llm = Llm(cfg.llm, http)
    articles = store.read("04_articles")
    proposals = store.read("05_proposals", default={})
    left_out = {t["name"] for t in assemble(store, deck) if t["include"] is False}
    names = [n for n in sorted(articles) if (not args.only or n in args.only) and n not in left_out]
    if left_out:
        log(f"  skipping {len(left_out)} taxa that are left out: {', '.join(sorted(left_out))}")
    run_over_taxa(names, proposals, args.force,
                  lambda n: propose(llm, taxon_record(n, store, deck), articles[n], deck.facts,
                                    cfg.llm.max_article_chars),
                  lambda: store.write("05_proposals", proposals))
    total = sum(len(v) for v in proposals.values())
    log(f"{total} facts proposed for {len(proposals)} taxa")


def stage_verify(cfg: Config, deck: Deck, store: Store, http: Http, args: argparse.Namespace) -> None:
    llm = Llm(cfg.llm, http)
    articles = store.read("04_articles")
    proposals = store.read("05_proposals")
    verified = store.read("06_verified", default={})
    names = [n for n in sorted(proposals) if not args.only or n in args.only]
    # Re-verify a taxon whenever its proposals changed since the last run.
    stale = {n for n in names if {f["id"] for f in proposals[n]} != {f["id"] for f in verified.get(n, [])}}
    for n in stale:
        verified.pop(n, None)

    def work(name: str) -> list[dict[str, Any]]:
        rec = taxon_record(name, store, deck)
        return [verify(llm, rec, f, articles[name]["text"], cfg.llm.verifier_model) for f in proposals[name]]

    run_over_taxa(names, verified, args.force, work, lambda: store.write("06_verified", verified))
    facts = [f for v in verified.values() for f in v]
    passed = sum(f["passed"] for f in facts)
    log(f"{passed} of {len(facts)} facts passed verification")


def stage_status(cfg: Config, deck: Deck, store: Store, http: Http, args: argparse.Namespace) -> None:
    stages = dict(zip(STAGES, ["01_col", "02_crosscheck", "03_links", "04_articles", "05_proposals", "06_verified"]))
    done = [name for name, f in stages.items() if store.exists(f)]
    log(f"  finished stages: {', '.join(done) or 'none'}")
    if store.exists("02_crosscheck"):
        taxa = assemble(store, deck)
        undecided = [t["name"] for t in taxa if t["include"] is None]
        open_facts = sum(1 for t in taxa for f in t["facts"] if f["passed"] and f["status"] is None)
        approved = sum(1 for t in taxa for f in t["facts"] if f["status"] == "approved")
        log(f"  {len(taxa)} taxa, {len(undecided)} need an include decision, "
            f"{approved} facts approved, {open_facts} waiting for review")


def stage_build(cfg: Config, deck: Deck, store: Store, http: Http, args: argparse.Namespace) -> None:
    bundle, errors, warnings = build(store, deck, allow_pending=args.allow_pending)
    for w in warnings:
        log(f"warning: {w}")
    if errors:
        for e in errors:
            log(f"error: {e}")
        raise SystemExit(f"Build stopped with {len(errors)} {'error' if len(errors) == 1 else 'errors'}. "
                         "Fix them in the review page.")
    path = write_json_atomic(cfg.out_dir / f"{deck.id}.json", bundle)
    facts = sum(len(t["facts"]) for t in bundle["taxa"])
    log(f"Wrote {path}: {len(bundle['taxa'])} taxa, {facts} facts")


COMMANDS = {
    "fetch": stage_fetch, "crosscheck": stage_crosscheck, "link": stage_link, "articles": stage_articles,
    "enrich": stage_enrich, "verify": stage_verify, "status": stage_status, "build": stage_build,
}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m pipeline", description="Build verified taxonomy quiz decks.")
    p.add_argument("command", choices=[*COMMANDS, "review", "run"],
                   help="a stage, 'review' for the review page, or 'run' for every stage from fetch to verify")
    p.add_argument("--deck", type=Path, nargs="+", metavar="FILE",
                   help="deck files to work on (default: every file in decks/)")
    p.add_argument("--config", type=Path, default=Path("config.toml"))
    p.add_argument("--force", action="store_true", help="redo work that already finished")
    p.add_argument("--refresh", action="store_true", help="ignore the HTTP cache")
    p.add_argument("--only", nargs="+", metavar="NAME", help="limit enrich and verify to these taxa")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--allow-pending", action="store_true",
                   help="build anyway and leave out taxa without an include decision")
    args = p.parse_args(argv)

    cfg = load_config(args.config)
    deck_files = args.deck or sorted((cfg.root / "decks").glob("*.toml"))
    if not deck_files:
        raise SystemExit("No deck files found. Pass --deck or add files to decks/.")
    decks = [load_deck(f) for f in deck_files]
    ids = [d.id for d in decks]
    if len(set(ids)) != len(ids):
        raise SystemExit(f"Deck ids must be unique: {ids}")
    http = Http(cfg.user_agent, cfg.cache_dir / "http", refresh=args.refresh)

    if args.command == "review":
        from .review import serve
        serve([(Store(cfg, d), d) for d in decks], args.port)
        return

    stages = STAGES if args.command == "run" else [args.command]
    failed = []
    for deck in decks:
        log(f"## {deck.id}")
        store = Store(cfg, deck)
        try:
            for name in stages:
                if args.command == "run":
                    log(f"== {name} ==")
                COMMANDS[name](cfg, deck, store, http, args)
        except (SystemExit, HttpError, LlmError) as err:
            if len(decks) == 1:
                raise SystemExit(str(err)) from err
            log(f"stopped: {err}")
            failed.append(deck.id)
    if args.command == "build":
        path = write_catalog(cfg.out_dir, decks)
        log(f"Wrote {path}")
    if args.command == "run":
        log("Next: python -m pipeline review, then python -m pipeline build")
    if failed:
        raise SystemExit(f"Stopped for {len(failed)} of {len(decks)} decks: {', '.join(failed)}")


if __name__ == "__main__":
    main()
