"""
Intra-SAARC agricultural trade fetch (read-only with respect to metadata).

Pulls UN Comtrade data for the 8 SAARC members as reporters, all partners,
HS 2-digit chapters 01-24 (agriculture and food), flows import + export,
years 2015-2023.

- Reads ONLY the subscription key text file.
- Does NOT read or modify any metadata/config JSON.
- Writes outputs to a new folder: saarc_agri_trade/
"""

from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import comtradeapicall

BASE_DIR = Path(__file__).resolve().parent
KEY_PATH = BASE_DIR / "secrets" / "comtrade_primary_key.txt"
OUT_DIR = BASE_DIR / "saarc_agri_trade"
RAW_DIR = OUT_DIR / "raw"
OUT_DIR.mkdir(parents=True, exist_ok=True)
RAW_DIR.mkdir(parents=True, exist_ok=True)

SAARC = {
    "4": "Afghanistan",
    "50": "Bangladesh",
    "64": "Bhutan",
    "699": "India",
    "462": "Maldives",
    "524": "Nepal",
    "586": "Pakistan",
    "144": "Sri Lanka",
}

YEARS = list(range(2015, 2024))
HS_CODES = [f"{i:02d}" for i in range(1, 25)]  # 01..24
FLOWS = {"import": "M", "export": "X"}


def fetch(key, reporter_code, flow_code, year):
    payload = comtradeapicall.getFinalData(
        key,
        typeCode="C",
        freqCode="A",
        clCode="HS",
        period=str(year),
        reporterCode=reporter_code,
        cmdCode=",".join(HS_CODES),
        flowCode=flow_code,
        partnerCode=None,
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
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list):
            return pd.DataFrame(data)
    return pd.DataFrame()


def main():
    key = KEY_PATH.read_text(encoding="utf-8").strip()
    frames = []
    total_calls = len(SAARC) * len(YEARS) * len(FLOWS)
    done = 0
    for reporter_code, reporter_name in SAARC.items():
        for year in YEARS:
            for flow_name, flow_code in FLOWS.items():
                try:
                    df = fetch(key, reporter_code, flow_code, year)
                    if not df.empty:
                        df = df.copy()
                        df["__reporter"] = reporter_name
                        df["__flow"] = flow_name
                        df["__year"] = int(year)
                        frames.append(df)
                    done += 1
                    print(f"[{done}/{total_calls}] {reporter_name} {year} {flow_name}: {len(df)} rows", flush=True)
                except Exception as exc:
                    done += 1
                    print(f"[{done}/{total_calls}] {reporter_name} {year} {flow_name}: ERROR {exc}", flush=True)
                time.sleep(0.3)  # gentle pacing

    if not frames:
        print("No data collected.", flush=True)
        return

    all_raw = pd.concat(frames, ignore_index=True)
    all_raw.to_csv(OUT_DIR / "raw_all_rows.csv", index=False)

    # ---- normalized long panel ----
    col = {c.lower(): c for c in all_raw.columns}

    def get(*cands):
        for c in cands:
            if c in col:
                return all_raw[col[c]]
        return None

    long = pd.DataFrame()
    long["year"] = pd.to_numeric(get("refyear", "period"), errors="coerce")
    long["reporter_code"] = get("reportercode").astype(str)
    long["reporter_name"] = get("__reporter")
    long["partner_code"] = get("partnercode").astype(str)
    long["partner_name"] = get("partnerdesc").astype(str)
    long["flow"] = get("__flow")
    long["cmd_code"] = get("cmdcode").astype(str)
    long["cmd_desc"] = get("cmddesc").astype(str)
    long["value_usd"] = pd.to_numeric(
        get("primaryvalue", "fobvalue", "cifvalue"), errors="coerce"
    ).fillna(0.0)
    long["netwgt_kg"] = pd.to_numeric(get("netwgt"), errors="coerce").fillna(0.0)
    long = long.dropna(subset=["year"])
    long["year"] = long["year"].astype(int)
    long.to_csv(OUT_DIR / "long_panel.csv", index=False)

    # ---- intra-regional vs total summary ----
    saarc_codes = set(SAARC.keys())
    long["is_intra"] = long["partner_code"].isin(saarc_codes) & long["reporter_code"].isin(saarc_codes)
    long["is_world"] = long["partner_code"] == "0"

    summary = (
        long.groupby(["year", "flow"])["value_usd"]
        .agg(
            intra_saarc=lambda s: s[long.loc[s.index, "is_intra"]].sum(),
            total_all_partners="sum",
        )
        .reset_index()
    )
    summary["intra_share_pct"] = (
        summary["intra_saarc"] / summary["total_all_partners"].replace(0, pd.NA) * 100
    ).round(3)
    summary.to_csv(OUT_DIR / "intra_saarc_share.csv", index=False)

    # ---- bilateral intra-SAARC matrix (latest year, exports) ----
    latest = long["year"].max()
    bilat = (
        long[(long["flow"] == "export") & (long["is_intra"]) & (long["year"] == latest)]
        .groupby(["reporter_name", "partner_name"])["value_usd"]
        .sum()
        .reset_index()
        .rename(columns={"value_usd": f"export_usd_{latest}"})
    )
    bilat.to_csv(OUT_DIR / "bilateral_intra_saarc_exports.csv", index=False)

    print("\n=== DONE ===", flush=True)
    print(f"Raw rows: {len(all_raw)}", flush=True)
    print(f"Long panel rows: {len(long)}", flush=True)
    print(f"Summary saved to: {OUT_DIR}", flush=True)
    print(summary.to_string(index=False), flush=True)


if __name__ == "__main__":
    main()
