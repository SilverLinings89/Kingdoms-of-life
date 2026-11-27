# Bundle format

`python -m pipeline build` writes one bundle per deck to `out/<deck id>.json`, plus `out/catalog.json`. The app reads only these files. `pipeline/build.py` produces both, and `BUNDLE_SCHEMA` in that file is the version number. Raise it whenever a field changes meaning or disappears.

## catalog.json

```json
{
	"schema": 1,
	"decks": [
		{
			"id": "life-kingdoms",
			"title": "Kingdoms of life",
			"rank": "kingdom",
			"root": null,
			"requires": [],
			"taxa": 7,
			"file": "life-kingdoms.json",
			"built": "2026-11-27T12:00:00+00:00",
			"missing_prerequisites": [],
			"level": 1
		}
	]
}
```

| Field | Meaning |
|---|---|
| `id` | Deck ID, also the bundle file name without `.json`. |
| `rank` | The rank every taxon in the deck has. |
| `root` | Scientific name of the group the deck covers. `null` means all of life. |
| `requires` | Deck IDs the learner should finish first. |
| `taxa` | Number of taxa in the bundle. |
| `missing_prerequisites` | Required decks that have no bundle yet. |
| `level` | Depth in the prerequisite chain. A deck with no prerequisites is level 1. The list is sorted by level, then by ID. |

## Deck bundle

```json
{
	"schema": 1,
	"deck": {
		"id": "mammal-orders",
		"title": "Orders of mammals",
		"rank": "order",
		"root": "Mammalia",
		"requires": ["chordate-classes"],
		"built": "2026-11-27T12:00:00+00:00"
	},
	"sources": [
		{"name": "Catalogue of Life", "role": "classification", "version": "...", "issued": "...",
		 "doi": "...", "license": "...", "retrieved": "..."},
		{"name": "Mammal Diversity Database", "role": "cross-check and species counts", "kind": "csv",
		 "trust": "high", "version": "2.5", "url": "https://zenodo.org/record/4139722"},
		{"name": "Wikidata", "role": "links and common names", "license": "CC0 1.0"},
		{"name": "Wikipedia", "role": "introductions and fact quotes", "license": "CC BY-SA 4.0",
		 "note": "Each taxon lists the article revision its text came from."}
	],
	"taxa": [
		{
			"id": "chiroptera",
			"name": "Chiroptera",
			"rank": "order",
			"common_name": "bats",
			"authorship": "...",
			"col_id": "...",
			"classification": ["...", "Mammalia"],
			"children": {"rank": "family", "names": ["...", "..."]},
			"species_count": {"value": 0, "source": "Mammal Diversity Database"},
			"source_agreement": "both",
			"wikidata": "Q...",
			"wikipedia": {"title": "Bat", "url": "https://en.wikipedia.org/wiki/Bat", "revid": 0,
			              "intro": "First paragraph of the article."},
			"facts": [
				{"id": "3f2a9c01de", "kind": "trait", "text": "...", "quote": "...", "edited": false}
			],
			"note": ""
		}
	]
}
```

The values in this example are placeholders. Real values come from a build.

### Taxon fields

| Field | Meaning |
|---|---|
| `id` | Lowercase slug of the scientific name. It is stable across builds as long as the name stays the same. |
| `name` | Accepted scientific name from COL, or from the second source if a reviewer included a name that only it has. |
| `common_name` | English common name from Wikidata, or the reviewer's edit. It can be empty. |
| `col_id` | COL taxon ID. It is `null` for names that only the second source has. |
| `classification` | Ancestor names from COL, from the top down, without the taxon itself. |
| `children` | Accepted COL groups one rank down. The app can use them as example members and as distractors in the next deck. |
| `species_count` | Accepted species count. A count from the specialist list is preferred, and the COL count is the fallback. `source` says which one it is. |
| `source_agreement` | One of `both`, `col_only`, `checklist_only`, or `unchecked`. A value other than `both` means a reviewer decided to include the taxon. The app can show the reviewer note in that case. |
| `wikipedia.intro` | First paragraph of the article, verbatim. Show it with attribution to the article and its revision. |
| `facts` | Approved facts only. `kind` is `trait`, `fun`, or `member`. `quote` is the verbatim passage that supports the fact. `edited` is `true` when a reviewer changed the model's wording. |
| `note` | Reviewer note for learners. It can be empty. |

### Guarantees

A bundle from `build` guarantees these things:

- Every included taxon passed review. A missing decision stops the build.
- Every fact passed all automatic checks, and a reviewer approved it.
- Every number in a fact's text appears in its quote, including after reviewer edits.

`build` warns but does not stop when a taxon has fewer than two approved traits. The traits-to-taxon question type should skip such taxa.
