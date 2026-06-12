#!/usr/bin/env python3
"""Extractor for HR attachment folders.

This script keeps extraction conservative, but it now routes preview images and
scanned attachments through a configurable multimodal model client. The client
endpoint is provider-neutral and is configured entirely through environment
variables. If no model is configured, the record is marked as extraction_failed
instead of silently falling through to empty fields.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

from model_client import call_multimodal_model, load_config


def read_pdf_text(path: Path) -> str:
    try:
        return subprocess.check_output(["pdftotext", "-layout", str(path), "-"], text=True, stderr=subprocess.DEVNULL)
    except Exception:
        try:
            from pypdf import PdfReader  # type: ignore
            return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
        except Exception:
            return ""


def classify(name: str) -> str:
    lowered = name.lower()
    if any(x in lowered for x in ["id_combined", "identity", "身份证", "id_"]):
        return "identity_card"
    if any(x in lowered for x in ["degree", "学历", "毕业"]):
        return "degree_certificate"
    if any(x in lowered for x in ["laborcontract", "contract", "劳动合同", "合同"]):
        return "labor_contract"
    return "unknown"


def first_match(text: str, patterns: list[str]) -> str:
    for pattern in patterns:
        match = re.search(pattern, text, re.I | re.M)
        if match:
            return (match.group(1) if match.groups() else match.group(0)).strip()
    return ""


def parse_contract_term(text: str) -> tuple[str, str]:
    text = (text or "").strip()
    if not text:
        return "", ""
    match = re.search(
        r"(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)\s*(?:至|到|—|-|~|～|/)\s*(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)",
        text,
    )
    if match:
        return match.group(1), match.group(2)
    one = re.search(r"(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)", text)
    return (one.group(1), "") if one else (text, "")


def parse_date(value: str) -> date | None:
    text = (value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y年%m月%d日"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def calc_age(birth: date, today: date) -> int:
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def build_prompt(category: str, local_text: str) -> dict:
    prompts = {
        "identity_card": {
            "fields": [
                "id_legal_name",
                "id_gender",
                "id_birth_date",
                "id_valid_from",
                "id_valid_to",
                "glasses_detected",
            ],
            "description": "身份证/身份证正反面或合并图。",
        },
        "degree_certificate": {
            "fields": [
                "degree_name",
                "degree_level",
                "degree_school",
                "degree_major",
                "degree_graduation_date",
                "degree_certificate_no",
            ],
            "description": "学历证书图片。",
        },
        "labor_contract": {
            "fields": [
                "contract_employer",
                "contract_employee_name",
                "contract_employee_id",
                "contract_title",
                "contract_term_from",
                "contract_term_to",
                "contract_probation",
            ],
            "description": "劳动合同图片。",
        },
    }
    spec = prompts.get(category)
    if not spec:
        return {}
    return {
        "task": "Read the document image and return only valid JSON.",
        "document_type": category,
        "description": spec["description"],
        "rules": [
            "Return only a JSON object, no markdown, no commentary.",
            "Use empty strings for missing values.",
            "Use false/null for unknown glasses_detected.",
            "Do not invent extra keys.",
        ],
        "fields": spec["fields"],
        "local_text_hint": local_text[:2000],
    }


def merge_fields(base: dict, update: dict, keys: list[str]) -> dict:
    out = dict(base)
    confidence = dict(out.get("field_confidence") or {})
    for key in keys:
        if key in update and update.get(key) not in (None, ""):
            value = update.get(key)
            if key == "glasses_detected":
                if isinstance(value, str):
                    lowered = value.strip().lower()
                    if lowered in {"false", "0", "no", "n", "否", "未戴眼镜", "不戴眼镜"}:
                        value = False
                    elif lowered in {"true", "1", "yes", "y", "是", "戴眼镜"}:
                        value = True
                out[key] = value
            else:
                out[key] = value
        if isinstance(update.get("field_confidence"), dict) and key in update["field_confidence"]:
            confidence[key] = update["field_confidence"][key]
    out["field_confidence"] = confidence
    if update.get("needs_review") is not None:
        out["needs_review"] = bool(update.get("needs_review"))
    if update.get("glasses_detected") is not None:
        out["glasses_detected"] = update.get("glasses_detected")
    return out


def normalize_confidence(data: dict, keys: list[str]) -> dict:
    conf = data.get("field_confidence")
    if not isinstance(conf, dict):
        conf = {}
    out = {}
    for key in keys:
        try:
            out[key] = float(conf.get(key, 0.0) or 0.0)
        except Exception:
            out[key] = 0.0
    return out


def extract_employee(employee_dir: Path) -> dict:
    employee_id = employee_dir.name
    attachments = []
    texts = {}
    debug = {
        "employee_id": employee_id,
        "attachments": [],
        "model_configured": bool(load_config()),
        "model_provider": "generic_chat_completions",
    }
    for file in sorted(employee_dir.glob("*")):
        if file.is_file():
            category = classify(file.name)
            suffix = file.suffix.lower()
            exists = file.exists()
            size = file.stat().st_size if exists else 0
            if suffix == ".pdf":
                text = read_pdf_text(file)
            else:
                text = ""
            model_data = {}
            model_raw_text = ""
            model_error = ""
            model_status = "skipped"
            if suffix in {".png", ".jpg", ".jpeg", ".pdf"} and not text:
                prompt = build_prompt(category, text)
                if prompt:
                    model_result = call_multimodal_model(file, prompt)
                    model_status = "ok" if model_result.get("ok") else "failed"
                    model_error = model_result.get("error", "")
                    model_raw_text = model_result.get("raw_text", "")
                    model_data = model_result.get("parsed", {}) if model_result.get("ok") else {}
                else:
                    model_status = "unsupported_category"
            attachments.append({
                "category": category,
                "name": file.name,
                "path": str(file),
                "exists": exists,
                "size": size,
                "needs_model": suffix in {".png", ".jpg", ".jpeg", ".pdf"} and not text and not model_data,
                "needs_ocr": suffix in {".png", ".jpg", ".jpeg", ".pdf"} and not text and not model_data,
                "extraction_mode": "model" if model_data else ("text" if text else "unknown"),
                "model_status": model_status,
                "model_error": model_error,
            })
            texts[category] = texts.get(category, "") + "\n" + text
            if model_data:
                texts[category] += "\n" + json.dumps(model_data, ensure_ascii=False)
            debug["attachments"].append({
                "category": category,
                "name": file.name,
                "path": str(file),
                "exists": exists,
                "size": size,
                "suffix": suffix,
                "local_text_preview": (text or "")[:500],
                "model_status": model_status,
                "model_error": model_error,
                "model_raw_preview": (model_raw_text or "")[:500],
                "model_parsed": model_data,
            })

    id_text = texts.get("identity_card", "")
    degree_text = texts.get("degree_certificate", "")
    contract_text = texts.get("labor_contract", "")
    contract_from, contract_to = parse_contract_term(first_match(contract_text, [r"(?:合同期限|合同期)[:：\s]*([^\n]+)"]))

    base_extracted = {
        "system_name": "",
        "system_legal_name": "",
        "id_legal_name": first_match(id_text, [r"姓名[:：\s]*([^\s]+)"]),
        "id_gender": first_match(id_text, [r"性别[:：\s]*(男|女)"]),
        "id_birth_date": first_match(id_text, [r"出生[:：\s]*([0-9]{4}[-/.年][0-9]{1,2}[-/.月][0-9]{1,2}日?)"]),
        "id_age": "",
        "id_valid_from": first_match(id_text, [r"有效期限[:：\s]*([0-9]{4}[-/.年][0-9]{1,2}[-/.月][0-9]{1,2}日?)"]),
        "id_valid_to": first_match(id_text, [r"(?:至|到)[:：\s]*([0-9]{4}[-/.年][0-9]{1,2}[-/.月][0-9]{1,2}日?)"]),
        "degree_name": first_match(degree_text, [r"姓名[:：\s]*([^\s]+)"]),
        "degree_level": first_match(degree_text, [r"(本科|硕士|博士|大专|专科)"]),
        "degree_school": first_match(degree_text, [r"(?:学校|院校)[:：\s]*([^\n]+)"]),
        "degree_major": first_match(degree_text, [r"专业[:：\s]*([^\n]+)"]),
        "degree_graduation_date": first_match(degree_text, [r"(?:毕业日期|毕业时间)[:：\s]*([0-9]{4}[-/.年][0-9]{1,2}[-/.月][0-9]{1,2}日?)"]),
        "degree_certificate_no": first_match(degree_text, [r"(?:证书编号|毕业证书编号)[:：\s]*([A-Za-z0-9-]+)"]),
        "contract_employer": first_match(contract_text, [r"(?:用人单位|甲方)[:：\s]*([^\n]+)"]),
        "contract_employee_name": first_match(contract_text, [r"(?:员工姓名|乙方)[:：\s]*([^\s\n]+)"]),
        "contract_employee_id": first_match(contract_text, [r"(?:工号|员工编号)[:：\s]*([A-Za-z]+\d+)"]),
        "contract_title": first_match(contract_text, [r"(?:岗位|职位)[:：\s]*([^\n]+)"]),
        "contract_term_from": contract_from,
        "contract_term_to": contract_to,
        "contract_probation": first_match(contract_text, [r"试用期[:：\s]*([^\n]+)"]),
        "glasses_detected": None,
        "extraction_status": "completed",
        "need_manual_review": False,
        "needs_review": False,
        "extraction_error": "",
        "field_confidence": {
            "id_legal_name": 0.0,
            "id_gender": 0.0,
            "id_birth_date": 0.0,
            "id_valid_from": 0.0,
            "id_valid_to": 0.0,
            "degree_name": 0.0,
            "degree_level": 0.0,
            "degree_school": 0.0,
            "degree_major": 0.0,
            "degree_graduation_date": 0.0,
            "degree_certificate_no": 0.0,
            "contract_employer": 0.0,
            "contract_employee_name": 0.0,
            "contract_employee_id": 0.0,
            "contract_title": 0.0,
            "contract_term_from": 0.0,
            "contract_term_to": 0.0,
            "contract_probation": 0.0,
        },
    }

    if not base_extracted["system_name"]:
        base_extracted["system_name"] = base_extracted.get("system_legal_name") or base_extracted.get("id_legal_name") or base_extracted.get("contract_employee_name") or ""
    if not base_extracted["system_legal_name"]:
        base_extracted["system_legal_name"] = base_extracted["system_name"]
    birth_date = parse_date(base_extracted.get("id_birth_date") or "")
    if birth_date:
        base_extracted["id_age"] = calc_age(birth_date, date.today())

    for file in sorted(employee_dir.glob("*")):
        if not file.is_file():
            continue
        category = classify(file.name)
        suffix = file.suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg"}:
            continue
        try:
            model_data = openai_vision_extract(file, category, texts.get(category, ""))
        except Exception:
            model_data = {}
        if not model_data:
            continue
        if category == "identity_card":
            base_extracted = merge_fields(base_extracted, model_data, [
                "id_legal_name",
                "id_gender",
                "id_birth_date",
                "id_valid_from",
                "id_valid_to",
                "glasses_detected",
            ])
        elif category == "degree_certificate":
            base_extracted = merge_fields(base_extracted, model_data, [
                "degree_name",
                "degree_level",
                "degree_school",
                "degree_major",
                "degree_graduation_date",
                "degree_certificate_no",
            ])
        elif category == "labor_contract":
            base_extracted = merge_fields(base_extracted, model_data, [
                "contract_employer",
                "contract_employee_name",
                "contract_employee_id",
                "contract_title",
                "contract_term_from",
                "contract_term_to",
                "contract_probation",
            ])

    base_extracted["field_confidence"] = normalize_confidence(base_extracted, list(base_extracted["field_confidence"].keys()))
    required_fields = [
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
    missing_fields = [key for key in required_fields if base_extracted.get(key) in (None, "")]
    if missing_fields:
        base_extracted["extraction_status"] = "extraction_failed"
        base_extracted["need_manual_review"] = True
        base_extracted["needs_review"] = True
        base_extracted["extraction_error"] = "missing_fields:" + ",".join(missing_fields)
        base_extracted["field_confidence"] = {key: 0.0 for key in base_extracted["field_confidence"].keys()}
    debug["missing_fields"] = missing_fields
    debug["extracted"] = dict(base_extracted)

    record = {
        "employee_id": employee_id,
        "status": base_extracted["extraction_status"],
        "attachments": attachments,
        "extracted": base_extracted,
    }
    if debug:
        record["debug"] = debug
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("downloads_dir", type=Path)
    parser.add_argument("--out", type=Path, default=Path("output/extracted_records.json"))
    parser.add_argument("--debug-dir", type=Path, default=None)
    args = parser.parse_args()

    records = [extract_employee(p) for p in sorted(args.downloads_dir.iterdir()) if p.is_dir()]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.debug_dir:
        args.debug_dir.mkdir(parents=True, exist_ok=True)
        for record in records:
            (args.debug_dir / f"{record['employee_id']}_extraction_debug.json").write_text(
                json.dumps(record.get("debug", {}), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    print(json.dumps({"employee_count": len(records), "out": str(args.out)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
