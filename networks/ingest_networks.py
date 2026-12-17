#!/usr/bin/env python3
"""
ingest_networks.py
==================
Ingests the six networkD3 diagram families documented at
https://www.geeksforgeeks.org/r-language/networkd3-package-in-r/

For each family it writes a normalised, offline-usable dataset under networks/data/
so the R side (networks.R) never has to hit the network at plot time.

Six families handled
--------------------
  simple   simpleNetwork()   - flat edge list only
  force    forceNetwork()    - links(source,target,value) + nodes(name,group,size)
  sankey   sankeyNetwork()   - links + nodes (+ link group from source-node prefix)
  radial   radialNetwork()   - nested tree  -> flat nodes/links
  dendro   dendroNetwork()   - numeric matrix -> hclust input
  chord    chordNetwork()    - square adjacency matrix + labels

Sources
-------
  remote (jsDelivr, networkD3 repo JSONdata/)
      energy.json       (Sankey / UK energy flow)
      flare.json        (Radial / Flare class hierarchy)
      miserables.json   (Force / Les Miserables co-appearance graph)
  local (data shipped with this ingest, taken from the page's worked examples)
      simple edges, hair-colour chord matrix
  derived at ingest time
      USArrests -> CSV via Rscript, so the dendrogram is reproducible
      node sizes for the force graph (degree), sankey link energy_type

Usage
-----
    python3 ingest_networks.py            # download + rebuild everything
    python3 ingest_networks.py --offline  # reuse cached raw JSON, no network

Outputs
-------
    networks/data/*.csv, *.json
    networks/manifest.json
    networks/ingest_report.txt
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
RAW_DIR = DATA_DIR / "raw"

USER_AGENT = "comtrade-networks-ingest/1.0 (+teaching corpus)"
TIMEOUT = 60

# --------------------------------------------------------------------------
# provenance table: one row per networkD3 family
# --------------------------------------------------------------------------
UPSTREAM = "https://cdn.jsdelivr.net/gh/christophergandrud/networkD3@master/JSONdata"

SOURCES: Dict[str, str] = {
    "energy": f"{UPSTREAM}/energy.json",
    "flare": f"{UPSTREAM}/flare.json",
    "miserables": f"{UPSTREAM}/miserables.json",
}

# Toy conversation graph plotted in the page's Simple Network section.
SIMPLE_EDGES: List[Tuple[str, str]] = [
    ("A", "C"), ("A", "B"), ("A", "D"), ("A", "E"),
    ("B", "K"), ("C", "J"), ("B", "G"), ("D", "H"), ("C", "I"),
]

# Hair-colour group migration counts (4 groups, square, rows = origin group).
CHORD_LABELS: List[str] = ["red", "brown", "blond", "gray"]
CHORD_MATRIX: List[List[int]] = [
    [11975, 1951, 8010, 1013],
    [5871, 10048, 16145, 990],
    [8916, 2060, 8090, 940],
    [2868, 6171, 8045, 6907],
]


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def log(msg: str) -> None:
    print(msg, flush=True)


def fetch(name: str, url: str, offline: bool) -> Tuple[Path, str, str]:
    """Return (cached path, sha256, provenance note). Falls back to cache."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    dest = RAW_DIR / f"{name}.json"

    if not offline:
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                payload = response.read()
            if not payload:
                raise ValueError("empty response body")
            dest.write_bytes(payload)
            note = f"downloaded {len(payload)} bytes from {url}"
        except Exception as exc:  # network may be unavailable on a mounted disk
            if not dest.exists():
                raise SystemExit(f"ERROR: cannot download {name}: {exc}") from exc
            note = f"download failed ({exc}); reused cache"
    else:
        if not dest.exists():
            raise SystemExit(f"ERROR: --offline but no cache for {name}")
        note = "offline: reused cache"

    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    log(f"  {name:<11} {note}")
    return dest, digest, note


