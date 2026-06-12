#!/usr/bin/env node
/**
 * Write audited HR results into a writable Feishu/Lark Base that is already
 * open in the user's Chrome session.
 *
 * The script prefers the live browser session because the Base must inherit the
 * user's authenticated cookies and edit permissions. It writes values through
 * the command manager's SetRecord path and flushes the local operations queue
 * back to the live Base model.
 */

import fs from "node:fs/promises";
import path from "node:path";
import { connectCdp, evaluate, getPageTarget, writeJson } from "../../scripts/cdp_client.mjs";

const args = parseArgs(process.argv.slice(2));
const inputPath = required(args.input, "--input");
const outPath = args.out || "output/bitable_write_result.json";
const cdpBase = args["cdp-base"] || "http://127.0.0.1:9222";
const baseMatch = args["base-match"] || "my.feishu.cn/base/";
const tableId = args["table-id"] || null;

const records = JSON.parse(await fs.readFile(inputPath, "utf8"));
const auditedRecords = Array.isArray(records) ? records : records?.records;
if (!Array.isArray(auditedRecords)) {
  throw new Error("--input must be a JSON array of audited employee records or an audit summary with records");
}

const page = await getPageTarget(baseMatch, cdpBase);
const cdp = await connectCdp(page.webSocketDebuggerUrl);
await cdp.send("Runtime.enable");

const result = await evaluate(
  cdp.send,
  `(${writeIntoBase.toString()})(${JSON.stringify({
    records: auditedRecords,
    tableId,
  })})`,
);

await writeJson(outPath, result);
console.log(JSON.stringify(result, null, 2));
cdp.ws.close();
setTimeout(() => process.exit(0), 100);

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

