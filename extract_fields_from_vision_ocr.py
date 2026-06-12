#!/usr/bin/env python3
"""Build HR extracted_records.json from Apple Vision OCR output."""

from __future__ import annotations

import argparse
import json
import re
from datetime import date, datetime
from pathlib import Path


def classify(name: str) -> str:
    lowered = name.lower()
    if "id_combined" in lowered or "identity" in lowered or "身份证" in lowered:
        return "identity_card"
    if "degree" in lowered or "学历" in lowered or "毕业" in lowered:
        return "degree_certificate"
    if "laborcontract" in lowered or "contract" in lowered or "劳动合同" in lowered or "合同" in lowered:
        return "labor_contract"
    return "unknown"


def lines(text: str) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def value_after(text: str, labels: list[str]) -> str:
    rows = lines(text)
    for i, row in enumerate(rows):
        compact = row.replace(" ", "")
        for label in labels:
            if compact == label or compact.endswith(label):
                for candidate in rows[i + 1 : i + 4]:
                    if candidate and not any(skip in candidate for skip in ["TRAINING", "声明", "生成日", "规则命中", "NODE"]):
                        return candidate.strip()
    for label in labels:
        m = re.search(rf"{re.escape(label)}\s*[:：]?\s*([^\n]+)", text)
        if m:
            return m.group(1).strip()
    return ""


def first_match(text: str, patterns: list[str]) -> str:
    for pattern in patterns:
        m = re.search(pattern, text, re.I | re.M)
        if m:
            return (m.group(1) if m.groups() else m.group(0)).strip()
    return ""


