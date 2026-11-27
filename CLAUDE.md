# Tree of life quiz

A game for learning biological classification, from the kingdoms of life down to orders, with a learning mode and a testing mode. It runs on the web first and gets ported to Android and iOS later. Factual correctness is the top requirement. Being fun to play comes second.

This repo holds the data pipeline today. The game app comes next and will live in `app/`.

## Read these first

- `docs/plan.md` has the whole project plan: goals, game design, tech stack, and phases.
- `docs/decisions.md` lists the decisions made so far and why. Check it before you change a design choice.
- `docs/data-sources.md` covers every external source: endpoints, licenses, and which facts were checked against live documentation and which are still assumptions.
- `docs/bundle-format.md` is the contract between the pipeline and the app.
- `README.md` is the user guide for running the pipeline.

## Current status

- Phase 1, the data pipeline, is written and covered by offline tests. It has not run against the live APIs yet, because it was written in a sandbox without network access.
- The first live run is the next step. `docs/data-sources.md` lists what to watch for, under "Check on the first live run".
- Phase 2, the game prototype, has not started.

## Commands

```sh
python -m unittest discover -s tests -t .              # all tests, offline, under a second
python -m pipeline run --deck decks/life_kingdoms.toml  # fetch to verify for one deck
python -m pipeline run                                  # every deck in decks/
python -m pipeline status
python -m pipeline review                               # review page at http://127.0.0.1:8765
python -m pipeline build                                # out/<deck>.json and out/catalog.json
```

`.claude/settings.json` auto-accepts file edits and pre-approves the commands above, plus read-only git commands and git commits. Ask the user before pushing.

The pipeline needs `config.toml`. Copy it from `config.example.toml`. The file is gitignored because it holds a contact email and maybe an API key.

## How the pipeline works

Each deck is a TOML file in `decks/`. The stages run in this order, and each one writes a JSON file to `work/<deck id>/`:

1. `fetch` in `pipeline/col.py` reads taxa from the Catalogue of Life Base Release through the ChecklistBank API.
2. `crosscheck` in `pipeline/crosscheck.py` compares COL with a second source: a species-level CSV, Wikidata, or nothing.
3. `link` in `pipeline/wiki.py` finds each taxon's Wikidata item and English Wikipedia article.
4. `articles` in `pipeline/wiki.py` downloads article text with revision IDs.
5. `enrich` in `pipeline/facts.py` has the local model propose facts, each with a quote.
6. `verify` in `pipeline/facts.py` and `pipeline/textmatch.py` checks each fact.
7. `review` in `pipeline/review.py` and `pipeline/review.html` is where a human decides.
8. `build` in `pipeline/build.py` applies the decisions and writes the bundle.

## Rules that protect correctness

Keep these unless the user agrees to change them. `docs/decisions.md` explains each one.

- The model never supplies classification data. Taxa, ranks, parents, and counts come from COL and the second source only.
- A fact enters a bundle only if its quote appears in the article text, which a plain string match checks. Every number in the fact must appear in the quote. The verifier model must agree. A human must approve it.
- `build` refuses to run while a decision is missing or an approved fact fails a check. Do not add flags that skip these checks for facts.
- Linking goes through Wikidata with a parent-chain filter, never through a Wikipedia title search. Homonyms exist across kingdoms, such as Proboscidea, which names both the elephant order and a plant genus.
- Every bundle records its sources: the COL release and DOI, and the Wikipedia revision for each text. Wikipedia text is CC BY-SA 4.0, so the app must show attribution.

## Code conventions

- Python 3.11 or newer, standard library only. The user runs this locally with no install step. Ask before you add a dependency.
- All network access goes through `pipeline.http.Http`. Tests swap in a fake transport, and nothing in the test suite may touch the network.
- New behavior needs a test. The end-to-end tests in `tests/test_end_to_end.py` and `tests/test_all_life.py` follow the shapes of the real API responses. Update those shapes when the live APIs turn out to differ.
- Stage outputs are plain JSON written with `write_json_atomic`. The model stages save after each taxon, so a crash loses one taxon at most.
- The LLM is any OpenAI-compatible server that the user runs locally. Do not assume a specific model, and keep prompts robust for smaller models.

## Writing style for docs and UI text

Use plain, direct English. Write sentence-case headings and use active voice. Avoid em dashes and filler. Follow the existing README.

## The user

The user is learning biology and wants a game they can trust. They run an OpenAI-compatible model locally and can run agents. App text and Wikipedia content are in English.