async function writeIntoBase({ records, tableId }) {
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const findFieldId = (fieldMap, exactNames, fallbackNeedles = []) => {
    const loweredExact = exactNames.map((name) => String(name).toLowerCase());
    for (const [id, field] of Object.entries(fieldMap)) {
      const name = String(field?.name || "").toLowerCase();
      if (loweredExact.includes(name)) return id;
    }
    const loweredFallback = fallbackNeedles.map((name) => String(name).toLowerCase());
    for (const [id, field] of Object.entries(fieldMap)) {
      const name = String(field?.name || "").toLowerCase();
      if (loweredFallback.some((needle) => name.includes(needle))) return id;
    }
    return null;
  };
  const parseContractTerm = (value) => {
    const text = String(value || "").trim();
    if (!text) return { from: "", to: "" };

    const pair = text.match(
      /(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)\s*(?:至|到|—|-|~|～|\/)\s*(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)/,
    );
    if (pair) return { from: pair[1], to: pair[2] };

    const one = text.match(/(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)/);
    return one ? { from: one[1], to: "" } : { from: text, to: "" };
  };

  const waitForTable = async (timeoutMs = 30000) => {
    const started = Date.now();
    while (Date.now() - started < timeoutMs) {
      const ctx = window.bitableStore?.services?.[1]?.context;
      const base = ctx?.base;
      const table =
        (tableId && base?.getTableById?.(tableId)) ||
        base?.tableMap?.get?.(tableId) ||
        base?.getTables?.()?.[0] ||
        null;
      if (ctx?.commandManager && ctx?.localOperationsManager && base && table) {
        return { ctx, base, table };
      }
      await sleep(500);
    }
    throw new Error("Timed out waiting for the live Base table to load");
  };

  const { ctx, base, table } = await waitForTable();

  const resolvedTableId = tableId || table?.id || table?.getId?.() || null;
  if (!resolvedTableId) {
    throw new Error("Could not resolve the target table id");
  }

  const fieldEntries = table.fieldsMap instanceof Map
    ? [...table.fieldsMap.entries()]
    : Object.entries(table.fieldsMap || {});
  const fieldMap = Object.fromEntries(fieldEntries);

  const fieldIds = {
    employee_id: findFieldId(fieldMap, ["company_emp_id"], ["employee_id", "emp_id", "工号"]),
    id_legal_name: findFieldId(fieldMap, ["id_name"], ["身份证姓名", "legal_name"]),
    id_gender: findFieldId(fieldMap, ["id_gender"], ["性别", "gender"]),
    id_birth_date: findFieldId(fieldMap, ["id_birthday"], ["出生日期", "birth"]),
    id_valid_from: findFieldId(fieldMap, ["id_valid_from"], ["证件开始日期", "valid_from"]),
    id_valid_to: findFieldId(fieldMap, ["id_valid_to"], ["证件到期日期", "valid_to"]),
    degree_name: findFieldId(fieldMap, ["degree_stu_name"], ["学历姓名", "name"]),
    degree_level: findFieldId(fieldMap, ["degree_level"], ["学历"]),
    degree_school: findFieldId(fieldMap, ["degree_school"], ["学校", "school"]),
    degree_major: findFieldId(fieldMap, ["degree_major"], ["专业", "major"]),
    degree_graduation_date: findFieldId(fieldMap, ["degree_date"], ["毕业日期", "graduation_date"]),
    degree_certificate_no: findFieldId(fieldMap, ["degree_no"], ["毕业证书编号", "certificate_no"]),
    contract_employer: findFieldId(fieldMap, ["company"], ["用人单位", "employer"]),
    contract_employee_name: findFieldId(fieldMap, ["company_emp_name"], ["合同员工姓名", "employee_name"]),
    contract_employee_id: findFieldId(fieldMap, ["company_emp_id"], ["合同工号", "employee_id"]),
    contract_title: findFieldId(fieldMap, ["company_title"], ["岗位", "title"]),
    contract_term_from: findFieldId(fieldMap, ["company_contract_from"], ["合同期限开始", "contract_from"]),
    contract_term_to: findFieldId(fieldMap, ["company_contract_to"], ["合同期限结束", "contract_to"]),
    contract_probation: findFieldId(fieldMap, ["company_probation"], ["试用期", "probation"]),
  };

  const existingIds = [...table.getRecordIds()];

  const updates = [];
  for (let index = 0; index < records.length; index += 1) {
    const record = records[index];
    const recordId = existingIds[index] || `rec_${index}_${Date.now().toString(36)}`;
    const extracted = record.extracted || {};
    const contractTerm = parseContractTerm(extracted.contract_term || "");
    const cells = [
      [fieldIds.employee_id, record.employee_id || record.empId || record.emp_id || ""],
      [fieldIds.id_legal_name, extracted.id_legal_name || ""],
      [fieldIds.id_gender, extracted.id_gender || ""],
      [fieldIds.id_birth_date, extracted.id_birth_date || ""],
      [fieldIds.id_valid_from, extracted.id_valid_from || ""],
      [fieldIds.id_valid_to, extracted.id_valid_to || ""],
      [fieldIds.degree_name, extracted.degree_name || ""],
      [fieldIds.degree_level, extracted.degree_level || ""],
      [fieldIds.degree_school, extracted.degree_school || ""],
      [fieldIds.degree_major, extracted.degree_major || ""],
      [fieldIds.degree_graduation_date, extracted.degree_graduation_date || ""],
      [fieldIds.degree_certificate_no, extracted.degree_certificate_no || ""],
      [fieldIds.contract_employer, extracted.contract_employer || ""],
      [fieldIds.contract_employee_name, extracted.contract_employee_name || ""],
      [fieldIds.contract_employee_id, extracted.contract_employee_id || record.employee_id || ""],
      [fieldIds.contract_title, extracted.contract_title || ""],
      [fieldIds.contract_term_from, contractTerm.from || ""],
      [fieldIds.contract_term_to, contractTerm.to || ""],
      [fieldIds.contract_probation, extracted.contract_probation || ""],
    ].filter(([fieldId, value]) => Boolean(fieldId) && String(value || "").trim().length > 0);

    const setRecordData = Object.fromEntries(
      cells.map(([fieldId, value]) => [fieldId, makeTextCellValue(value)]),
    );
    if (Object.keys(setRecordData).length === 0) {
      updates.push({ record_id: recordId, employee_id: record.employee_id || record.empId || record.emp_id || "" });
      continue;
    }

    const isNewRow = index >= existingIds.length;
    const result = ctx.commandManager.execute(
      isNewRow
        ? {
            cmd: "ExtendAddRecord",
            tableId: resolvedTableId,
            viewId: table.getActiveViewId?.() || table.activeViewId || "vew6GM79WC",
            recordId,
            record: setRecordData,
            from: "hr-auto-review",
          }
        : {
            cmd: "SetRecord",
            tableId: resolvedTableId,
            viewId: table.getActiveViewId?.() || table.activeViewId || "vew6GM79WC",
            recordId,
            data: setRecordData,
          },
    );
    if (result?.operation) {
      ctx.localOperationsManager.enqueue(result.operation);
    }
    updates.push({ record_id: recordId, employee_id: record.employee_id || record.empId || record.emp_id || "" });
  }

  ctx.localOperationsManager.saveAllOperations();
  await sleep(4000);

  const written = updates.map((item) => ({
    ...item,
    snapshot: Object.fromEntries(
      Object.entries(fieldIds)
        .filter(([, fieldId]) => Boolean(fieldId))
        .map(([key, fieldId]) => [key, table.getRecordDataById(item.record_id)?.[fieldId]?.value ?? null]),
    ),
  }));

  return {
    table_id: resolvedTableId,
    processed_employee_count: records.length,
    row_count_after_write: table.getRecordIds().length,
    field_ids: fieldIds,
    rows: written,
  };
}

function makeTextCellValue(text) {
  return {
    type: 1,
    value: [{ type: "text", text: String(text) }],
  };
}
