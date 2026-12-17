# Session note: India trade Sankeys + the R MCP server (2026-10-28)

Cross-reference for the `COMTRADE` workspace. The deliverables live **outside**
this repo, in the R project on the same machine:

```
/run/media/ambijat/DATAWORLD/R7/comtrade_sankey/
    README.md                  how to run, config table, gotchas
    sankey_common.R            shared filters, grouping, zoom/fit renderer
    sankey_india_export.R      India (exporter) -> commodity -> partner
    sankey_india_import.R      partner -> commodity -> India (importer)
    data/*.csv                 aggregated link/node tables
    html/*.html                standalone self-contained pages
```

Nothing was added to the `COMTRADE` tree for this work; the scripts only *read*
`comtrade_panel_output/processed/699_uniform_long_panel.csv`.

## What was built

Two networkD3 Sankeys over the India panel, sharing one renderer:

| | rows | total | links / nodes |
|---|---|---|---|
| exports, 2009–2018 | 33 915 | US$ 41.14 bn | 186 / 28 |
| imports, 2009–2018 | 15 073 | US$ 25.58 bn | 182 / 28 |

The import chart is the horizontal mirror of the export one: origin country →
commodity → India, with India pinned to the right-hand column.

## Findings about the panel (worth keeping)

- **There is no `india_trade_export` file** in `comtrade_panel_output/processed/`.
  The real export/import panel is `699_uniform_long_panel.csv` (54 SITC codes ×
  216 named partners × 2009–2018, zero-filled). `india_trade_long_panel.csv`
  holds only 3 commodities for 2009–10; `india_import_long_panel.csv` is
  similarly thin. Any trade visualisation should start from the `699_*` files.
- **`partnerCode == 0` / `World` is an aggregate that duplicates the partner
  rows.** On the export side it is US$ 41.58 bn against US$ 41.58 bn of named
  partners — including both doubles the total. Region codes (`Areas, nes`,
  `Other Asia, nes`, `Bunkers`, `Free Zones`, `Special Categories`, …) behave the
  same way. Dropping them removes 954 export rows / US$ 42.01 bn and 1 160
  import rows / US$ 26.05 bn.
- **`cmdCode` / `partnerCode` must be read as text.** As integers the leading
  zeros disappear (SITC `01` → `1`) and section/chapter grouping breaks silently.
- The zero-filled uniform panel invents rows for year × partner × commodity
  combinations that never occurred; filter `primaryValue > 0` before aggregating.

Unrelated but found while surveying: `saarc_agri_trade`'s 2019 rows are
zero-filled because the raw `50_*_2019` files are 0 bytes.

## The R MCP server (mcptools + btw)

Configured in `~/.config/Code/User/mcp.json` (backup alongside it):

```json
"r-mcptools": {
  "type": "stdio",
  "command": "Rscript",
  "args": ["-e", "setwd('.../COMTRADE/networks'); btw::btw_mcp_server(tools = btw::btw_tools('run_r','docs_help_page','env_describe_environment','files_read'))"]
}
```

- `mcptools` alone exposes only `list_r_sessions` / `select_r_session`; the
  useful tools come from `btw` (`btw_tool_run_r`, docs, env, files).
- It routes to the **live RStudio session** (`commandArgs()` reports
  `"RStudio" "--interactive"`), so code runs in the project you are sitting in,
  not in a detached process.
- `btw_tool_run_r` resets the working directory to the RStudio project dir on
  every call — the `setwd()` in the launch args is irrelevant. Use absolute
  paths, or `setwd()` as the first statement of each call.
- `networkD3` 0.4.1 is installed in that session's library.

## Rendering notes kept for reuse

- `sankeyNetwork()` has no zoom argument. Zoom was added by attaching
  `d3.zoom` to the widget's `<svg>` in `htmlwidgets::onRender()` and writing the
  composed transform onto the plot `<g>` (the `<g>` already carries the margin
  as a transform, so the zoom has to be concatenated, not assigned).
- `saveWidget(selfcontained = TRUE)` still creates an unused
  `<name>_files/` folder; delete it, the HTML really is self-contained.
- The standalone template sets `body{padding:10px}` — that shifts the diagram
  off-centre and produces scrollbars. Override it.
- The RStudio Viewer renders the widget in its own iframe and ignores the saved
  file's CSS, so sizing has to be imposed from inside the widget: set the widget
  element and its parent to `100%`, convert the svg's pixel size into a
  `viewBox`, and let it stretch.

## Later in the same session: data refresh, then the diagrams

### 1. Panel extended to 2025

`comtrade_update.py --start 2019 --end 2025` pulled 14 flow-years (39,505 rows)
in 143 s with no failures; a re-run skips everything in 0.0 s. Merged with the
historical rows into `india_sitc4_2009_2025_long.csv.gz`: **90,607 non-zero rows,
1.33 MB**, versus the legacy dense panel's 240,840 rows / 33.5 MB for *fewer*
years. Dense grid is 78 % padding (4.6× inflation).

Two API facts worth keeping: the response cap is 100,000 rows (`cmdCode=AG5`
with all partners silently truncates after 77 s / 87 MB), and the rate limit
throws 429 at roughly 1 request per second. Details in
`docs/PROCESSING_EFFICIENCY_2026-10-28.md`.

### 2. Sankeys moved to the R project

`DATAWORLD/R7/comtrade_sankey/` now holds:

| file | role |
|---|---|
| `sankey_common.R` | paths, panel discovery (both schemas), filters, grouping, stats, page chrome |
| `sankey_render.js` | the renderer: colour, viewBox fit, zoom, tooltips, hover focus, frame player |
| `sankey_india_export.R` / `_import.R` | one pool → one diagram, for one flow |
| `sankey_india_animated.R` | all years as frames, with the player |
| `build_year_pages.R` | one page per year + `html/index.html` |
| `reload_sankeys.R` | rebuild and walk both diagrams through the Viewer |

