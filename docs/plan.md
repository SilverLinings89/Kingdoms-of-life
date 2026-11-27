# Project plan

## Goal

Build a game that teaches biological classification at the levels a person can actually learn completely. The game has a learning mode and a testing mode, links to Wikipedia for details and fun facts, and runs on the web, Android, and iOS. Every fact in it has to be correct and traceable to a source.

## Which levels are learnable

The main ranks run domain, kingdom, phylum, class, order, family, genus, and species. The number of groups grows fast as you go down. These numbers are rough:

| Rank | Groups across all life |
|---|---|
| Domain | 3 |
| Kingdom | about 6 or 7, depending on the system |
| Phylum | about 100, of which about 35 are animal phyla |
| Class | several hundred |
| Order | about 1,500 to 2,000 |
| Family | over 10,000 |
| Genus | hundreds of thousands |
| Species | about 2 million described |

Phylum is the deepest rank a person can learn for all of life. Class works for animals and plants. Order works inside a group, for example mammals with about 27 orders, birds with about 40, and insects with about 30. Family works only inside a focused group, such as about 150 mammal families or about 250 bird families.

So the game uses layered decks. It covers all of life at kingdom and phylum level, then goes deeper into selected groups. The deck list and its unlock order are in the README under "The decks".

Two caveats shape the design. Ranks are not equal across groups, because a beetle family and a mammal family differ in age and diversity. Classification also changes as DNA studies reshuffle groups. The game shows each deck's source and release date, so a reshuffle becomes an update rather than an error.

## Data

The details are in `docs/data-sources.md`. In short:

- The Catalogue of Life Base Release supplies the structure. It is expert-vetted and released every month under CC BY 4.0.
- A second source checks COL. Specialist lists come first where they exist, such as the Mammal Diversity Database. Wikidata is the fallback for every other group.
- Wikidata connects each taxon to its Wikipedia article and common names.
- Wikipedia supplies introductions and the quotes behind every fact. The game links to it for deeper reading.

## Game design

### Learning mode

The tree of life starts covered in fog. Each taxon is a card with:

- the scientific name, rank, and common name,
- a short introduction from Wikipedia,
- two or three key traits,
- example members,
- a link to the full Wikipedia article.

When the learner masters every child of a group, the next level down appears. Watching the map clear is the main motivation.

### Testing mode

Several question types keep it from feeling like flashcards:

- Placement asks which group a taxon belongs to, such as which order bats belong to.
- Odd one out shows three members of one group and one impostor.
- Closer relative asks things like whether a whale is closer to a hippo or a shark. These questions teach evolution, not only names.
- Traits to taxon gives traits, such as hollow bones, feathers, and a beak, and asks for the group.
- Tree building has the learner drag groups into the right branch.

The tree itself supplies wrong answers. Siblings under the same parent make hard distractors and distant groups make easy ones, so difficulty scales without hand-tuning.

### Progress

FSRS schedules the reviews. It is the open-source spaced-repetition algorithm that Anki uses, and it has a TypeScript implementation. On top of that come streaks, XP, and a species of the day.

## Tech stack

- The pipeline is Python with the standard library only. It runs on the user's machine as a build step and talks to the user's local OpenAI-compatible model.
- The app will be TypeScript, built as a progressive web app and wrapped with Capacitor for Android and iOS. Most code carries over unchanged. React Native with Expo was the alternative. Capacitor keeps the first version simpler.
- The app has no backend. It ships the deck bundles as static files, stores progress on the device, and works offline. Full Wikipedia articles open in the browser.

## Phases

1. **Data pipeline.** Written and covered by tests. Next, run it against the live APIs, starting with `life_kingdoms`, then review and build the first decks. Status: done in code, live run pending.
2. **Game prototype.** Build learning mode, testing mode, spaced repetition, and the fog map for one or two decks. The app reads `out/catalog.json` and the deck bundles described in `docs/bundle-format.md`. Status: not started.
3. **All decks.** Run the pipeline for every deck, review them, and add a deck picker that follows the prerequisites in the catalog. Status: not started.
4. **Polish and mobile.** Add sound, animation, and onboarding, then the Capacitor builds for Android and iOS. Status: not started.

## Open questions

- Is the user's local model good enough at copying exact quotes? The first live run of `enrich` and `verify` will show this. If too many facts fail, try a larger model, `temperature = 0`, or a stronger `verifier_model`.
- How large are the bigger decks, such as fungus classes and vascular plant orders? `fetch` prints the sizes. Very large decks may need splitting.
- Should the protist decks follow COL's Chromista and Protozoa, or a modern supergroup scheme? See `docs/decisions.md`.
- Should images come later from Wikimedia Commons? Each image has its own license, so this needs per-image attribution.