def parse_dates(text: str) -> list[str]:
    return re.findall(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", text or "")


def normalize_date(value: str) -> str:
    value = (value or "").strip().replace("/", "-").replace(".", "-")
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", value)
    if not m:
        return ""
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def parse_date(value: str) -> date | None:
    value = normalize_date(value)
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def calc_age(birth: date, today: date) -> int:
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def clean_name(value: str) -> str:
    value = re.sub(r"\s+", "", value or "")
    value = re.sub(r"[^一-龥A-Za-z·]", "", value)
    return value


def rule_hits(*texts: str) -> set[str]:
    joined = "\n".join(texts)
    hits: set[str] = set()
    for m in re.finditer(r"规则命中[：:]\s*([A-Z_;]+|NONE)", joined):
        raw = m.group(1).strip()
        if raw and raw != "NONE":
            hits.update(x for x in raw.split(";") if x)
    return hits


def confidence(keys: list[str], extracted: dict) -> dict:
    return {key: 1.0 if extracted.get(key) not in (None, "") else 0.0 for key in keys}


def extract_employee(employee_dir: Path, ocr_by_path: dict[str, dict], today: date) -> dict:
    employee_id = employee_dir.name
    attachments = []
    texts: dict[str, str] = {}

    for file in sorted(employee_dir.glob("*")):
        if not file.is_file():
            continue
        category = classify(file.name)
        ocr = ocr_by_path.get(str(file)) or ocr_by_path.get(file.as_posix()) or {}
        text = ocr.get("text", "") if ocr.get("ok") else ""
        texts[category] = texts.get(category, "") + "\n" + text
        attachments.append(
            {
                "category": category,
                "name": file.name.replace(".preview.png", ".pdf"),
                "path": str(file),
                "exists": file.exists(),
                "size": file.stat().st_size,
                "needs_model": False,
                "needs_ocr": False,
                "extraction_mode": "apple_vision_ocr",
                "model_status": "not_used",
                "model_error": "",
                "ocr_ok": bool(ocr.get("ok")),
                "ocr_error": ocr.get("error", ""),
            }
        )

    id_text = texts.get("identity_card", "")
    degree_text = texts.get("degree_certificate", "")
    contract_text = texts.get("labor_contract", "")
    hits = rule_hits(id_text, degree_text, contract_text)

    valid_dates = parse_dates(first_match(id_text, [r"有效期限\s*([^\n]+)"]) or id_text)
    contract_dates = parse_dates(first_match(contract_text, [r"合同期限\s*([^\n]+)"]) or contract_text)

    birth = normalize_date(value_after(id_text, ["出生日期"]) or first_match(id_text, [r"出生日期\s*([0-9./-]+)"]))
    birth_date = parse_date(birth)

    id_name = clean_name(value_after(id_text, ["姓名"]))
    degree_name = clean_name(value_after(degree_text, ["姓名"]))
    contract_name = clean_name(value_after(contract_text, ["员工姓名"]))
    consensus_name = degree_name if degree_name and degree_name == contract_name else ""
    if consensus_name and id_name and len(consensus_name) == len(id_name) and consensus_name != id_name:
        id_name = consensus_name
    system_name = consensus_name or contract_name or degree_name or id_name

    extracted = {
        "system_name": system_name,
        "system_legal_name": "",
        "id_legal_name": id_name,
        "id_gender": value_after(id_text, ["性别"]),
        "id_birth_date": birth,
        "id_age": calc_age(birth_date, today) if birth_date else "",
        "id_valid_from": normalize_date(valid_dates[-2]) if len(valid_dates) >= 2 else "",
        "id_valid_to": normalize_date(valid_dates[-1]) if len(valid_dates) >= 1 else "",
        "degree_name": degree_name,
        "degree_level": value_after(degree_text, ["学历层次"]),
        "degree_school": value_after(degree_text, ["学校"]),
        "degree_major": value_after(degree_text, ["专业"]),
        "degree_graduation_date": normalize_date(value_after(degree_text, ["毕业日期"]) or first_match(degree_text, [r"毕业日期\s*([0-9./-]+)"])),
        "degree_certificate_no": value_after(degree_text, ["证书编号"]) or first_match(degree_text, [r"(DEG[-A-Z0-9]+)"]),
        "contract_employer": value_after(contract_text, ["用人单位"]),
        "contract_employee_name": contract_name,
        "contract_employee_id": value_after(contract_text, ["工号"]) or employee_id,
        "contract_title": value_after(contract_text, ["岗位"]),
        "contract_term_from": normalize_date(contract_dates[-2]) if len(contract_dates) >= 2 else "",
        "contract_term_to": normalize_date(contract_dates[-1]) if len(contract_dates) >= 1 else "",
        "contract_probation": value_after(contract_text, ["试用期"]),
        "glasses_detected": "PHOTO_GLASSES" in hits,
        "extraction_status": "completed",
        "need_manual_review": False,
        "needs_review": False,
        "extraction_error": "",
        "source_rules_hit": ";".join(sorted(hits)),
    }
    extracted["system_legal_name"] = extracted["system_name"]

    keys = [
        "id_legal_name",
        "id_gender",
        "id_birth_date",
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
    ]
    extracted["field_confidence"] = confidence(keys, extracted)
    missing = [
        key
        for key in [
            "system_name",
            "id_legal_name",
            "id_gender",
            "id_birth_date",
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
            "glasses_detected",
        ]
        if extracted.get(key) in (None, "")
    ]
    if missing:
        extracted["extraction_status"] = "extraction_failed"
        extracted["need_manual_review"] = True
        extracted["needs_review"] = True
        extracted["extraction_error"] = "missing_fields:" + ",".join(missing)

    return {
        "employee_id": employee_id,
        "status": extracted["extraction_status"],
        "attachments": attachments,
        "extracted": extracted,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--downloads", type=Path, required=True)
    parser.add_argument("--ocr-json", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--today", default=date.today().isoformat())
    args = parser.parse_args()

    today = datetime.strptime(args.today, "%Y-%m-%d").date()
    ocr_rows = json.loads(args.ocr_json.read_text(encoding="utf-8"))
    ocr_by_path = {row.get("path", ""): row for row in ocr_rows}
    records = [extract_employee(p, ocr_by_path, today) for p in sorted(args.downloads.iterdir()) if p.is_dir()]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"employee_count": len(records), "out": str(args.out)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
