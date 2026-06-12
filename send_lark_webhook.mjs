#!/usr/bin/env node
/**
 * Send an exception summary to a Feishu/Lark incoming webhook.
 */

import fs from "node:fs/promises";

const args = parseArgs(process.argv.slice(2));
const inputPath = required(args.input, "--input");
const webhookUrl = args["webhook-url"] || process.env.FEISHU_BOT_WEBHOOK || process.env.FEISHU_WEBHOOK_URL || process.env.LARK_WEBHOOK_URL;
if (!webhookUrl) {
  throw new Error("Missing --webhook-url or FEISHU_BOT_WEBHOOK/FEISHU_WEBHOOK_URL/LARK_WEBHOOK_URL");
}

const summary = JSON.parse(await fs.readFile(inputPath, "utf8"));
const payload = buildTextPayload(summary);

const res = await fetch(webhookUrl, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(payload),
});
const text = await res.text();

const result = {
  ok: res.ok,
  status: res.status,
  response: text.slice(0, 2000),
  payload,
};
console.log(JSON.stringify(result, null, 2));
if (!res.ok) {
  throw new Error(`Webhook request failed with status ${res.status}`);
}

function buildTextPayload(summary) {
  const processed = summary.processed_employee_count ?? summary.records?.length ?? 0;
  const records = Array.isArray(summary.records) ? summary.records : [];
  const exceptionCount = summary.exception_count ?? records.filter((r) => isTruthy(r.has_exception)).length ?? 0;
  const exceptionIds = summary.exception_employee_ids?.length
    ? summary.exception_employee_ids
    : records.filter((r) => isTruthy(r.has_exception)).map((r) => r.employee_id).filter(Boolean);

  const lines = ["【人力运营材料审核提醒】", ""];
  if (exceptionCount > 0) {
    lines.push(`本次共审核 ${processed} 名员工，发现 ${exceptionCount} 名员工存在异常。`, "", "异常员工：");
    for (const record of records.filter((r) => isTruthy(r.has_exception))) {
      const employeeId = record.employee_id || record.emp_id || record.empId || "";
      const reasons = Array.isArray(record.exception_reasons)
        ? record.exception_reasons.join("; ")
        : String(record.exception_reasons || "");
      lines.push(`- ${employeeId}：${reasons}`);
    }
    lines.push("", "请进入飞书多维表查看完整审核结果。");
  } else {
    lines.push(`本次共审核 ${processed} 名员工，未发现异常。`);
  }

  return {
    msg_type: "text",
    content: {
      text: lines.join("\n"),
    },
  };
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

function isTruthy(value) {
  if (value === true) return true;
  if (value === false || value == null) return false;
  const text = String(value).trim().toLowerCase();
  return ["true", "1", "yes", "y", "是", "异常"].includes(text);
}
