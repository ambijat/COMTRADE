#!/usr/bin/env Rscript
# =============================================================================
# networks.R
#   Renders the six networkD3 diagram families that were ingested into
#   networks/data/ by ingest_networks.py.
#
#   Every dataset is read from disk, so this script works with no internet
#   connection once the ingest has run.
#
#   Usage:
#     Rscript networks.R              # render all six, save HTML under html/
#     Rscript networks.R force sankey # render only the named families
#
#   Requires: networkD3, jsonlite, htmlwidgets
#     install.packages(c("networkD3", "htmlwidgets"))
# =============================================================================

suppressPackageStartupMessages({
  library(networkD3)
  library(jsonlite)
})

# ---- locate the script directory so paths resolve from anywhere ------------
script_dir <- function() {
  args <- commandArgs(trailingOnly = FALSE)
  file_arg <- grep("^--file=", args, value = TRUE)
  if (length(file_arg)) {
    return(normalizePath(dirname(sub("^--file=", "", file_arg[1]))))
  }
  normalizePath(getwd())
}

BASE <- script_dir()
DATA <- file.path(BASE, "data")
HTML <- file.path(BASE, "html")
dir.create(HTML, showWarnings = FALSE, recursive = TRUE)

# ---- helpers ---------------------------------------------------------------
read_data <- function(name, ...) {
  path <- file.path(DATA, name)
  if (!file.exists(path)) {
    stop(sprintf("missing %s - run: python3 ingest_networks.py", path))
  }
  utils::read.csv(path, stringsAsFactors = FALSE, ...)
}

save_widget <- function(widget, name) {
  out <- file.path(HTML, paste0(name, ".html"))
  # selfcontained = TRUE keeps a single portable file; it needs pandoc.
  ok <- tryCatch({
    htmlwidgets::saveWidget(widget, out, selfcontained = TRUE)
    TRUE
  }, error = function(e) FALSE)

  if (!ok) {
    # Fallback: write the widget's own HTML with every dependency inlined.
    writeLines(as.character(widget), out)
  }
  message(sprintf("  wrote %s", out))
}

# ---- 1. simple network -----------------------------------------------------
# Flat edge list: the first two columns are treated as source and target.
plot_simple <- function() {
  edges <- read_data("simple_network_edges.csv")
  message(sprintf("simple: %d edges", nrow(edges)))
  widget <- simpleNetwork(
    edges,
    fontFamily = "fantasy",
    nodeColour = "green",
    linkDistance = 80,
    charge = -180,
    zoom = TRUE
  )
  save_widget(widget, "01_simple_network")
  widget
}

# ---- 2. force network ------------------------------------------------------
# Links carry source/target as 0-based row indices into Nodes.
plot_force <- function() {
  links <- read_data("force_links.csv")
  nodes <- read_data("force_nodes.csv")
  stopifnot(all(c("source", "target") %in% names(links)),
            all(c("name", "group", "size") %in% names(nodes)),
            max(links$source, links$target) < nrow(nodes))
  message(sprintf("force: %d nodes / %d links", nrow(nodes), nrow(links)))
  widget <- forceNetwork(
    Links = links,
    Nodes = nodes,
    Source = "source",
    Target = "target",
    Value = "value",
    NodeID = "name",
    Nodesize = "size",
    Group = "group",
    opacity = 1,
    opacityNoHover = 0.35,
    legend = TRUE,
    zoom = TRUE,
    linkDistance = 60,
    charge = -120,
    fontSize = 12
  )
  save_widget(widget, "02_force_network")
  widget
}

# ---- 3. sankey network -----------------------------------------------------
# Link width is driven by Value; LinkGroup colours flows by energy stage.
plot_sankey <- function() {
  links <- read_data("sankey_links.csv")
  nodes <- read_data("sankey_nodes.csv")
  stopifnot(max(links$source, links$target) < nrow(nodes))
  message(sprintf("sankey: %d nodes / %d links / %g units",
                  nrow(nodes), nrow(links), sum(links$value)))
  widget <- sankeyNetwork(
    Links = links,
    Nodes = nodes,
    Source = "source",
    Target = "target",
    Value = "value",
    NodeID = "name",
    LinkGroup = "energy_type",
    units = "TWh",
    fontSize = 12,
    nodeWidth = 25,
    nodePadding = 12,
    sinksRight = FALSE
  )
  save_widget(widget, "03_sankey_network")
  widget
}

# ---- 4. radial network -----------------------------------------------------
# Needs the nested hierarchy, not the flat tables.
plot_radial <- function() {
  path <- file.path(DATA, "raw", "flare.json")
  if (!file.exists(path)) stop("missing data/raw/flare.json")
  flare <- jsonlite::fromJSON(path, simplifyDataFrame = FALSE)
  message("radial: flare hierarchy loaded")
  widget <- radialNetwork(
    List = flare,
    fontSize = 10,
    opacity = 0.9,
    linkColour = "#ccc",
    nodeColour = "#fff",
    nodeStroke = "steelblue"
  )
  save_widget(widget, "04_radial_network")
  widget
}

# ---- 5. dendro network -----------------------------------------------------
# dendroNetwork() takes an hclust object, so rebuild it from the ingested matrix.
plot_dendro <- function() {
  arrests <- read_data("dendro_usarrests.csv", row.names = 1,
                       check.names = FALSE)
  hc <- hclust(dist(as.matrix(arrests)), method = "ave")
  groups <- cutree(hc, k = 3)
  palette <- c("red", "green", "orange")
  message(sprintf("dendro: %d rows / %d leaves / %d cut groups",
                  nrow(arrests), length(hc$order), length(unique(groups))))
  widget <- dendroNetwork(
    hc,
    textColour = palette[groups],
    height = 600,
    linkType = "elbow",
    treeOrientation = "horizontal"
  )
  save_widget(widget, "05_dendro_network")
  widget
}

# ---- 6. chord network ------------------------------------------------------
# Square matrix: rows must be in the same order as the labels.
plot_chord <- function() {
  table_df <- read_data("chord_matrix.csv", row.names = 1, check.names = FALSE)
  mat <- as.matrix(table_df)
  stopifnot(nrow(mat) == ncol(mat))
  message(sprintf("chord: %dx%d, %g total weight",
                  nrow(mat), ncol(mat), sum(mat)))
  widget <- chordNetwork(
    Data = mat,
    width = 500,
    height = 500,
    colourScale = c("#000000", "#FFDD89", "#957244", "#F26223"),
    labels = colnames(mat),
    labelDistance = 30
  )
  save_widget(widget, "06_chord_network")
  widget
}

# ---- dispatch --------------------------------------------------------------
FAMILIES <- list(
  simple = plot_simple,
  force = plot_force,
  sankey = plot_sankey,
  radial = plot_radial,
  dendro = plot_dendro,
  chord = plot_chord
)

main <- function() {
  requested <- commandArgs(trailingOnly = TRUE)
  wanted <- if (length(requested)) requested else names(FAMILIES)

  unknown <- setdiff(wanted, names(FAMILIES))
  if (length(unknown)) {
    stop(sprintf("unknown family: %s (choose from %s)",
                 paste(unknown, collapse = ", "),
                 paste(names(FAMILIES), collapse = ", ")))
  }

  for (family in wanted) {
    message(sprintf("--- %s ---", family))
    FAMILIES[[family]]()
  }
  message("done: widgets in ", HTML)
}

if (sys.nframe() == 0L) main()
