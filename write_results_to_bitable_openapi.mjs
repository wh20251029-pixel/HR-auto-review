#!/usr/bin/env node
/**
 * Write audited HR results into a Feishu Bitable table using the OpenAPI.
 *
 * Required:
 *   FEISHU_USER_ACCESS_TOKEN
 *
 * Example:
 *   node hr-auto-review/scripts/write_results_to_bitable_openapi.mjs \
 *     --input /private/tmp/hr_review_5_report/review_results.json \
 *     --app-token V8Aob7ic1aZBiqsZY7Lc202Cnlc \
 *     --table-id tbluCkQNDsUGoPdu \
 *     --out /private/tmp/bitable_write_result.json
 */

import fs from "node:fs/promises";
import path from "node:path";

const args = parseArgs(process.argv.slice(2));
const inputPath = required(args.input, "--input");
const appToken = required(args["app-token"] || args.app_token, "--app-token");
const tableId = required(args["table-id"] || args.table_id, "--table-id");
const outPath = args.out || "output/bitable_write_result.json";
const token = process.env.FEISHU_USER_ACCESS_TOKEN?.trim();
const baseUrl = args["base-url"] || "https://open.feishu.cn/open-apis";
const batchSize = Number(args["batch-size"] || 200);
const dryRun = args["dry-run"] === "true";
const maxRows = args["limit"] ? Number(args["limit"]) : null;

if (!token && !dryRun) {
  throw new Error("Missing FEISHU_USER_ACCESS_TOKEN in the environment");
}

const payload = JSON.parse(await fs.readFile(inputPath, "utf8"));
const rows = Array.isArray(payload) ? payload : (payload?.rows || payload?.records);
if (!Array.isArray(rows)) {
  throw new Error("--input must be a JSON array or an object with a records array");
}

const records = rows.slice(0, Number.isFinite(maxRows) && maxRows > 0 ? maxRows : rows.length);
const { fieldMap, semanticMap } = dryRun
  ? { fieldMap: Object.fromEntries(Object.keys(defaultSemanticMap()).map((key) => [key, { id: key, name: key }])), semanticMap: defaultSemanticMap() }
  : await loadTableFields();
const fieldResolver = buildFieldResolver(fieldMap);
const fieldNames = dryRun ? Object.fromEntries(Object.keys(semanticMap).map((key) => [key, key])) : resolveSemanticFields(fieldResolver, semanticMap);
const batches = chunk(records.map((record) => ({ fields: buildRecordFields(record, fieldNames) })), batchSize);

if (!dryRun) {
  for (const batch of batches) {
    const result = await requestJson(
      `${baseUrl.replace(/\/$/, "")}/bitable/v1/apps/${encodeURIComponent(appToken)}/tables/${encodeURIComponent(tableId)}/records/batch_create`,
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ records: batch }),
      },
    );
    if (result?.code && result.code !== 0) {
      throw new Error(`Feishu batch_create failed: ${JSON.stringify(result)}`);
    }
  }
}

const summary = {
  app_token: appToken,
  table_id: tableId,
  dry_run: dryRun,
  input_rows: records.length,
  batch_size: batchSize,
  batches: batches.length,
  semantic_fields: fieldNames,
  first_records: batches.slice(0, 1),
};

await fs.mkdir(path.dirname(outPath), { recursive: true }).catch(() => {});
await fs.writeFile(outPath, JSON.stringify(summary, null, 2) + "\n", "utf8");
console.log(JSON.stringify(summary, null, 2));

async function loadTableFields() {
  const url = `${baseUrl.replace(/\/$/, "")}/bitable/v1/apps/${encodeURIComponent(appToken)}/tables/${encodeURIComponent(tableId)}/fields?page_size=500`;
  const result = await requestJson(url, {
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
  });
  if (result?.code && result.code !== 0) {
    throw new Error(`Failed to list table fields: ${JSON.stringify(result)}`);
  }
  const items = result?.data?.items || result?.data?.fields || result?.data || [];
  const fieldMap = {};
  for (const item of items) {
    const id = item.field_id || item.fieldId || item.id || item.fieldID;
    const name = item.field_name || item.fieldName || item.name;
    if (id) {
      fieldMap[String(id)] = { ...item, id: String(id), name: String(name || "") };
    }
  }
  return { fieldMap, semanticMap: defaultSemanticMap() };
}

