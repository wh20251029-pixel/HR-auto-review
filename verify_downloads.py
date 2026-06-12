#!/usr/bin/env python3
"""Verify downloaded HR attachments against attachment metadata."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def media_type(path: Path) -> str:
    head = path.read_bytes()[:8]
    if head[:4] == b"%PDF":
        return "application/pdf"
    if head[:4] == b"\x89PNG":
        return "image/png"
    if head[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    return "application/octet-stream"


def load_records(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else data.get("records", [])


def expected_artifacts(records: list[dict]) -> list[dict]:
    out: list[dict] = []
    for record in records:
        employee_id = record.get("employee_id") or record.get("empId") or record.get("emp_id")
        for attachment in record.get("attachments") or []:
            out.append(
                {
                    "employee_id": employee_id,
                    "name": attachment.get("name", ""),
                    "stem": Path(attachment.get("name", "attachment")).stem,
                    "expected_mime_type": attachment.get("mimeType", ""),
                }
            )
    return out


def match_file(downloads_dir: Path, employee_id: str, stem: str) -> Path | None:
    employee_dir = downloads_dir / employee_id
    candidates = sorted(employee_dir.glob(f"{stem}*"))
    return candidates[0] if candidates else None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--records", type=Path, required=True)
    parser.add_argument("--downloads", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    expected = expected_artifacts(load_records(args.records))
    rows = []
    for item in expected:
        path = match_file(args.downloads, item["employee_id"], item["stem"])
        actual_media_type = media_type(path) if path else ""
        rows.append(
            {
                **item,
                "status": "present" if path else "missing",
                "path": str(path) if path else "",
                "actual_media_type": actual_media_type,
                "artifact_kind": "original" if actual_media_type == item["expected_mime_type"] else "preview",
            }
        )

    summary = {
        "expected_attachment_count": len(expected),
        "present_count": sum(1 for row in rows if row["status"] == "present"),
        "missing_count": sum(1 for row in rows if row["status"] == "missing"),
        "original_count": sum(1 for row in rows if row["artifact_kind"] == "original"),
        "preview_count": sum(1 for row in rows if row["artifact_kind"] == "preview" and row["status"] == "present"),
        "rows": rows,
    }
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
