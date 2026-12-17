#!/usr/bin/env python3
"""
build_india_panel.py
====================
Merge the historical panel with the incremental update into one typed long
table, and show what the dense (zero-filled) form costs.

Input
  comtrade_panel_output/processed/699_long_panel.csv        2009-2018, raw rows
  comtrade_panel_output/raw/update/699_{X,M}_{year}.csv.gz  2019-2025, update

Output
  comtrade_panel_output/processed/india_sitc4_2009_2025_long.csv.gz   (sparse)
  comtrade_panel_output/processed/india_sitc4_2009_2025_dense.csv.gz  (--dense)

The sparse form keeps only rows the API actually reported. The dense form is
the cartesian grid over year x partner x commodity x flow used by the legacy
pipeline - useful for matrix algebra, ruinous as a storage format: in the
2009-2018 panel only 21 % of the grid carries a non-zero value.

Usage
  python3 build_india_panel.py            # sparse + metrics
  python3 build_india_panel.py --dense    # also build the zero-filled grid
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
OUT_DIR = BASE_DIR / "comtrade_panel_output" / "processed"
UPDATE_DIR = BASE_DIR / "comtrade_panel_output" / "raw" / "update"
LEGACY = OUT_DIR / "699_long_panel.csv"

FLOW_NAMES = {"X": "export", "M": "import",
              "Export": "export", "Import": "import"}

COLUMNS = ["year", "flow", "partner_code", "partner_desc",
           "cmd_code", "cmd_desc", "value_usd", "net_wgt"]


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')}  {msg}", flush=True)


def read_legacy(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, dtype={"cmdCode": str, "partnerCode": str})
    out = pd.DataFrame({
        "year": pd.to_numeric(frame["period"], errors="coerce").astype("Int16"),
        "flow": frame["flowCode"].map(FLOW_NAMES).astype("category"),
        "partner_code": frame["partnerCode"].astype("string"),
        "partner_desc": frame["partnerDesc"].astype("category"),
        "cmd_code": frame["cmdCode"].astype("string"),
        "cmd_desc": frame["cmdDesc"].astype("category"),
        "value_usd": pd.to_numeric(frame["primaryValue"], errors="coerce"),
        "net_wgt": pd.to_numeric(frame.get("netWgt"), errors="coerce"),
    })
    return out


def read_update(directory: Path) -> pd.DataFrame:
    files = sorted(directory.glob("699_*_*[0-9].csv.gz"))
    if not files:
        raise SystemExit(f"no update files in {directory}; run comtrade_update.py")
    parts = []
    for path in files:
        frame = pd.read_csv(path, dtype={"cmdCode": str, "partnerCode": str})
        parts.append(pd.DataFrame({
            "year": pd.to_numeric(frame["period"], errors="coerce").astype("Int16"),
            "flow": frame["flowCode"].map(FLOW_NAMES).astype("category"),
            "partner_code": frame["partnerCode"].astype("string"),
            "partner_desc": frame["partnerDesc"].astype("category"),
            "cmd_code": frame["cmdCode"].astype("string"),
            "cmd_desc": frame["cmdDesc"].astype("category"),
            "value_usd": pd.to_numeric(frame["primaryValue"], errors="coerce"),
            "net_wgt": pd.to_numeric(frame["netWgt"], errors="coerce"),
        }))
    log(f"update: {len(files)} files, {sum(len(p) for p in parts):,} rows")
    return pd.concat(parts, ignore_index=True)


def make_dense(sparse: pd.DataFrame) -> pd.DataFrame:
    """The legacy cartesian grid: every year x partner x commodity x flow."""
    years = sorted(sparse["year"].dropna().unique())
    partners = sorted(sparse["partner_code"].dropna().unique())
    codes = sorted(sparse["cmd_code"].dropna().unique())
    flows = sorted(sparse["flow"].dropna().astype(str).unique())

    grid = pd.MultiIndex.from_product(
        [years, flows, codes, partners],
        names=["year", "flow", "cmd_code", "partner_code"],
    ).to_frame(index=False)

    merged = grid.merge(
        sparse.groupby(["year", "flow", "cmd_code", "partner_code"],
                       observed=True, as_index=False)["value_usd"].sum(),
        on=["year", "flow", "cmd_code", "partner_code"],
        how="left",
    )
    merged["value_usd"] = merged["value_usd"].fillna(0.0)
    return merged


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", type=Path, default=LEGACY)
    parser.add_argument("--update-dir", type=Path, default=UPDATE_DIR)
    parser.add_argument("--dense", action="store_true")
    args = parser.parse_args(argv)

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    legacy = read_legacy(args.legacy)
    log(f"legacy: {len(legacy):,} rows in {time.perf_counter()-t0:.2f}s")

    t0 = time.perf_counter()
    update = read_update(args.update_dir)
    log(f"update parsed in {time.perf_counter()-t0:.2f}s")

    t0 = time.perf_counter()
    panel = pd.concat([legacy, update], ignore_index=True)
    panel = panel[panel["value_usd"].fillna(0) > 0]          # drop zero/NaN rows
    panel = panel.drop_duplicates(subset=["year", "flow", "cmd_code", "partner_code"])
    panel = panel.sort_values(["year", "flow", "cmd_code", "partner_code"],
                              ignore_index=True)
    log(f"merged: {len(panel):,} non-zero rows in {time.perf_counter()-t0:.2f}s")

    sparse_path = OUT_DIR / "india_sitc4_2009_2025_long.csv.gz"
    panel[COLUMNS].to_csv(sparse_path, index=False, compression="gzip")
    log(f"sparse written: {sparse_path.name} "
        f"({sparse_path.stat().st_size/1024/1024:.2f} MB)")

    print("\n--- coverage ---")
    print(panel.groupby("year", observed=True)
          .agg(rows=("value_usd", "size"), total_usd=("value_usd", "sum"))
          .assign(total_usd=lambda d: (d.total_usd / 1e9).round(2))
          .rename(columns={"total_usd": "total_bn_usd"})
          .to_string())

    if args.dense:
        t0 = time.perf_counter()
        dense = make_dense(panel)
        elapsed = time.perf_counter() - t0
        dense_path = OUT_DIR / "india_sitc4_2009_2025_dense.csv.gz"
        dense.to_csv(dense_path, index=False, compression="gzip")
        non_zero = int((dense["value_usd"] > 0).sum())
        log(f"dense built in {elapsed:.2f}s: {len(dense):,} rows, "
            f"{non_zero:,} non-zero ({non_zero/len(dense)*100:.1f} %), "
            f"{dense_path.stat().st_size/1024/1024:.2f} MB")
        log(f"dense inflation x{len(dense)/len(panel):.1f} over sparse")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
