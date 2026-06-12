#!/usr/bin/env python3
"""Audit extracted HR records and summarize exceptions without fixed counts."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path


TOP20_SURNAMES = set("赵 钱 孙 李 周 吴 郑 王 冯 陈 褚 卫 蒋 沈 韩 杨 朱 秦 尤 许".split())
REQUIRED_FIELDS = [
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


def audit_record(record: dict, today: date) -> dict:
    extracted = record.get("extracted", {})
    extraction_status = str(extracted.get("extraction_status") or record.get("status") or "").strip()
    missing_fields = [field for field in REQUIRED_FIELDS if extracted.get(field) in (None, "")]

    if extraction_status == "extraction_failed" or missing_fields:
        audited = dict(record)
        audited["rules"] = {
            "name_match": None,
            "id_not_expired": None,
            "age_in_range": None,
            "surname_top20": None,
            "no_glasses": None,
        }
        audited["exception_reasons"] = ["字段抽取失败，需人工复核"]
        audited["has_exception"] = True
        audited["need_manual_review"] = True
        audited["missing_fields"] = missing_fields
        return audited

    system_name = extracted.get("system_name") or extracted.get("system_legal_name") or record.get("system_name") or record.get("system_legal_name")
    id_name = extracted.get("id_legal_name")
    birth = parse_date(extracted.get("id_birth_date"))
    valid_to = parse_date(extracted.get("id_valid_to"))
    glasses = extracted.get("glasses_detected")

    rules = {
        "name_match": bool(system_name and id_name and system_name == id_name),
        "id_not_expired": bool(valid_to and valid_to >= today),
        "age_in_range": bool(birth and 22 <= calc_age(birth, today) <= 60),
        "surname_top20": bool(id_name and id_name[0] in TOP20_SURNAMES),
        "no_glasses": glasses is False,
    }

    reason_labels = {
        "name_match": "身份证姓名与系统姓名不一致",
        "id_not_expired": "身份证已过期或到期日无法识别",
        "age_in_range": "年龄不在22-60岁范围内",
        "surname_top20": "姓氏不属于TOP20百家姓",
        "no_glasses": "身份证照片疑似戴眼镜或未完成眼镜识别",
    }
    reasons = [label for key, label in reason_labels.items() if not rules[key]]

    audited = dict(record)
    audited["rules"] = rules
    audited["exception_reasons"] = reasons
    audited["has_exception"] = bool(reasons)
    audited["need_manual_review"] = False
    audited["missing_fields"] = []
    return audited


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path, help="JSON array of extracted employee records")
    parser.add_argument("--out", type=Path, default=Path("output/audit_result.json"))
    parser.add_argument("--today", default=date.today().isoformat())
    args = parser.parse_args()

    records = json.loads(args.input.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise SystemExit("Input must be a JSON array")
    today = parse_date(args.today)
    if today is None:
        raise SystemExit("--today must be YYYY-MM-DD")

    audited = [audit_record(record, today) for record in records]
    exception_ids = [
        record.get("employee_id") or record.get("emp_id")
        for record in audited
        if record.get("has_exception")
    ]
    summary = {
        "processed_employee_count": len(audited),
        "exception_count": len(exception_ids),
        "exception_employee_ids": exception_ids,
        "records": audited,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
