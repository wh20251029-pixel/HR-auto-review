# HR Auto Review

This skill package implements an authorized HR materials review workflow for Feishu/Lark Base query pages.

## What it does

- Reads employee IDs from `.xlsx`, `.csv`, or `.tsv`
- Batch queries the authorized Feishu/Lark Base query page
- Downloads identity, degree, and labor contract attachments
- Extracts structured fields from downloaded preview images with local Apple Vision OCR on macOS
- Runs deterministic audit rules
- Produces local `review_results.json`, `review_results.csv`, and `review_results.xlsx`
- Optionally writes the audited rows into Feishu Bitable
- Optionally sends a Feishu bot summary notification after writeback

## Main files

- `SKILL.md`: skill instructions and workflow
- `scripts/run_workflow.mjs`: end-to-end workflow runner
- `scripts/read_employee_ids.py`: parse employee ID tables
- `scripts/lark_query_downloader.mjs`: query the Feishu/Lark Base share page and download attachments
- `scripts/extract_fields.py`: extract structured fields from attachment files
- `scripts/vision_ocr.m`: local Apple Vision OCR helper for PNG/JPG preview images
- `scripts/extract_fields_from_vision_ocr.py`: parse Vision OCR JSON into HR fields
- `scripts/audit_rules.py`: deterministic audit rules
- `scripts/build_review_outputs.py`: generate local JSON/CSV/XLSX outputs
- `scripts/write_results_to_bitable_openapi.mjs`: write rows into Feishu Bitable through the OpenAPI
- `scripts/send_lark_webhook.mjs`: send a Feishu bot summary notification

## Required runtime inputs

- Employee ID table file
- Authorized query page URL
- For Bitable writeback:
  - `app_token`
  - `table_id`
  - `FEISHU_USER_ACCESS_TOKEN`
- For bot notifications:
  - `FEISHU_BOT_WEBHOOK`
## Local run

```bash
node hr-auto-review/scripts/run_workflow.mjs \
  --employee-file /path/to/employees.csv \
  --query-url "https://..." \
  --skip-bitable true \
  --skip-webhook true
```

The default extraction mode is `--ocr apple-vision`, which compiles `scripts/vision_ocr.m` with `clang` and uses Apple Vision OCR for downloaded PNG/JPG previews.

To use the generic multimodal-model extractor instead, pass `--ocr model` and configure `HR_MM_MODEL_*`.

The final `review_results.csv`, `review_results.xlsx`, and `review_results.json.rows` intentionally do not include internal fields named `status`, `extraction_status`, or `need_manual_review`, because those fields are not accepted by the target Feishu Bitable writeback schema.

## Feishu Bitable writeback

```bash
export FEISHU_USER_ACCESS_TOKEN=...
node hr-auto-review/scripts/write_results_to_bitable_openapi.mjs \
  --input /private/tmp/hr_review_5_report/review_results.json \
  --app-token V8Aob7ic1aZBiqsZY7Lc202Cnlc \
  --table-id tbluCkQNDsUGoPdu
```

## Feishu bot notification

```bash
export FEISHU_BOT_WEBHOOK=...
node hr-auto-review/scripts/send_lark_webhook.mjs \
  --input /private/tmp/hr_review_5_report/review_results.json
```

## Notes

- The workflow is data-driven. It does not hardcode employee count, attachment count, or exception count.
- The local deliverable is the canonical output. Bitable writeback and bot notification are optional integrations.
