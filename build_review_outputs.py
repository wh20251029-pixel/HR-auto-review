#!/usr/bin/env python3
"""Build final review outputs from audited HR records.

Produces:
- review_results.json
- review_results.csv
- review_results.xlsx
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile


CSV_COLUMNS = [
    "employee_id",
    "attachment_count",
    "attachment_names",
    "system_name",
    "id_legal_name",
    "id_gender",
    "id_birth_date",
    "id_age",
    "id_valid_from",
    "id_valid_to",
    "degree_name",
    "degree_level",
    "degree_school",
    "degree_major",
    "degree_graduation_date",
    "degree_certificate_no",
    "contract_employer",
    "contract_employee_name",
    "contract_employee_id",
    "contract_title",
    "contract_term_from",
    "contract_term_to",
    "contract_probation",
    "name_match",
    "id_not_expired",
    "age_in_range",
    "surname_top20",
    "no_glasses",
    "has_exception",
    "exception_reasons",
]


def parse_date(value: object) -> date | None:
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y年%m月%d日"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def calc_age(birth: date, today: date) -> int:
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def load_audit(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        records = payload
        return {
            "processed_employee_count": len(records),
            "exception_count": sum(1 for item in records if item.get("has_exception")),
            "exception_employee_ids": [
                item.get("employee_id") or item.get("emp_id")
                for item in records
                if item.get("has_exception")
            ],
            "records": records,
        }
    if isinstance(payload, dict) and isinstance(payload.get("records"), list):
        return payload
    raise SystemExit("Audit input must be a JSON array or an object with a records array")


def flatten_record(record: dict[str, Any], today: date) -> dict[str, Any]:
    extracted = record.get("extracted") or {}
    attachments = record.get("attachments") or []
    rules = record.get("rules") or {}
    birth = parse_date(extracted.get("id_birth_date"))
    return {
        "employee_id": record.get("employee_id") or record.get("emp_id") or record.get("empId") or "",
        "attachment_count": len(attachments),
        "attachment_names": "; ".join(str(item.get("name") or "") for item in attachments if item.get("name")),
        "system_name": extracted.get("system_name") or extracted.get("system_legal_name") or "",
        "id_legal_name": extracted.get("id_legal_name") or "",
        "id_gender": extracted.get("id_gender") or "",
        "id_birth_date": extracted.get("id_birth_date") or "",
        "id_age": calc_age(birth, today) if birth else "",
        "id_valid_from": extracted.get("id_valid_from") or "",
        "id_valid_to": extracted.get("id_valid_to") or "",
        "degree_name": extracted.get("degree_name") or "",
        "degree_level": extracted.get("degree_level") or "",
        "degree_school": extracted.get("degree_school") or "",
        "degree_major": extracted.get("degree_major") or "",
        "degree_graduation_date": extracted.get("degree_graduation_date") or "",
        "degree_certificate_no": extracted.get("degree_certificate_no") or "",
        "contract_employer": extracted.get("contract_employer") or "",
        "contract_employee_name": extracted.get("contract_employee_name") or "",
        "contract_employee_id": extracted.get("contract_employee_id") or "",
        "contract_title": extracted.get("contract_title") or "",
        "contract_term_from": extracted.get("contract_term_from") or "",
        "contract_term_to": extracted.get("contract_term_to") or "",
        "contract_probation": extracted.get("contract_probation") or "",
        "name_match": rules.get("name_match"),
        "id_not_expired": rules.get("id_not_expired"),
        "age_in_range": rules.get("age_in_range"),
        "surname_top20": rules.get("surname_top20"),
        "no_glasses": rules.get("no_glasses"),
        "has_exception": record.get("has_exception", bool(record.get("exception_reasons"))),
        "exception_reasons": "; ".join(record.get("exception_reasons") or []),
    }


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
      writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
      writer.writeheader()
      for row in rows:
          writer.writerow({key: row.get(key, "") for key in CSV_COLUMNS})


def column_letter(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def xml_cell(ref: str, value: Any) -> str:
    text = "" if value is None else str(value)
    preserve = ' xml:space="preserve"' if text[:1].isspace() or text[-1:].isspace() else ""
    return f'<c r="{ref}" t="inlineStr"><is><t{preserve}>{escape(text)}</t></is></c>'


def write_xlsx(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = CSV_COLUMNS
    sheet_rows = []
    sheet_rows.append(
        '<row r="1">' + "".join(xml_cell(f"{column_letter(i)}1", header) for i, header in enumerate(headers)) + "</row>"
    )
    for row_index, row in enumerate(rows, start=2):
        sheet_rows.append(
            f'<row r="{row_index}">'
            + "".join(xml_cell(f"{column_letter(i)}{row_index}", row.get(header, "")) for i, header in enumerate(headers))
            + "</row>"
        )

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData>'
        "</worksheet>"
    )

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<sheets><sheet name=\"Review Results\" sheetId=\"1\" r:id=\"rId1\"/></sheets>"
        "</workbook>"
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        "</Types>"
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
        '<borders count="1"><border/></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
        "</styleSheet>"
    )

    with ZipFile(path, "w", compression=ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path, help="audit_result.json or an equivalent summary")
    parser.add_argument("--out-dir", type=Path, default=Path("output"))
    parser.add_argument("--today", default=date.today().isoformat())
    args = parser.parse_args()

    audit = load_audit(args.input)
    today = parse_date(args.today)
    if today is None:
        raise SystemExit("--today must be YYYY-MM-DD")
    rows = [flatten_record(record, today) for record in audit["records"]]
    generated_at = datetime.now(timezone.utc).isoformat()
    summary = dict(audit)
    summary["generated_at"] = generated_at
    summary["today"] = args.today
    summary["rows"] = rows

    out_dir = args.out_dir
    write_json(out_dir / "review_results.json", summary)
    write_csv(out_dir / "review_results.csv", rows)
    write_xlsx(out_dir / "review_results.xlsx", rows)

    print(
        json.dumps(
            {
                "generated_at": generated_at,
                "processed_employee_count": audit.get("processed_employee_count", len(rows)),
                "exception_count": audit.get("exception_count", 0),
                "out_dir": str(out_dir),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
