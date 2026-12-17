# Trade data update and processing efficiency (2026-10-28)

## What was updated

The India panel in `comtrade_panel_output/processed/` stopped at **2018**. It now
runs to **2025**, fetched live from the UN Comtrade API with the subscription key
in `secrets/comtrade_primary_key.txt`.

```
python3 comtrade_update.py --start 2019 --end 2025     # 14 flow-years, 143 s
python3 build_india_panel.py --dense                   # merge + measurements
```

| | before | after |
|---|---|---|
| years | 2009–2018 | 2009–2025 |
| non-zero rows | 51 102 | 90 607 |
| storage | 33.5 MB CSV (dense) | 1.33 MB CSV.gz (sparse) |

New artefacts:

```
comtrade_panel_output/raw/update/699_{X,M}_{year}.csv.gz   2019-2025 raw pulls
comtrade_panel_output/raw/update/manifest.json             rows + sha256 per file
comtrade_panel_output/update_log.txt                       every request
comtrade_panel_output/processed/india_sitc4_2009_2025_long.csv.gz
comtrade_panel_output/processed/india_sitc4_2009_2025_dense.csv.gz   (--dense)
```

Annual totals over the 54-code universe (US$ bn, exports + imports):

```
2009 8.35   2012 15.63   2015 13.39   2018 16.01   2021 20.64   2024 18.72
2010 10.52  2013 15.11   2016 11.67   2019 16.19   2022 20.60   2025 20.27
2011 15.11  2014 15.33   2017 13.66   2020 12.92   2023 19.43
```

Data is current: India's 2025 annual series is published (total exports
US$ 445.8 bn; the panel's 54 SITC codes are a narrow subset of that).

## Why a new fetcher instead of the existing builder

`comtrade_panel_builder.py` still works, but three things blocked it here:

1. **The venv is broken.** `.venv/bin/python` dies with `Fatal Python error:
   init_fs_encoding` (moved `pyvenv.cfg` base prefix on the mounted volume), and
   `pip install` into the system interpreter is refused by PEP 668. `comtrade_update.py`
   talks to the REST endpoint with `requests` only — no `comtradeapicall`, no venv.
2. **Nothing was incremental.** Every run re-downloaded every year. The new
   script keeps a manifest of `(flow, year)` with row counts and sha256, so a
   second run is a no-op: `--force` is required to refetch.
3. **The 100 000-row response cap was unguarded.** Ask for too much and the API
   silently truncates at `maxRecords`, which is how a panel quietly loses rows.

## Measured API behaviour (worth knowing before scaling up)

| request shape | time | payload | outcome |
|---|---|---|---|
| `cmdCode=AG5`, all partners, 1 year | 77 s | 87 MB | **truncated at 100 000 rows** |
| `cmdCode=AG5`, `partnerCode=0`, 1 year | 5.7 s | 2.3 MB | complete world-level series |
| 25 explicit codes, all partners, 1 year | ~5 s | 170 KB | complete, 9 codes had data |
| single 5-digit code, all partners | 1.8 s | 131 KB | complete |

Take-aways:

- **Never ask for `AG5` with all partners in one call** — it blows the cap and
  costs 87 MB. Batch explicit codes instead.
- The rate limit is real (`HTTP 429 "Rate limit is exceeded. Try again in 1
  seconds."`). One request per ~1.05 s with backoff keeps a run clean.
- 14 flow-years took 143 s wall clock (42 requests, ~3.4 s each including the
  pacing sleep) — a full 2009–2025 refresh is a coffee break, not an overnight job.

**Confirmed on the fresh data:** in `699_X_2024.csv.gz` the `partnerCode == 0`
("World") rows are exactly 50.0 % of the file's total value — i.e. World repeats
the sum of all named partners. Any aggregate that does not drop partner 0
doubles every number.

## Processing improvements

Measured on this machine, same 54-code universe:

| representation | rows | disk | read | RAM |
|---|---|---|---|---|
| legacy dense `699_uniform_long_panel.csv` (2009–2018) | 240 840 | 33.5 MB | 0.21 s | 71.5 MB |
| new sparse `india_sitc4_2009_2025_long.csv.gz` (2009–2025) | 90 607 | **1.33 MB** | **0.09 s** | **25.1 MB** |

25× smaller on disk and 2.8× less memory *while covering seven more years*.

1. **Keep the panel sparse.** The zero-filled cartesian grid is 416 772 rows for
   90 607 real observations — only **21.7 % of the grid is non-zero**, a 4.6×
   inflation. Build the dense grid on demand (`build_india_panel.py --dense`,
   0.19 s) instead of storing it. Almost every analysis only needs the non-zero
   rows; the grid matters only when you need a rectangular matrix.
2. **gzip the CSV.** 33.5 MB → 1.33 MB with no schema change and a *faster*
   read (less I/O to decompress than to parse). Parquet would be better still,
   but `pyarrow` is not installed and PEP 668 blocks the install.
3. **Categorical/string dtypes.** `flow`, `cmd_desc`, `partner_desc` are
   low-cardinality; declaring them `category` and using
   `groupby(..., observed=True)` avoids materialising the unused combinations
   (the groupby over 240 840 rows dropped to 0.04 s). Do not bother for the
   numeric columns — `value_usd` must stay float64.
4. **Read only the columns you need.** `usecols=` on a 13-column UI catalogue
   versus 8 columns used cuts parse time and memory proportionally; the legacy
   `699_long_panel.csv` still carries `fobvalue`, `cifvalue` and other
   constants that nothing downstream reads.
5. **Pivot from sparse, not dense.** `pivot_table` on the sparse panel gives the
   3 320 × 54 year-partner matrix in 0.02 s.
6. **Cache the API pull per (flow, year).** The files are immutable once
   written and hash-checked; re-deriving a panel should never touch the network.

## Recommendations for the legacy builder

- Replace `build_complete_panel()`'s `MultiIndex.from_product` → `merge` →
  `fillna(0)` with the sparse table, and expose `--dense` for the cases that
  genuinely need the rectangle.
- Default the CLI to `.csv.gz`; keep plain CSV behind a flag.
- Add the manifest-based skip so `python comtrade_panel_builder.py` is cheap to
  re-run, and refuse to write a raw file whose `count` equals `maxRecords`.
- Fold `comtrade_update.py`'s fetch loop in (session reuse, 429 backoff, record
  cap guard) — it is a drop-in replacement for `comtrade_api.getFinalData`
  batches of `fetch_batch()`.

## Known follow-ups

- The Sankey scripts in `DATAWORLD/R7/comtrade_sankey/` still read
  `699_uniform_long_panel.csv` (2009–2018) because `load_flow()` filters on
  `flowDesc`/`primaryValue`. Pointing them at
  `india_sitc4_2009_2025_long.csv.gz` needs a small column-mapping branch —
  worth doing so the diagrams pick up 2019–2025.
- `saarc_agri_trade/` has its own fetcher and still ends at 2023; its 2019 rows
  are zero-filled from 0-byte raw files.