def write_csv(path: Path, header: List[str], rows: List[List[Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def read_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


# --------------------------------------------------------------------------
# per-family builders
# --------------------------------------------------------------------------
def build_simple() -> Dict[str, Any]:
    """Flat edge list: two character columns, no node table (simpleNetwork rule)."""
    write_csv(DATA_DIR / "simple_network_edges.csv", ["source", "target"],
              [[a, b] for a, b in SIMPLE_EDGES])
    nodes = sorted({n for pair in SIMPLE_EDGES for n in pair})
    return {
        "files": ["data/simple_network_edges.csv"],
        "columns": {"source": "character", "target": "character"},
        "metrics": {"edges": len(SIMPLE_EDGES), "nodes": len(nodes)},
    }


def build_chord() -> Dict[str, Any]:
    """Square matrix, labelled on both axes so the CSV is self-describing."""
    rows = [[CHORD_LABELS[r]] + CHORD_MATRIX[r] for r in range(len(CHORD_MATRIX))]
    write_csv(DATA_DIR / "chord_matrix.csv", ["origin"] + CHORD_LABELS, rows)
    total = sum(sum(row) for row in CHORD_MATRIX)
    return {
        "files": ["data/chord_matrix.csv"],
        "columns": {"origin": "label", "cells": "integer counts"},
        "metrics": {"groups": len(CHORD_LABELS), "total_weight": total},
    }


def build_force(raw: Path) -> Dict[str, Any]:
    """Les Miserables: links(source,target,value) + nodes(name,group,size)."""
    payload = read_json(raw)
    nodes = payload["nodes"]
    links = payload["links"]

    index_of = {node["name"]: i for i, node in enumerate(nodes)}
    degree = [0] * len(nodes)
    link_rows: List[List[Any]] = []
    for link in links:
        source, target = int(link["source"]), int(link["target"])
        degree[source] += 1
        degree[target] += 1
        link_rows.append([source, target, link.get("value", 1)])

    node_rows = [
        [i, node["name"], node.get("group", 1), degree[i]]
        for i, node in enumerate(nodes)
    ]

    write_csv(DATA_DIR / "force_links.csv", ["source", "target", "value"], link_rows)
    write_csv(DATA_DIR / "force_nodes.csv", ["id", "name", "group", "size"], node_rows)

    bad = [
        (s, t) for s, t, _ in link_rows
        if not (0 <= s < len(nodes) and 0 <= t < len(nodes))
    ]
    if bad:
        raise SystemExit(f"ERROR: force links out of range: {bad[:5]}")

    return {
        "files": ["data/force_links.csv", "data/force_nodes.csv"],
        "columns": {
            "links": ["source (0-based)", "target (0-based)", "value"],
            "nodes": ["id", "name", "group", "size=degree(d)]"],
        },
        "metrics": {
            "nodes": len(nodes),
            "links": len(links),
            "groups": len({n.get("group", 1) for n in nodes}),
            "isolated_nodes": sum(1 for d in degree if d == 0),
        },
        "note": "size is computed as node degree at ingest time; source JSON has no size column",
        "index_of_first": index_of[nodes[0]["name"]],
    }


def build_sankey(raw: Path) -> Dict[str, Any]:
    """UK energy flow: nodes(name) + links(source,target,value,energy_type)."""
    payload = read_json(raw)
    nodes = payload["nodes"]
    links = payload["links"]

    names = [node["name"] for node in nodes]
    link_rows: List[List[Any]] = []
    for link in links:
        source, target = int(link["source"]), int(link["target"])
        if not (0 <= source < len(nodes) and 0 <= target < len(nodes)):
            raise SystemExit(f"ERROR: sankey link out of range: {source}->{target}")
        # Stage group = leading token of the source node label
        # ("Agricultural 'waste'" -> "Agricultural").
        stage = names[source].split(" ")[0]
        link_rows.append([source, target, link["value"], stage])

    write_csv(DATA_DIR / "sankey_nodes.csv", ["id", "name"],
              [[i, name] for i, name in enumerate(names)])
    write_csv(
        DATA_DIR / "sankey_links.csv",
        ["source", "target", "value", "energy_type"],
        link_rows,
    )

    total_flow = sum(row[2] for row in link_rows)
    return {
        "files": ["data/sankey_links.csv", "data/sankey_nodes.csv"],
        "columns": {
            "links": ["source (0-based)", "target (0-based)", "value", "energy_type"],
            "nodes": ["id", "name"],
        },
        "metrics": {
            "nodes": len(names),
            "links": len(link_rows),
            "total_flow": total_flow,
            "link_groups": len({row[3] for row in link_rows}),
        },
    }


def build_radial(raw: Path) -> Dict[str, Any]:
    """Flare hierarchy: keep the nested tree, also emit flat nodes/links."""
    tree = read_json(raw)

    nodes: List[List[Any]] = []
    links: List[List[Any]] = []

    def walk(node: Dict[str, Any], parent: int, depth: int) -> int:
        idx = len(nodes)
        nodes.append([idx, node.get("name", ""), parent, depth, node.get("size", 0)])
        if parent >= 0:
            links.append([parent, idx])
        for child in node.get("children", []) or []:
            walk(child, idx, depth + 1)
        return idx

    walk(tree, -1, 0)

    write_csv(DATA_DIR / "radial_nodes.csv",
              ["id", "name", "parent", "depth", "size"], nodes)
    write_csv(DATA_DIR / "radial_links.csv", ["source", "target"], links)

    return {
        "files": ["data/raw/flare.json", "data/radial_nodes.csv", "data/radial_links.csv"],
        "columns": {
            "nodes": ["id", "name", "parent (-1 = root)", "depth", "size"],
            "links": ["source", "target"],
        },
        "metrics": {
            "nodes": len(nodes),
            "links": len(links),
            "max_depth": max(row[3] for row in nodes),
            "leaves": sum(1 for row in nodes if row[4] > 0),
        },
    }


def build_dendro() -> Dict[str, Any]:
    """USArrests exported through R so hclust() is reproducible from CSV."""
    dest = DATA_DIR / "dendro_usarrests.csv"
    script = (
        'x <- as.matrix(USArrests); '
        f'write.csv(x, "{dest}", row.names = TRUE, quote = FALSE)'
    )
    try:
        subprocess.run(["Rscript", "-e", script], check=True,
                       capture_output=True, text=True, timeout=120)
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", "") or exc
        raise SystemExit(f"ERROR: Rscript could not export USArrests: {detail}")

    with dest.open(encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    header, body = rows[0], [r for r in rows[1:] if r]
    return {
        "files": ["data/dendro_usarrests.csv"],
        "columns": {"matrix": header[1:], "rows": "US state names"},
        "metrics": {
            "observations": len(body),
            "variables": len(header) - 1,
            "clustering": "hclust(dist(.), method='ave') -> cutree(k=3)",
        },
    }


# --------------------------------------------------------------------------
# manifest
# --------------------------------------------------------------------------
def family_manifest() -> List[Dict[str, Any]]:
    page = "https://www.geeksforgeeks.org/r-language/networkd3-package-in-r/"
    return [
        {
            "id": "simple",
            "title": "Simple Network",
            "function": "simpleNetwork",
            "input_shape": "data.frame(source, target[, value])",
            "htmlwidget": True,
            "section": page + "#simple-network",
        },
        {
            "id": "force",
            "title": "Force Network",
            "function": "forceNetwork",
            "input_shape": "Links(source,target,value) + Nodes(name,group,size)",
            "htmlwidget": True,
            "section": page + "#force-network",
        },
        {
            "id": "sankey",
            "title": "Sankey Network",
            "function": "sankeyNetwork",
            "input_shape": "Links(source,target,value) + Nodes(name[,group])",
            "htmlwidget": True,
            "section": page + "#sankey-network",
        },
        {
            "id": "radial",
            "title": "Radial Network",
            "function": "radialNetwork",
            "input_shape": "nested list/tree (name, children, size)",
            "htmlwidget": True,
            "section": page + "#radial-network",
        },
        {
            "id": "dendro",
            "title": "Dendro Network",
            "function": "dendroNetwork",
            "input_shape": "hclust object (from a distance matrix)",
            "htmlwidget": True,
            "section": page + "#dendro-network",
        },
        {
            "id": "chord",
            "title": "Chord Network",
            "function": "chordNetwork",
            "input_shape": "square numeric matrix (n x n)",
            "htmlwidget": True,
            "section": page + "#chord-network",
        },
    ]


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true",
                        help="reuse cached raw JSON instead of downloading")
    args = parser.parse_args()

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    log("Downloading / reusing upstream datasets")
    raw_paths: Dict[str, Path] = {}
    hashes: Dict[str, Dict[str, str]] = {}
    for name, url in SOURCES.items():
        path, digest, note = fetch(name, url, args.offline)
        raw_paths[name] = path
        hashes[name] = {"url": url, "sha256": digest, "origin": note}

    log("\nBuilding normalised datasets")
    built: Dict[str, Dict[str, Any]] = {}
    built["simple"] = build_simple()
    log("  simple      ok")
    built["force"] = build_force(raw_paths["miserables"])
    log("  force       ok")
    built["sankey"] = build_sankey(raw_paths["energy"])
    log("  sankey      ok")
    built["radial"] = build_radial(raw_paths["flare"])
    log("  radial      ok")
    built["dendro"] = build_dendro()
    log("  dendro      ok")
    built["chord"] = build_chord()
    log("  chord       ok")

    families = []
    for spec in family_manifest():
        spec = dict(spec)
        spec.update(built[spec["id"]])
        families.append(spec)

    manifest = {
        "corpus": "networkD3 diagram families",
        "page": "https://www.geeksforgeeks.org/r-language/networkd3-package-in-r/",
        "package": "networkD3 (R)",
        "ingested_by": "ingest_networks.py",
        "renderer": "networks.R",
        "upstream": hashes,
        "families": families,
    }
    (BASE_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )

    lines = ["networkD3 ingest report", "=" * 60,
             "page: " + manifest["page"], ""]
    for spec in families:
        metrics = ", ".join(f"{k}={v}" for k, v in spec["metrics"].items())
        lines.append(f"{spec['id']:<8} {spec['function']:<15} {metrics}")
        lines.append(f"         files: {', '.join(spec['files'])}")
    lines += ["", "upstream checksums"]
    for name, meta in hashes.items():
        lines.append(f"  {name:<11} {meta['sha256']}  ({meta['origin']})")

    report = "\n".join(lines) + "\n"
    (BASE_DIR / "ingest_report.txt").write_text(report, encoding="utf-8")
    log("\n" + report)

    return 0


if __name__ == "__main__":
    sys.exit(main())