function buildFieldResolver(fieldMap) {
  const entries = Object.values(fieldMap);
  const byLowerName = new Map(entries.filter((item) => item?.name).map((item) => [String(item.name).toLowerCase(), item.name]));
  return {
    exact(names) {
      for (const name of names) {
        const found = byLowerName.get(String(name).toLowerCase());
        if (found) return found;
      }
      return null;
    },
    contains(names) {
      const loweredNeedles = names.map((name) => String(name).toLowerCase());
      for (const item of entries) {
        const lowered = String(item?.name || "").toLowerCase();
        if (loweredNeedles.some((needle) => lowered.includes(needle))) return item.name;
      }
      return null;
    },
  };
}

function resolveSemanticFields(resolver, semanticMap) {
  const out = {};
  for (const [key, aliases] of Object.entries(semanticMap)) {
    out[key] = resolver.exact(aliases.exact) || resolver.contains(aliases.contains) || null;
  }
  return out;
}

function defaultSemanticMap() {
  return {
    employee_id: { exact: ["employee_id", "员工ID", "工号"], contains: ["员工id", "工号"] },
    system_name: { exact: ["system_name", "系统姓名"], contains: ["系统姓名", "系统中的姓名"] },
    id_legal_name: { exact: ["id_legal_name", "身份证姓名", "法定姓名"], contains: ["身份证姓名", "法定姓名"] },
    id_gender: { exact: ["id_gender", "性别"], contains: ["性别"] },
    id_birth_date: { exact: ["id_birth_date", "出生日期"], contains: ["出生日期"] },
    id_age: { exact: ["id_age", "年龄"], contains: ["年龄"] },
    id_valid_from: { exact: ["id_valid_from", "证件开始日期"], contains: ["证件开始日期"] },
    id_valid_to: { exact: ["id_valid_to", "证件到期日期"], contains: ["证件到期日期"] },
    degree_name: { exact: ["degree_name", "学历姓名", "姓名"], contains: ["学历姓名"] },
    degree_level: { exact: ["degree_level", "学历"], contains: ["学历"] },
    degree_school: { exact: ["degree_school", "学校"], contains: ["学校"] },
    degree_major: { exact: ["degree_major", "专业"], contains: ["专业"] },
    degree_graduation_date: { exact: ["degree_graduation_date", "毕业日期"], contains: ["毕业日期"] },
    degree_certificate_no: { exact: ["degree_certificate_no", "毕业证书编号"], contains: ["证书编号"] },
    contract_employer: { exact: ["contract_employer", "用人单位"], contains: ["用人单位"] },
    contract_employee_name: { exact: ["contract_employee_name", "合同员工姓名", "员工姓名"], contains: ["员工姓名"] },
    contract_employee_id: { exact: ["contract_employee_id", "合同工号", "工号"], contains: ["工号"] },
    contract_title: { exact: ["contract_title", "岗位"], contains: ["岗位"] },
    contract_term_from: { exact: ["contract_term_from", "合同期限开始"], contains: ["合同期限开始"] },
    contract_term_to: { exact: ["contract_term_to", "合同期限结束"], contains: ["合同期限结束"] },
    contract_probation: { exact: ["contract_probation", "试用期"], contains: ["试用期"] },
    name_match: { exact: ["name_match", "姓名一致"], contains: ["姓名一致"] },
    id_not_expired: { exact: ["id_not_expired", "证件未过期"], contains: ["证件未过期"] },
    age_in_range: { exact: ["age_in_range", "年龄合规"], contains: ["年龄合规"] },
    surname_top20: { exact: ["surname_top20", "姓氏TOP20"], contains: ["姓氏TOP20"] },
    no_glasses: { exact: ["no_glasses", "未戴眼镜"], contains: ["未戴眼镜"] },
    exception_reasons: { exact: ["exception_reasons", "异常原因"], contains: ["异常原因"] },
    has_exception: { exact: ["has_exception", "处理状态"], contains: ["处理状态"] },
  };
}