Both flows now read the merged panel, so the diagrams cover 2009–2025.

### 3. What the diagrams carry now

- Values on hover (exact US$ and share of total), node hover focus, zoom/pan.
- A collapsible colour legend that is generated from the same map that colours
  the ink.
- A stats cartouche: total, partners, top-5 share, HHI, and last-year change.
- A year player (slider, play/pause, speed, arrow keys) on the animated pages.

### 4. Findings the chips made visible

| | total 2025 | partners | top-5 share | HHI |
|---|---|---|---|---|
| exports | US$ 6.4 bn | 196 | 51 % | 954 |
| imports | US$ 3.7 bn | 103 | 69 % | 2116 |

Imports are about twice as concentrated as exports and stable there across the
decade. That is invisible in the ribbons alone.

### 5. networkD3 constraints that cost the most time

- The widget is **static**: `HTMLWidgets.getInstance(el)` returns an object with
  no `renderValue`. Frame swaps rewrite the payload `<script data-for>` and call
  `HTMLWidgets.staticRender()`.
- `staticRender()` **skips elements with `html-widget-static-bound`**; without
  removing the class first the diagram disappears for good.
- Sankey node datums have **no `index`** — match by object identity.
- A fixed `viewBox` letterboxes the plot; derive it from `g.getBBox()`.
- `sizingPolicy(defaultWidth = "100%")` collapses the Viewer iframe to nothing.
- A `colourScale` passed from R drifts from an R-side legend, because
  `d3.scaleOrdinal` orders its own domain.

These are captured as a reusable skill: `~/.claude/skills/networkd3-interactive-sankey/SKILL.md`.

### 6. Two articles requested and not readable

Both Medium pieces (GeeksforGeeks-style networkD3 walkthrough; gganimate bar-race
charts) sit behind the Medium interstitial / Cloudflare challenge. Nothing in the
implementation is derived from them; the animation follows `gganimate`'s *idea*
(discrete frames + player, stable categories) since `gganimate` cannot drive an
htmlwidget.

---

## OPEN ISSUE for the next session: the RStudio Viewer was never verified

**Status: unresolved. Nothing built in this session was ever rendered inside the
RStudio Viewer.**

### What happened

The `r-mcptools` MCP server (mcptools + btw, configured in
`~/.config/Code/User/mcp.json` as `r-mcptools`) worked for the first few calls —
it routed `btw_tool_run_r` into the live RStudio session
(`commandArgs()` reported `"RStudio" "--interactive"`) and rendered the first
Sankey there. Partway through the session every subsequent call was rejected:

```
ERROR while calling tool: Tool mcp_r_mcptools_se_btw_tool_run_r is currently
disabled by the user, and cannot be called.
```

It stayed disabled to the end. From that point the assistant had **no channel
into the RStudio process at all** — `Rscript` in a terminal can build the HTML
but has no Viewer to print into.

### Consequence: what "verified" actually means in this record

Every claim of verification above came from the **saved standalone HTML opened in
a browser**, asserted through Playwright (DOM queries, computed styles, event
dispatch) — not from the Viewer. Concretely verified that way:

- link/node counts per frame (168–187 links, 28 nodes)
- tooltip text and that it becomes visible (`opacity: 1`, "… · 26.96 % of total")
- hover focus (`stroke-opacity` 0.06 on 170 of 187 ribbons, 0.9 on the node's own)
- node vs legend colour agreement (`rgb(78,121,167)` for India in both)
- `viewBox` derived from content, diagram filling the window
- the year player: prev/next, wrap-around, play/pause icon, speed select, slider

### Explicitly UNVERIFIED in the Viewer

1. Whether the widget actually fills the **Viewer pane** — `sizingPolicy` is
   capped at 1200×780 px with `viewer.fill = TRUE`; the earlier blank pane was
   caused by `defaultWidth/Height = "100%"`, and the fix has never been seen in
   the Viewer.
2. Whether the **frame player** works inside the Viewer iframe, where
   `HTMLWidgets.staticRender()` and the `script[data-for]` swap must resolve
   against the iframe's own document rather than the outer page.
3. Whether the control bar (appended to `document.body`) is positioned correctly
   in the Viewer, and whether it collides with RStudio's own toolbar.
4. Whether `print(widget)` from `reload_sankeys.R` shows both diagrams in
   sequence without the Viewer sticking on the first.

### How to close it next session

1. Re-enable the server: VS Code → MCP view → start `r-mcptools` (entry already
   exists in `mcp.json`; nothing to reconfigure). Confirm with
   `list_r_sessions` / a trivial `btw_tool_run_r`.
2. Run in the live session:
   ```r
   source("/run/media/ambijat/DATAWORLD/R7/comtrade_sankey/reload_sankeys.R")
   ```
   Expect: export diagram, then import diagram, each filling the pane.
3. Run the animation and step it **in the Viewer**:
   ```r
   source("/run/media/ambijat/DATAWORLD/R7/comtrade_sankey/sankey_india_animated.R")
   ```
   (set `CONFIG$flow <- "Import"` for the mirrored one). Check the player bar is
   visible and `showFrame()` actually redraws — this is the item most likely to
   fail, because it depends on `staticRender()` behaving the same inside the
   Viewer iframe.
4. If the player does not appear in the Viewer, the fallback is the saved HTML
   page (already working); record that as the supported path and drop the Viewer
   claim from the README.

### Note on the tool being disabled

If the server is being disabled deliberately (cost, safety, or because it was
pointed at the wrong session), that is fine — but then the Viewer is permanently
out of reach and the README should stop implying otherwise. Decide which it is
before the next round of diagram work.

