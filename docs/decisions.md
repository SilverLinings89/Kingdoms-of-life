# Decisions

Each entry gives the decision, the reason, and what would make it worth changing. Add new decisions at the end.

## 1. The model never supplies classification data

Taxa, ranks, parents, children, and species counts come from COL and the second source. The local model only writes facts and judges whether a quote supports a fact.

Why: small local models invent plausible biology. Keeping them away from the structure means their mistakes can only reach facts, and every fact gets checked.

## 2. Every fact needs a quote that a script can find

The model must copy a passage of at least 25 characters from the article, character for character. `pipeline/textmatch.py` finds it with a plain string match after it normalizes spacing, letter case, and curly quotes. Every number in the fact must also appear in the quote. Then a second model call judges support, and a human approves.

Why: the string match is the one check a model cannot fake. The number check catches the most common kind of hallucination. The verifier catches overstatement, such as "all" where the quote says "most". The human catches the rest.

Revisit if the user's model fails the quote match so often that review becomes slow. Fuzzy matching is possible, but it weakens the guarantee.

## 3. Catalogue of Life Base Release, not the Extended Release

COL publishes a Base Release from scrutinized global sources and an Extended Release that adds data from other sources programmatically. The pipeline uses the Base Release through the alias `3LR`. It resolves that alias to a fixed dataset key once per run.

Why: the Base Release favors accuracy, and the game only needs well-known higher taxa, which the Base Release covers. The fixed key keeps a run from mixing two monthly releases.

## 4. Link to Wikipedia through Wikidata

The pipeline never searches Wikipedia by title. It finds the Wikidata item by scientific name and by a parent chain that reaches the deck root, then follows that item's sitelink.

Why: names repeat across kingdoms. "Proboscidea" names the elephant order and a plant genus. Codes of nomenclature only forbid homonyms inside their own scope, so anchoring to the deck root rules out most collisions.

The Wikidata rank is a tiebreaker, not a filter. Botanists often record a "division" where COL has a phylum, and some groups carry only a clade. Top-level decks have no anchor, so for them the rank is required.

## 5. Two trust levels for the second source

A curated specialist checklist is high trust, so every disagreement with COL waits for a human. Wikidata is low trust, so COL wins by default. Names that only COL has start included. Names that only Wikidata has start left out, and the model stages skip them. The review page marks every default so the reviewer can confirm it.

Why: Wikidata is available for every group but holds old and duplicate names. Without trust levels, reviewers would face many meaningless decisions in every deck. Specialist lists exist for only some groups.

Revisit per deck when a specialist list becomes available as a CSV, such as AviList for birds or World Flora Online for plants.

## 6. Mammal Diversity Database for mammals

The mammal deck cross-checks against the MDD from the American Society of Mammalogists. The user downloads the species CSV from Zenodo.

Why: it is the standard curated list for mammals, it is updated several times a year, and it ships as a CSV with an `order` column.

## 7. No Wikipedia dump

The pipeline fetches only the articles it needs through the Wikipedia API, with a descriptive User-Agent and a disk cache.

Why: the decks need a few hundred to a few thousand articles. The API is fast enough for that and polite at this volume. The cache makes reruns reproducible. A dump would add gigabytes of download and a parser for little gain.

## 8. Python standard library only

Why: the user runs the pipeline locally. No install step means no environment problems. The pipeline mostly does HTTP, JSON, and CSV work, which the standard library covers.

## 9. English

App text, Wikipedia articles, and common names are in English. `[wikipedia] lang` in each deck file is the switch if this changes.

## 10. Deck boundaries

- The kingdoms deck excludes viruses, because they are not cellular life, even though COL files them next to the kingdoms.
- The plant decks root at Tracheophyta. COL puts all vascular plants in that one phylum, while textbooks often split ferns, conifers, and flowering plants. A Tracheophyta root loses no orders, whatever COL does with the classes.
- The protist decks follow COL's Chromista and Protozoa, from the seven-kingdom scheme of Ruggiero and colleagues, 2015. Neither group is a single branch of the evolutionary tree, and many textbooks use supergroups such as SAR, Excavata, and Amoebozoa instead. The decks are marked advanced, and reviewer notes should say this.
- Bacteria and archaea have no decks yet. Their phyla were renamed in 2021, and many are known only from DNA, so there is little for a learner to hold on to.

Revisit any of these if the user wants a different teaching angle.

## 11. App stack: PWA with Capacitor

The app will be a TypeScript progressive web app, wrapped with Capacitor for Android and iOS. It has no backend and works offline from static deck bundles.

Why: one codebase for web and mobile, and the fastest path to a playable prototype. React Native with Expo was the alternative.
