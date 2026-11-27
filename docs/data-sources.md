# Data sources

The facts below were checked against live documentation in November 2026, unless the entry says otherwise. The last section lists what the code assumes but nobody has seen on a live run yet.

## Catalogue of Life (COL)

- Role: the classification for every deck.
- Website: https://www.catalogueoflife.org
- API: https://api.checklistbank.org. Reading needs no key or account.
- License: CC BY 4.0. Cite each release with its DOI. The bundle stores the DOI from the release metadata.

Facts:

- COL has a Base Release and an Extended Release, both published monthly. The Base Release only includes scrutinized global sources. The Extended Release adds names from other sources programmatically. The pipeline uses the Base Release.
- The alias `3LR` stands for the latest public release of dataset 3, the COL project. `COL2025` and similar aliases stand for annual releases. Monthly releases stay available for at least a year. Annual releases stay available permanently.
- Name search: `/dataset/{key}/nameusage/search`, with the parameters `q`, `rank`, `status`, `type` (`prefix`, `whole_words`, or `exact`), `limit`, and `offset`. Paging stops at 100,000 records.
- Subtree filter: `TAXON_ID={id}` limits a search to the descendants of one taxon.
- Other endpoints: `/dataset/{key}/tree` and `/dataset/{key}/tree/{id}/children` browse the tree. `/dataset/{key}/match/nameusage?q=` matches one name. `/dataset/{key}/taxon/{id}/info` returns full details, including common names.
- Downloads: full and partial ColDP and Darwin Core archives are available if the API is ever too slow.
- In 2026, GBIF replaced its own backbone taxonomy with the COL Extended Release. The old GBIF backbone was last updated in 2023. GBIF taxon keys are now Extended Release IDs. Base Release IDs are expected to match for the same taxon, but check a few before the app links to GBIF with them.

## Mammal Diversity Database (MDD)

- Role: the second source for the mammal orders deck.
- Download: https://zenodo.org/record/4139722 resolves to the latest version. Version 2.5 came out on 28 July 2026.
- Format: one CSV row per species, with columns that include `sciName`, `order`, `family`, and `genus`. Older releases write order and family names in capitals. `pipeline/crosscheck.py` normalizes the case.
- License: check the Zenodo record for the version you download, then put it in `decks/mammal_orders.toml`.

## Wikidata

- Role: links taxa to Wikipedia, supplies common names, and serves as the second source for most decks.
- Endpoint: https://query.wikidata.org/sparql, called with POST and `Accept: application/sparql-results+json`.
- License: CC0.

IDs used in `pipeline/wiki.py` and `pipeline/config.py`:

| ID | Meaning |
|---|---|
| P225 | taxon name |
| P105 | taxon rank |
| P171 | parent taxon |
| P1843 | taxon common name |
| P31 | instance of |
| Q146481, Q36732, Q38348, Q37517, Q36602, Q35409, Q34740 | the ranks domain, kingdom, phylum, class, order, family, genus |
| Q7377 | Mammalia |
| Q23038290 | fossil taxon, used to drop fossil-only taxa from the second source |

## Wikipedia

- Role: deck introductions, the quotes behind facts, and "read more" links in the app.
- Endpoint: `https://en.wikipedia.org/w/api.php` with `action=query`, `prop=extracts|revisions|info`, `explaintext=1`, `exsectionformat=wiki`, and `formatversion=2`.
- Etiquette: Wikimedia asks for a descriptive User-Agent with contact details. The pipeline sends the email from `config.toml`, waits between calls to the same host, and caches responses.
- License: CC BY-SA 4.0. The bundle stores the article URL and revision ID for every introduction and quote, and the app must show this attribution.

## Specialist lists for later

These lists can replace Wikidata as the second source if they are exported as species-level CSVs with a column per rank. None is wired in yet:

- AviList for birds
- World Flora Online for plants
- the Catalog of Fishes for fish
- the Reptile Database for reptiles

## Check on the first live run

The code assumes these things, and the offline tests encode them. Nobody has confirmed them against the live APIs yet. If one is wrong, fix the parser and update the fake responses in the tests to match.

1. **Search result shape.** The code expects `result[].usage.id`, `result[].usage.status`, `result[].usage.name.scientificName`, `result[].usage.name.rank`, `result[].usage.name.authorship`, and `result[].classification[]` with `id`, `name`, and `rank`. This follows the API docs and an open-source client. The `usage.extinct` flag is the least certain field. If it is missing, extinct taxa slip into decks, and the reviewer has to leave them out by hand.
2. **Counting with `limit=0`.** The code expects a search with `limit=0` to return `total` and no results.
3. **Release metadata.** The code expects `/dataset/3LR` to return `key`, `alias`, `version`, `issued`, `doi`, and `license`.
4. **Status values.** The code filters on `status=accepted` and `status=provisionally accepted`.
5. **Deck roots.** The deck files assume that COL has these accepted names at these ranks: the kingdoms Animalia, Plantae, Fungi, Chromista, and Protozoa; the phyla Chordata, Arthropoda, Mollusca, and Tracheophyta; and the classes Mammalia, Aves, and Insecta. `fetch` stops with a clear message if one is wrong.
6. **Viruses.** The kingdoms deck excludes "Viruses" on the assumption that COL lists them at kingdom level. If COL does not, the exclusion does nothing.
7. **The MDD `extinct` column.** The code counts species with `extinct` set to 1 as extinct. If the column is missing, it counts every species.
8. **Wikidata timeouts.** The second-source query walks parent chains. For a large group, such as all orders of vascular plants, it may exceed Wikidata's time limit. The fix is a CSV source or `kind = "none"` for that deck.
9. **Fossil taxon item.** Q23038290 is the least certain Wikidata ID. If it is wrong, fossil names show up as Wikidata-only, which is the low-trust default of left out. That costs review time but does no harm.
