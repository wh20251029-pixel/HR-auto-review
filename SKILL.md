---
name: hr-auto-review
description: Build or run an authorized HR materials auto-review workflow for Lark/Feishu Base query pages. Use when the task involves reading employee IDs from an uploaded table, batch-querying a provided HR simulation/query website, downloading identity/degree/contract attachments, extracting HR fields with Apple Vision OCR or a configured multimodal model, auditing rules, producing local review outputs, and optionally writing results into a writable Feishu Bitable table through the OpenAPI.
---

# HR Auto Review

## Purpose

Use this skill to implement a reusable HR operations review tool. Keep it simple and data-driven: never hardcode employee count, attachment count, exception count, or specific failing employee IDs. Read employee IDs from the user-provided table and compute all counts from runtime results. The default image extraction path is local Apple Vision OCR on macOS, with a provider-neutral multimodal model fallback only when explicitly configured.

## Inputs

Require these inputs, or infer them from the user's files and message:

- Employee ID table: `.xlsx`, `.csv`, or `.tsv`; detect the employee ID column by headers such as `emp_id`, `employee_id`, `工号`, `员工工号`, or by values matching `EMP\d+`.
- Authorized query page URL: a Lark/Feishu Base query share page containing an employee-ID input.
- Output target: local result files, with optional Feishu Bitable writeback and bot notification when the required API values are available.
- Optional Bitable OpenAPI inputs, when writing to a live table:
  - `app_token`
  - `table_id`
  - `FEISHU_USER_ACCESS_TOKEN`
- Optional notification input, when sending a summary message:
  - `FEISHU_BOT_WEBHOOK`
Before enabling Bitable writeback or bot notifications, ask the user to provide the corresponding API values and confirm they want the optional integration path enabled.

## Workflow

1. **Read IDs**
   - Run `scripts/read_employee_ids.py` to extract a normalized employee ID list.
   - Preserve input order and de-duplicate only exact duplicate IDs.
   - Report `employee_count` from the extracted list.

2. **Query the website and download attachments**
   - Use the provided query page, not hardcoded local materials, as the source of truth.
   - Query every employee ID in a loop.
   - Save each employee's attachments under `downloads/<employee_id>/`.
   - Compute `attachment_count` from the returned attachment records.
   - Run `scripts/verify_downloads.py` after download. Trust file magic bytes over filenames.
   - If the page only grants preview images for PDF attachments, save them as `*.preview.png` and mark them as preview artifacts. Never save PNG bytes under a `.pdf` name or report previews as original PDFs.
   - Validate expected document categories by filename or metadata:
     - identity card: `ID`, `身份证`, `identity`
     - degree certificate: `Degree`, `学历`, `毕业`
     - labor contract: `LaborContract`, `劳动合同`, `合同`
   - For Lark Base query pages, see `references/lark_query_page.md`.

3. **Extract fields**
   - Extract these fields:
     - System: system name from the source record.
     - ID card: legal name, gender, birth date, ID valid-from date, ID valid-to date.
     - Degree certificate: name, degree, school, major, graduation date, certificate number.
     - Labor contract: employer, employee name, employee ID, title/position, contract term, probation period.
   - Use PDF text extraction when available.
   - For downloaded PNG/JPG preview images on macOS, compile and run `scripts/vision_ocr.m`, then parse the OCR output with `scripts/extract_fields_from_vision_ocr.py`.
   - If Apple Vision OCR is unavailable, use `scripts/extract_fields.py` with a configured `HR_MM_MODEL_*` multimodal endpoint.
   - Derive age from the ID birth date for the report output and rule check.
   - If image transcription is incomplete, mark the employee for manual review instead of pretending the fields were extracted.
   - Store extraction output as one row per employee, including source file names and confidence flags.

4. **Audit rules**
   - Run all rules dynamically for every employee:
     - ID legal name equals system legal name.
     - ID valid-to date is not expired as of the run date.
     - Age is between 22 and 60 inclusive.
     - Surname is in TOP20: `赵, 钱, 孙, 李, 周, 吴, 郑, 王, 冯, 陈, 褚, 卫, 蒋, 沈, 韩, 杨, 朱, 秦, 尤, 许`.
     - ID photo glasses detection is false.
   - Use `scripts/audit_rules.py` as the deterministic rules layer. Keep the model out of rule decisions.
   - Compute exception rows and exception count from audit results.

5. **Write results**
   - Write a local `review_results.json` and spreadsheet-ready CSV/XLSX output.
   - Final spreadsheet/writeback rows must not include internal/debug columns named `status`, `extraction_status`, or `need_manual_review`; these break Feishu Bitable writeback in the target table.
   - Keep the final deliverable local and inspectable before any later integration work.
   - Use `scripts/build_review_outputs.py` for the local JSON/CSV/XLSX bundle. Its `rows` array is the canonical writeback source.
   - If the user provides `app_token`, `table_id`, and `FEISHU_USER_ACCESS_TOKEN`, write the same rows into Feishu Bitable with `scripts/write_results_to_bitable_openapi.mjs`. The writer must prefer `rows` over debug `records`.
   - If `FEISHU_BOT_WEBHOOK` is available, send a summary message after the Bitable write completes.

6. **Run end to end**
   - Use `scripts/run_workflow.mjs` to connect read, query/download, verify, Apple Vision OCR extraction, audit, report, and optional Bitable writeback into one reproducible workflow.
   - Treat Feishu notification as part of the same optional integration path when `FEISHU_BOT_WEBHOOK` is present.
   - For extraction debugging, pass `--debug-dir` so the extractor writes one JSON debug file per employee.

## Demo Standard

When building a demo, present it as a productivity tool:

- Show a task queue with one row per uploaded employee ID.
- Show running states: querying, downloading, extracting, auditing, reporting.
- Show counters computed at runtime: employees processed, attachments downloaded, exceptions found.
- Keep logs readable and non-technical enough for a business reviewer.
- In the recording, emphasize that the tool loops over the uploaded employee table rather than manually downloading files.

## Resource Guide

- `scripts/read_employee_ids.py`: parse uploaded employee ID tables.
- `scripts/lark_query_downloader.mjs`: query authorized Lark Base query pages and save returned attachment metadata/download artifacts.
- `scripts/extract_fields.py`: extractor for PDF text and agent-assisted image parsing into the required HR schema.
- `scripts/vision_ocr.m`: local Apple Vision OCR command-line helper for downloaded preview images.
- `scripts/extract_fields_from_vision_ocr.py`: parse Apple Vision OCR JSON into the required HR schema.
- `scripts/audit_rules.py`: deterministic rule audit and exception summary.
- `scripts/verify_downloads.py`: verify expected attachment count, actual files, media types, and original-vs-preview artifacts.
- `scripts/build_review_outputs.py`: create `review_results.json`, CSV, and XLSX from audited rows.
- `scripts/write_results_to_bitable_openapi.mjs`: write audited rows into a writable Feishu Bitable table with the OpenAPI.
- `scripts/run_workflow.mjs`: run the whole HR auto-review pipeline end to end for the local deliverable.
- `references/lark_query_page.md`: discovered Lark query-page interface and implementation notes.
- `references/result_schema.md`: output schema for the local review result bundle.