function buildRecordFields(record, fieldIds) {
  const extracted = record.extracted || record;
  const rules = record.rules || record;
  const row = {};

  add(row, fieldIds.employee_id, record.employee_id || record.empId || record.emp_id || "");
  add(row, fieldIds.system_name, extracted.system_name || extracted.system_legal_name || "");
  add(row, fieldIds.id_legal_name, extracted.id_legal_name || "");
  add(row, fieldIds.id_gender, extracted.id_gender || "");
  add(row, fieldIds.id_birth_date, extracted.id_birth_date || "");
  add(row, fieldIds.id_age, extracted.id_age ?? "");
  add(row, fieldIds.id_valid_from, extracted.id_valid_from || "");
  add(row, fieldIds.id_valid_to, extracted.id_valid_to || "");
  add(row, fieldIds.degree_name, extracted.degree_name || "");
  add(row, fieldIds.degree_level, extracted.degree_level || "");
  add(row, fieldIds.degree_school, extracted.degree_school || "");
  add(row, fieldIds.degree_major, extracted.degree_major || "");
  add(row, fieldIds.degree_graduation_date, extracted.degree_graduation_date || "");
  add(row, fieldIds.degree_certificate_no, extracted.degree_certificate_no || "");
  add(row, fieldIds.contract_employer, extracted.contract_employer || "");
  add(row, fieldIds.contract_employee_name, extracted.contract_employee_name || "");
  add(row, fieldIds.contract_employee_id, extracted.contract_employee_id || record.employee_id || "");
  add(row, fieldIds.contract_title, extracted.contract_title || "");
  add(row, fieldIds.contract_term_from, extracted.contract_term_from || "");
  add(row, fieldIds.contract_term_to, extracted.contract_term_to || "");
  add(row, fieldIds.contract_probation, extracted.contract_probation || "");
  add(row, fieldIds.name_match, boolToText(rules.name_match));
  add(row, fieldIds.id_not_expired, boolToText(rules.id_not_expired));
  add(row, fieldIds.age_in_range, boolToText(rules.age_in_range));
  add(row, fieldIds.surname_top20, boolToText(rules.surname_top20));
  add(row, fieldIds.no_glasses, boolToText(rules.no_glasses));
  add(row, fieldIds.exception_reasons, Array.isArray(record.exception_reasons) ? record.exception_reasons.join("; ") : (record.exception_reasons || ""));
  add(row, fieldIds.has_exception, record.has_exception ? "异常" : "正常");

  return row;
}

function add(target, fieldId, value) {
  if (!fieldId) return;
  const text = value === null || value === undefined ? "" : String(value);
  if (!text.trim()) return;
  target[fieldId] = text;
}

function boolToText(value) {
  return value ? "是" : "否";
}

async function requestJson(url, options = {}) {
  const res = await fetch(url, options);
  const text = await res.text();
  try {
    return JSON.parse(text);
  } catch {
    return { code: res.status, msg: text };
  }
}

function chunk(items, size) {
  const out = [];
  for (let i = 0; i < items.length; i += size) {
    out.push(items.slice(i, i + size));
  }
  return out;
}

function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i++) {
    const key = argv[i];
    if (!key.startsWith("--")) continue;
    out[key.slice(2)] = argv[i + 1] && !argv[i + 1].startsWith("--") ? argv[++i] : "true";
  }
  return out;
}

function required(value, name) {
  if (!value) throw new Error(`Missing ${name}`);
  return value;
}
