#!/usr/bin/env python3
"""Extract employee IDs from CSV/TSV/XLSX without fixed row counts."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


EMP_RE = re.compile(r"\b[A-Za-z]{2,10}\d{3,10}\b")
PREFERRED_HEADERS = {
    "emp_id",
    "employee_id",
    "employeeid",
    "员工id",
    "员工ID",
    "工号",
    "员工工号",
    "employee no",
    "employee_no",
}


def normalize(value: object) -> str:
    return str(value or "").strip().replace("\u200b", "")


def unique_ordered(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        key = normalize(value)
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def read_csv(path: Path) -> list[list[str]]:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return [row for row in csv.reader(f, delimiter=delimiter)]


def read_xlsx(path: Path) -> list[list[str]]:
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.findall(".//m:t", ns)))

        workbook = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        relmap = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels}
        first_sheet = workbook.find(".//m:sheet", ns)
        if first_sheet is None:
            return []
        rid = first_sheet.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]
        target = "xl/" + relmap[rid].lstrip("/")
        sheet = ET.fromstring(z.read(target))

        rows: list[list[str]] = []
        for row in sheet.findall(".//m:sheetData/m:row", ns):
            values: list[str] = []
            for cell in row.findall("m:c", ns):
                value_node = cell.find("m:v", ns)
                value = ""
                if value_node is not None:
                    value = value_node.text or ""
                    if cell.attrib.get("t") == "s":
                        idx = int(value)
                        value = shared[idx] if idx < len(shared) else value
                values.append(normalize(value))
            if any(values):
                rows.append(values)
        return rows


def choose_column(rows: list[list[str]]) -> int | None:
    if not rows:
        return None
    headers = [normalize(x) for x in rows[0]]
    normalized_headers = [h.lower().replace(" ", "").replace("-", "_") for h in headers]
    for idx, header in enumerate(headers):
        if header in PREFERRED_HEADERS or normalized_headers[idx] in PREFERRED_HEADERS:
            return idx

    scores: dict[int, int] = {}
    for row in rows[1:] if len(rows) > 1 else rows:
        for idx, value in enumerate(row):
            if EMP_RE.search(normalize(value)):
                scores[idx] = scores.get(idx, 0) + 1
    if not scores:
        return None
    return max(scores, key=scores.get)


def extract_ids(path: Path) -> list[str]:
    suffix = path.suffix.lower()
    rows = read_xlsx(path) if suffix == ".xlsx" else read_csv(path)
    col = choose_column(rows)
    if col is None:
        raise SystemExit(f"Could not find an employee ID column in {path}")

    start_row = 1 if rows and col < len(rows[0]) and not EMP_RE.search(rows[0][col]) else 0
    ids = []
    for row in rows[start_row:]:
        if col < len(row):
            value = normalize(row[col])
            match = EMP_RE.search(value)
            ids.append(match.group(0) if match else value)
    return unique_ordered(ids)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    ids = extract_ids(args.input)
    payload = {"employee_count": len(ids), "employee_ids": ids}
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
