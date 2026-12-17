# =============================================================================
# build_wide_matrices.py
#   Converts the fetched Comtrade SITC4 long-format raw data into the same
#   wide-matrix layout used by the sasia3 workbench:
#       data/<country>/{import,export}/<year>.csv
#   Format (mirrors the UNCTAD export matrices the pipeline already consumes):
#       column 1 = Product  (e.g. "001 Live animals other than animals of ...")
#       columns 2.. = partner countries, one column each
#       cells = trade value (US$), missing -> ".." sentinel
#       one CSV per (country, flow, year)
# =============================================================================
from __future__ import annotations

from pathlib import Path
import pandas as pd

WORKBENCH = Path("/media/ambijat/DATAWORLD/R7/SASIA2026/sasia3")
RAW_DIR = WORKBENCH / "data" / "raw" / "comtrade" / "raw"
OUT_ROOT = WORKBENCH / "data"

COUNTRIES = {"india": "india", "pakistan": "pakistan"}
FLOWS = ["import", "export"]
YEARS = list(range(2013, 2025))


def build_year_matrix(year: int, country: str, flow: str) -> pd.DataFrame:
    """Return a wide Product x partner matrix for one (country, flow, year)."""
    file = RAW_DIR / f"{country}_{flow}_{year}.csv"
    if not file.exists():
        return pd.DataFrame()
    df = pd.read_csv(file, low_memory=False)

    # product label: "cmdCode cmdDesc"
    df["__product"] = df["cmdCode"].astype(str).str.zfill(3) + " " + df["cmdDesc"].astype(str)

    # Normalise partner names to what the sasia3 R scripts expect:
    #   - "USA" -> "United States of America"  (scripts grep "United.States")
    #   - drop the "World" total row (would double-count in rowSums)
    partner_rename = {"USA": "United States of America"}
    df["partnerDesc"] = df["partnerDesc"].replace(partner_rename)
    df = df[df["partnerDesc"] != "World"]

    # pivot: rows = product, columns = partner, values = primaryValue
    pivot = df.pivot_table(
        index="__product",
        columns="partnerDesc",
        values="primaryValue",
        aggfunc="sum",
        fill_value=0,
    )

    # replace zero with the ".." missing sentinel to match existing matrices
    pivot = pivot.replace(0, "..")
    pivot = pivot.reset_index().rename(columns={"__product": "Product"})
    return pivot


def main() -> None:
    for country in COUNTRIES:
        for flow in FLOWS:
            out_dir = OUT_ROOT / country / flow
            out_dir.mkdir(parents=True, exist_ok=True)
            for year in YEARS:
                mat = build_year_matrix(year, country, flow)
                if mat.empty:
                    print(f"SKIP {country} {flow} {year}: no data", flush=True)
                    continue
                out = out_dir / f"{year}.csv"
                mat.to_csv(out, index=False)
                print(f"{country} {flow} {year}: {mat.shape[0]} products x {mat.shape[1]-1} partners -> {out}", flush=True)

    print("\n=== DONE ===", flush=True)


if __name__ == "__main__":
    main()
