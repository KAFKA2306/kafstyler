#!/usr/bin/env python3
"""Fail when Item 631 evidence seed rows do not match their CSV headers."""

from __future__ import annotations

import csv
from pathlib import Path


SEEDS = {
    Path("dbt/seeds/item631_sui_agnes_settings.csv"): 31,
    Path("dbt/seeds/item631_sui_agnes_observations.csv"): 11,
}


def main() -> int:
    for path, expected_rows in SEEDS.items():
        with path.open(encoding="utf-8", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            header = next(reader)
            if not header or len(set(header)) != len(header):
                raise ValueError(f"{path}: header is empty or has duplicate columns")
            data_rows = 0
            invalid = []
            for line_number, row in enumerate(reader, start=2):
                data_rows += 1
                if len(row) != len(header):
                    invalid.append((line_number, len(row)))
        if invalid:
            raise ValueError(f"{path}: header has {len(header)} fields; bad rows: {invalid}")
        if data_rows != expected_rows:
            raise ValueError(f"{path}: expected {expected_rows} data rows, found {data_rows}")
        print(f"PASS {path}: {data_rows} rows, {len(header)} columns, all widths match")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
