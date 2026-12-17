# =============================================================================
# fetch_comtrade_sitc4.py
#   Fetches UN Comtrade SITC Rev.4 (S4) 3-digit trade data for the sasia3
#   workbench: India (699) and Pakistan (586), imports + exports, 2009-2024.
#
# WINDOW: 2009-2024 (Comtrade SITC Rev.4 coverage starts ~2009; user wants the
#         latest window ending at 2024).
#
# OUTPUT (written under the sasia3 workbench):
#   data/raw/comtrade/raw/<reporter>_<flow>_<year>.csv      (long format, API rows)
#   data/raw/comtrade/long_<country>.csv                     (normalized long panel)
#   data/raw/comtrade/wide_<country>_<flow>.csv              (wide: year x product)
#
# Uses the working COMTRADE workflow's subscription key + installed package.
# Key is read from /media/ambijat/SOPRANO2/GPT_workflow/COMTRADE/secrets/.
# =============================================================================
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pandas as pd
import comtradeapicall

# --- paths ------------------------------------------------------------------
WORKBENCH = Path("/media/ambijat/DATAWORLD/R7/SASIA2026/sasia3")
KEY_PATH = Path("/media/ambijat/SOPRANO2/GPT_workflow/COMTRADE/secrets/comtrade_primary_key.txt")
S4_META = Path("/media/ambijat/SOPRANO2/GPT_workflow/COMTRADE/reference/metadata/classificationS4.json")

RAW_DIR = WORKBENCH / "data" / "raw" / "comtrade" / "raw"
RAW_DIR.mkdir(parents=True, exist_ok=True)

REPORTERS = {"india": "699", "pakistan": "586"}
FLOWS = {"import": "M", "export": "X"}
# WINDOW (user preference): core 2015-2024 (10 years) plus nearby buffer years
# 2013-2014 to compensate for any missing data -> 2013..2024 (12 years).
# Comtrade SITC Rev.4 coverage is complete for this range (>=257/262 codes).
YEARS = list(range(2013, 2025))
# All 262 SITC4 3-digit codes fit in one cmdCode string (~1047 chars), so one
# API call per (country, flow, year) is enough: 2 x 2 x 12 = 48 calls.
BATCH = 1000


def load_sitc4_codes() -> list[str]:
    """Return the 262 SITC Rev.4 3-digit codes (001..971)."""
    payload = json.loads(S4_META.read_text(encoding="utf-8"))
    codes = sorted(
        r["id"] for r in payload["results"]
        if r["id"].isdigit() and len(r["id"]) == 3
    )
    if not codes:
        raise RuntimeError("No SITC4 3-digit codes found in metadata")
    return codes


def chunked(items: list, size: int):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def fetch(key: str, reporter: str, flow_code: str, year: int, codes: list[str]) -> pd.DataFrame:
    payload = comtradeapicall.getFinalData(
        key,
        typeCode="C",
        freqCode="A",
        clCode="S4",
        period=str(year),
        reporterCode=reporter,
        cmdCode=",".join(codes),
        flowCode=flow_code,
        partnerCode=None,          # all partners
        partner2Code=None,
        customsCode=None,
        motCode=None,
        maxRecords=250000,
        format_output="JSON",
        aggregateBy=None,
        breakdownMode="classic",
        countOnly=None,
        includeDesc=True,
    )
    if isinstance(payload, pd.DataFrame):
        return payload
    if isinstance(payload, list):
        return pd.DataFrame(payload)
    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        return pd.DataFrame(payload["data"])
    return pd.DataFrame()


def main() -> None:
    key = KEY_PATH.read_text(encoding="utf-8").strip()
    codes = load_sitc4_codes()
    print(f"SITC4 3-digit codes: {len(codes)}  years: {YEARS[0]}..{YEARS[-1]}", flush=True)

    total = len(REPORTERS) * len(FLOWS) * len(YEARS)
    done = 0
    errors = []
    collected = []

    for country, rep in REPORTERS.items():
        for flow_name, flow_code in FLOWS.items():
            for year in YEARS:
                done += 1
                try:
                    df = fetch(key, rep, flow_code, year, codes)
                    if not df.empty:
                        df = df.copy()
                        df["__flow"] = flow_name
                        df["__year"] = int(year)
                        df["__reporter"] = country
                        df.to_csv(RAW_DIR / f"{country}_{flow_name}_{year}.csv", index=False)
                        collected.append(df)
                    print(f"[{done}/{total}] {country} {year} {flow_name}: {len(df)} rows", flush=True)
                except Exception as exc:
                    errors.append(f"{country} {year} {flow_name}: {exc}")
                    print(f"[{done}/{total}] {country} {year} {flow_name}: ERROR {exc}", flush=True)
                time.sleep(0.5)

    if not collected:
        print("No data collected.", flush=True)
        sys.exit(1)

    all_raw = pd.concat(collected, ignore_index=True)

    # ---- normalized long panel (columns matching Comtrade API) ----
    col = {c.lower(): c for c in all_raw.columns}

    def g(*cands):
        for c in cands:
            if c in col:
                return all_raw[col[c]]
        return None

    long = pd.DataFrame()
    long["year"] = pd.to_numeric(g("refyear"), errors="coerce")
    long["flow"] = g("__flow")
    long["reporter"] = g("__reporter")
    long["reporter_code"] = g("reportercode").astype(str)
    long["partner_code"] = g("partnercode").astype(str)
    long["partner_name"] = g("partnerdesc").astype(str)
    long["cmd_code"] = g("cmdcode").astype(str)
    long["cmd_desc"] = g("cmddesc").astype(str)
    long["value_usd"] = pd.to_numeric(g("primaryvalue"), errors="coerce").fillna(0.0)
    long = long.dropna(subset=["year", "cmd_code", "partner_name"])
    long["year"] = long["year"].astype(int)

    for country in REPORTERS:
        sub = long[long["reporter"] == country].copy()
        sub.to_csv(WORKBENCH / "data" / "raw" / "comtrade" / f"long_{country}.csv", index=False)

    all_raw.to_csv(WORKBENCH / "data" / "raw" / "comtrade" / "raw_all.csv", index=False)

    print("\n=== DONE ===", flush=True)
    print(f"Total raw rows: {len(all_raw)}", flush=True)
    print(f"Long panel rows: {len(long)}", flush=True)
    print(f"Errors: {len(errors)}", flush=True)
    if errors:
        print("First 10 errors:", flush=True)
        for e in errors[:10]:
            print("  -", e, flush=True)
    print(f"Output: {WORKBENCH / 'data' / 'raw' / 'comtrade'}", flush=True)


if __name__ == "__main__":
    main()
