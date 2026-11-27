# Tree of life quiz

This pipeline builds quiz decks across all of life, from the kingdoms down to the orders of mammals, birds, insects, and plants. Each deck is one JSON file for the app. The classification comes from the Catalogue of Life (COL) Base Release, and a second source checks it. The descriptions and facts come from Wikipedia. Your local model writes facts, but a fact reaches a deck only after three things happen. A script finds its quote in the article. A second model call agrees that the quote supports it. You approve it on the review page.

This repo holds the data pipeline. The game app comes next. For the project plan, the decisions so far, and the data sources, see `CLAUDE.md` and the files in `docs/`.

## Requirements

- Python 3.11 or newer. The pipeline uses only the standard library, so you install nothing.
- An OpenAI-compatible chat server, such as llama.cpp, vLLM, Ollama, or LM Studio.
- Internet access for ChecklistBank, Wikidata, and Wikipedia. You do not need a Wikipedia dump.

## Set up

1. Copy the config file:

	```sh
	cp config.example.toml config.toml
	```

2. In `config.toml`, set `[contact] email`, `[llm] base_url`, and `[llm] model`. The pipeline sends your email in the User-Agent header, as the Wikimedia API policy asks.

3. Download the species CSV from the latest Mammal Diversity Database release on Zenodo at https://zenodo.org/record/4139722. The file name looks like `MDD_v2.5_<count>species.csv`. Save it as `data/MDD.csv`. Only the mammal deck needs this file.

4. In `decks/mammal_orders.toml`, set `version` and `license` under `[crosscheck]` to match the release you downloaded.

## The decks

Each file in `decks/` is one deck. The `requires` line in each file says which deck comes before it, so the app can unlock decks in order:

```
life-kingdoms
├── animal-phyla
│   ├── chordate-classes
│   │   ├── mammal-orders
│   │   └── bird-orders
│   ├── arthropod-classes
│   │   └── insect-orders
│   └── mollusc-classes
├── plant-phyla
│   └── vascular-plant-classes
│       └── vascular-plant-orders
├── fungus-phyla
│   └── fungus-classes
├── chromist-phyla
└── protozoan-phyla
```

The `fetch` stage prints how many taxa each deck has. Start with the small decks at the top and check the sizes before you spend model time on the large ones.

## Build the decks

1. Start with one deck to test your model:

	```sh
	python -m pipeline run --deck decks/life_kingdoms.toml
	```

	The model stages skip taxa that start as left out, so Wikidata-only names cost no model time. If you include one on the review page later, run `enrich` and `verify` again. The model stages save after each taxon. If a run stops, start it again and it continues where it stopped. Each taxon takes one model call to write facts and one call per fact to verify it, so a deck of 30 taxa takes up to about 200 calls.

2. Run the rest. Without `--deck`, every command works on every file in `decks/`. If one deck fails, the others still run, and the summary at the end names the failed decks.

	```sh
	python -m pipeline run
	```

3. Open the review page:

	```sh
	python -m pipeline review
	```

	Go to http://127.0.0.1:8765 and pick a deck at the top left. Check every taxon the two sources disagree on, then approve or reject the facts.

4. Build the bundles:

	```sh
	python -m pipeline build
	```

	Each deck goes to `out/<deck id>.json`. The build also writes `out/catalog.json`, which lists every built deck with its prerequisites, sorted so each deck comes after the decks it requires. If a deck has unresolved problems, the build stops for that deck and lists what to fix.

To see progress at any point, run `python -m pipeline status`.

## Pick a second source for each deck

The `[crosscheck]` section of a deck file sets what COL is compared with. There are three kinds:

- `kind = "csv"` reads a curated specialist checklist, with one row per species and one column per rank. The mammal deck uses the Mammal Diversity Database this way. Trust is high, so every disagreement waits for your decision.
- `kind = "wikidata"` reads the names that Wikidata lists at the target rank, without taxa known only from fossils. It works for every group, but Wikidata holds old and duplicate names. Trust is low, so a name that only Wikidata has starts as left out, and a name that only COL has starts as included. The review page marks both so you can confirm them.
- `kind = "none"` skips the cross-check.

A specialist list beats Wikidata wherever one exists. Good candidates are AviList for birds, World Flora Online for plants, the Catalog of Fishes for fish, and the Reptile Database for reptiles. Export one as a species-level CSV with a column named after the target rank, then set `kind = "csv"` and `csv` to its path. To force a trust level, add `trust = "high"` or `trust = "low"`.

## Expect disagreements

Classification above the species level is partly a matter of convention, and the sources do not always agree. Three examples you will meet:

- COL's top levels follow the seven-kingdom scheme of Ruggiero and colleagues from 2015. Chromista and Protozoa in that scheme are not single branches of the evolutionary tree. Many textbooks now use groups such as SAR, Excavata, and Amoebozoa instead. The two protist decks will change more than any other deck, so treat them as advanced.
- Whales are their own order, Cetacea, in some sources. Others, including the MDD, put them inside Artiodactyla.
- COL puts all vascular plants in one phylum, Tracheophyta. Textbooks often split them into ferns, conifers, and flowering plants. The plant decks root at Tracheophyta so they lose no orders, whatever COL does with the classes.

When the sources disagree, the pipeline asks you instead of choosing. Use the reviewer note to explain the choice to learners. The app shows that note.

