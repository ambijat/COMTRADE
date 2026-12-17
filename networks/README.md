# networks/

Network visualisation work sitting next to the COMTRADE panel pipeline.

Two independent things live here:

1. **A reusable networkD3 corpus** — the six diagram families from
   <https://www.geeksforgeeks.org/r-language/networkd3-package-in-r/>,
   ingested into offline-ready tables.
2. **The India export Sankey** — built from this repo's own Comtrade output.

---

## 1. networkD3 corpus

```bash
python3 ingest_networks.py          # download + normalise (network needed once)
python3 ingest_networks.py --offline  # rebuild from cached raw JSON
Rscript networks.R                  # render all six to html/
Rscript networks.R force sankey     # render a subset
```

| id | function | dataset | size |
|---|---|---|---|
| `simple` | `simpleNetwork` | toy conversation graph | 9 edges / 10 nodes |
| `force` | `forceNetwork` | Les Misérables co-appearance | 77 nodes / 254 links |
| `sankey` | `sankeyNetwork` | UK energy flow | 48 nodes / 68 links |
| `radial` | `radialNetwork` | Flare class hierarchy | 252 nodes / 220 leaves |
| `dendro` | `dendroNetwork` | `USArrests` → `hclust(ave)` | 50 rows × 4 vars |
| `chord` | `chordNetwork` | hair-colour migration counts | 4×4, 100 000 total |

Layout:

```
data/            normalised CSVs (checked in, small)
data/raw/        cached upstream JSON + sha256 recorded in manifest.json
manifest.json    per-family schema, metrics, provenance, checksums
ingest_report.txt  human-readable run summary
networks.R       renderer, reads only from data/ (no network at plot time)
```

`ingest_networks.py` validates that every link index is inside the node range
before writing, and derives the columns the raw JSON lacks (node `size` from
degree, Sankey `energy_type` from the source-node prefix).

---

## 2. India trade Sankeys — moved

The India export/import Sankey work now lives in the R project, not here:

- `/run/media/ambijat/DATAWORLD/R7/comtrade_sankey/` — `sankey_india_export.R`,
  `sankey_india_import.R`, `sankey_common.R`, `reload_sankeys.R` + its README.
- Findings and rendering notes: `COMTRADE/ontology/SESSION_SANKEY_AND_MCPTOOLS_2026-10-28.md`.

Nothing in `networks/` is needed to run them; they only read
`comtrade_panel_output/processed/699_uniform_long_panel.csv`.