There are no decks for bacteria and archaea yet. Their phyla got new names in 2021, and many are known only from DNA, so there is little for a learner to hold on to.

## What each stage does

| Command | Writes | What it does |
|---|---|---|
| `fetch` | `01_col.json` | Resolves the latest COL Base Release to its fixed dataset key, then lists the accepted taxa at the target rank under the deck root, their child groups, and species counts. Leaves out extinct taxa and names in the deck's `exclude` list. |
| `crosscheck` | `02_crosscheck.json` | Compares COL with the second source. Each taxon is `both`, `col_only`, `checklist_only`, or `unchecked`. With a CSV source, also records child groups that only one source lists. |
| `link` | `03_links.json` | Finds each taxon in Wikidata by scientific name and a parent chain that reaches the deck root. Prefers the item with the target rank. Gets the English Wikipedia article and common names. |
| `articles` | `04_articles.json` | Downloads each article as plain text with its revision ID. Drops reference sections. |
| `enrich` | `05_proposals.json` | Asks the model for traits, fun facts, and member examples, each with a quote from the article. |
| `verify` | `06_verified.json` | Checks every fact. See the next section. |
| `review` | `review.json` | Serves the review page. Your decisions go to this file. |
| `build` | `out/<deck>.json`, `out/catalog.json` | Joins everything, applies your decisions, and refuses to build while problems remain. |

All stage files are in `work/<deck id>/`. The HTTP layer caches responses in `cache/`, so a rerun reads the same data. To fetch fresh data, add `--refresh`.

## How a fact gets checked

The `verify` stage rejects a fact if any of these checks fail:

- The quote is not in the article. The script compares the texts after it normalizes spacing, letter case, and curly quotes. A model cannot fake this check.
- The quote contains an ellipsis or is shorter than 25 characters.
- The fact has a number that the quote does not have. "1,400" and "1400" count as the same number.
- The fact is longer than 40 words.
- The verifier call says the quote does not fully support the fact. It looks for overstatement, such as "all" where the quote says "most".

Failed facts stay visible on the review page under **Failed verification**, but you cannot approve them. If you edit a fact while you approve it, the build checks its numbers against the quote again.

Edits can still make a fact wrong in ways a script can't see, so the bundle marks edited facts with `"edited": true`.

## Expect disagreements

COL and the MDD do not always agree. One example is whales. Some sources put them in their own order, Cetacea. Others, including the MDD, put them inside Artiodactyla. When the sources disagree, the pipeline asks you instead of choosing. Use the reviewer note to explain the choice to learners. The app shows that note.

## Troubleshooting

- **The Wikidata cross-check times out.** Large groups, such as all orders of vascular plants, can take longer than Wikidata allows. Use a specialist CSV for that deck, or set `kind = "none"`.
- **`Expected one accepted <rank> named <name> in COL`.** Either COL uses a different name or rank for the deck root, or ChecklistBank returned something unexpected. Search for the name on catalogueoflife.org first. If COL has it, look at the cached response in `cache/http` and compare it with `parse_hit` in `pipeline/col.py`.
- **The model server rejects the request.** Set `json_mode = false` in `config.toml`. The pipeline still finds the JSON object in a plain-text answer.
- **Most facts fail with "quote does not appear in the article".** The model is paraphrasing instead of copying. A larger model or `temperature = 0` usually helps. You can also set `verifier_model` to a stronger model than the one that writes facts.
- **The model runs out of context.** Lower `max_article_chars`.
- **You want to redo one taxon.** Run `python -m pipeline enrich --deck decks/mammal_orders.toml --only Chiroptera --force`, then the same command with `verify`.

## Add another deck

Copy a deck file and change `id`, `title`, `[root]`, `target_rank`, `requires`, and `[crosscheck]`. The root name and rank must match an accepted taxon in COL. The `link` stage looks up the root's Wikidata item. If it finds more than one, it stops and asks you to set `wikidata` under `[root]`. Leave out `[root]` for a deck that starts at the top of the tree. Supported ranks are domain, kingdom, phylum, class, order, family, and genus.

## Run the tests

```sh
python -m unittest discover -s tests -t .
```

The tests run every stage against fake APIs and a fake model, so they need no network.

## Licenses for the data

- The Catalogue of Life is CC BY 4.0. The bundle records the release version and DOI for the citation.
- Wikipedia text is CC BY-SA 4.0. The bundle stores the article URL and revision ID for every introduction and quote. Show that attribution in the app.
- Wikidata is CC0.
- Check the license of the MDD release you downloaded on its Zenodo page.

## Work on this repo with Claude Code

Run `claude` in the repo root. Claude Code reads `CLAUDE.md` at the start of each session, and that file points to the plan, the decisions, and the data-source notes in `docs/`. When a decision changes, update `docs/decisions.md` in the same commit, so the next session starts from the current state.

`.claude/settings.json` sets Claude Code to accept file edits without asking. It also pre-approves these commands:

- the test suite, `python -m unittest`
- every pipeline command, `python -m pipeline`
- `git status`, `git diff`, `git log`, `git add`, and `git commit`
- web fetches from the data sources and the Claude Code docs

Claude Code still asks before `git push` and before any other command, and it refuses `rm -rf`. The first time you run `claude` in the repo, it shows a workspace trust dialog that lists these rules, and they apply only after you accept. For personal changes, use `.claude/settings.local.json`, which git ignores.
