#!/usr/bin/env node
/**
 * Query an authorized Lark Base query page for employee attachments.
 *
 * Requires Chrome running with remote debugging and the query page authorized:
 *   Google Chrome --remote-debugging-port=9222 --user-data-dir=/tmp/hr-auto-review-chrome "<url>"
 */

import fs from "node:fs/promises";
import path from "node:path";
import crypto from "node:crypto";

const args = parseArgs(process.argv.slice(2));
const cdpBase = args["cdp-base"] || "http://127.0.0.1:9222";
const queryUrl = required(args.url, "--url");
const employeeIdsPath = required(args["employee-ids"], "--employee-ids");
const outDir = args.out || "output/hr-auto-review";
const shareToken = args["share-token"] || queryUrl.split("/").filter(Boolean).at(-1);
const employeeFieldId = args["employee-field-id"] || null;
const attachmentFieldId = args["attachment-field-id"] || null;
const downloadVia = args["download-via"] || "auto";
const cachedRecordsPath = args.records || null;
const limit = args.limit ? Number(args.limit) : null;

const employeePayload = JSON.parse(await fs.readFile(employeeIdsPath, "utf8"));
let employeeIds = extractEmployeeIds(employeePayload);
if (!employeeIds.length) throw new Error("No employee IDs found in --employee-ids JSON");
if (Number.isFinite(limit) && limit > 0) employeeIds = employeeIds.slice(0, limit);

await fs.mkdir(outDir, { recursive: true });
const page = await getOrOpenPage(cdpBase, queryUrl);
const cdp = await connectCdp(page.webSocketDebuggerUrl);
await cdp.send("Runtime.enable");
await cdp.send("Page.enable");

await cdp.send("Page.navigate", { url: queryUrl });
await sleep(5000);

const metadata = await evaluate(cdp.send, `(${pageProbe.toString()})(${JSON.stringify(shareToken)})`);
const empField = employeeFieldId || metadata.employeeFieldId;
const attachField = attachmentFieldId || metadata.attachmentFieldId;
if (!empField || !attachField) {
  throw new Error(`Could not determine field IDs. metadata=${JSON.stringify(metadata)}`);
}

let records;
if (cachedRecordsPath) {
  const cached = JSON.parse(await fs.readFile(cachedRecordsPath, "utf8"));
  records = normalizeRecords(cached).filter((record) => employeeIds.includes(record.employee_id));
} else {
  records = await evaluate(
    cdp.send,
    `(${queryEmployees.toString()})(${JSON.stringify({
      employeeIds,
      shareToken,
      employeeFieldId: empField,
      attachmentFieldId: attachField,
    })})`,
  );
}

await fs.writeFile(path.join(outDir, "attachment_records.json"), JSON.stringify(records, null, 2), "utf8");

if (args.download !== "false") {
  const downloadSummary = [];
  for (const record of records) {
    const employeeDir = path.join(outDir, "downloads", record.employee_id);
    await fs.mkdir(employeeDir, { recursive: true });
    if (!record.record_id || !record.attachments?.length) {
      downloadSummary.push({ employee_id: record.employee_id, status: "no_attachments" });
      continue;
    }
    const cdnInfo = await evaluate(
      cdp.send,
      `(${authorizeAttachments.toString()})(${JSON.stringify({
        recordId: record.record_id,
        attachmentFieldId: attachField,
        shareToken,
      })})`,
    );
    for (const attachment of record.attachments) {
      const info = cdnInfo[attachment.attachmentToken];
      if (!info) {
        downloadSummary.push({ employee_id: record.employee_id, name: attachment.name, status: "no_cdn_info" });
        continue;
      }
      const filePath = path.join(employeeDir, safeName(attachment.name));
      const downloaded = await downloadEncryptedCdn(info, filePath, cdp, downloadVia);
      downloadSummary.push({ employee_id: record.employee_id, name: attachment.name, ...downloaded });
    }
  }
  const summaryPath = path.join(outDir, "download_summary.json");
  const summary = args["merge-summary"] === "true"
    ? await mergeDownloadSummary(summaryPath, downloadSummary)
    : downloadSummary;
  await fs.writeFile(summaryPath, JSON.stringify(summary, null, 2), "utf8");
}

console.log(JSON.stringify({
  employee_count: employeeIds.length,
  queried_record_count: records.filter((r) => r.total > 0).length,
  attachment_count: records.reduce((sum, r) => sum + (r.attachments?.length || 0), 0),
  output_dir: outDir,
}, null, 2));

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

function extractEmployeeIds(payload) {
  if (Array.isArray(payload)) {
    if (payload.every((item) => typeof item === "string")) return payload;
    return payload.map((item) => item.employee_id || item.empId || item.emp_id).filter(Boolean);
  }
  return payload.employee_ids || payload.employeeIds || payload.ids || [];
}

function normalizeRecords(payload) {
  const rows = Array.isArray(payload) ? payload : payload.records || [];
  return rows.map((record) => ({
    employee_id: record.employee_id || record.empId || record.emp_id,
    status: record.status,
    code: record.code,
    msg: record.msg,
    total: record.total || 0,
    record_id: record.record_id || record.recordId,
    attachments: (record.attachments || []).map((attachment) => ({
      name: attachment.name,
      attachmentToken: attachment.attachmentToken || attachment.id,
      mimeType: attachment.mimeType,
      size: attachment.size,
      timeStamp: attachment.timeStamp,
    })),
  })).filter((record) => record.employee_id);
}

function safeName(name) {
  return String(name || "attachment.bin").replace(/[\\/:*?"<>|]/g, "_");
}

async function mergeDownloadSummary(summaryPath, latest) {
  let existing = [];
  try {
    existing = JSON.parse(await fs.readFile(summaryPath, "utf8"));
  } catch {
    existing = [];
  }
  const key = (row) => `${row.employee_id || ""}\u0000${row.name || ""}`;
  const merged = new Map(existing.map((row) => [key(row), row]));
  for (const row of latest) merged.set(key(row), row);
  return [...merged.values()].sort((a, b) => key(a).localeCompare(key(b)));
}

async function getOrOpenPage(base, url) {
  let pages;
  try {
    pages = await fetch(`${base}/json/list`).then((r) => r.json());
  } catch (error) {
    throw new Error(`Could not reach Chrome DevTools at ${base}. Start Chrome with --remote-debugging-port=9222 and open the authorized query page. Cause: ${error.message}`);
  }
  const existing = pages.find((p) => p.type === "page" && (p.url || "").includes("/share/base/query/"));
  if (existing) return existing;
  const created = await fetch(`${base}/json/new?${encodeURIComponent(url)}`).then((r) => r.json());
  return created;
}

async function connectCdp(wsUrl) {
  const ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener("open", resolve, { once: true });
    ws.addEventListener("error", reject, { once: true });
  });
  let id = 0;
  const pending = new Map();
  ws.addEventListener("message", (event) => {
    const msg = JSON.parse(event.data);
    if (!msg.id || !pending.has(msg.id)) return;
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
  });
  return {
    ws,
    send(method, params = {}) {
      const requestId = ++id;
      ws.send(JSON.stringify({ id: requestId, method, params }));
      return new Promise((resolve, reject) => {
        pending.set(requestId, { resolve, reject });
        setTimeout(() => {
          if (pending.delete(requestId)) reject(new Error(`CDP timeout: ${method}`));
        }, 30000);
      });
    },
  };
}

async function evaluate(send, expression) {
  const result = await send("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
  return result.result?.value;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function downloadEncryptedCdn(info, filePath, cdp, mode) {
  const fetched = await fetchCdnBytes(info.url, cdp, mode);
  if (!fetched.ok) return { status: "download_failed", http_status: fetched.status, via: fetched.via };
  const encrypted = fetched.bytes;

  if (!info.secret || !info.nonce || info.cipherType !== "1") {
    await fs.writeFile(filePath, encrypted);
    return finalizeSaved("saved_plain", filePath, encrypted, fetched.via);
  }

  const key = Buffer.from(info.secret, "base64");
  const iv = Buffer.from(info.nonce, "base64");
  const tag = encrypted.subarray(encrypted.length - 16);
  const ciphertext = encrypted.subarray(0, encrypted.length - 16);
  const decipher = crypto.createDecipheriv("aes-256-gcm", key, iv);
  decipher.setAuthTag(tag);
  const decrypted = Buffer.concat([decipher.update(ciphertext), decipher.final()]);
  await fs.writeFile(filePath, decrypted);
  return finalizeSaved("saved_decrypted", filePath, decrypted, fetched.via);
}

async function fetchCdnBytes(url, cdp, mode) {
  if (mode !== "browser") {
    try {
      const res = await fetch(url);
      const bytes = Buffer.from(await res.arrayBuffer());
      if (res.ok || mode === "node") return { ok: res.ok, status: res.status, bytes, via: "node" };
    } catch (error) {
      if (mode === "node") return { ok: false, status: `node_fetch_error:${error.message}`, bytes: Buffer.alloc(0), via: "node" };
    }
  }

  const result = await evaluate(
    cdp.send,
    `(${browserFetchBase64.toString()})(${JSON.stringify(url)})`,
  );
  return {
    ok: result.ok,
    status: result.status,
    bytes: Buffer.from(result.base64 || "", "base64"),
    via: "browser",
  };
}

async function finalizeSaved(status, filePath, bytes, via) {
  const kind = detectKind(bytes);
  let finalPath = filePath;
  if (kind.extension && path.extname(filePath).toLowerCase() !== kind.extension) {
    const parsed = path.parse(filePath);
    const suffix = path.extname(filePath).toLowerCase() === ".pdf" && kind.extension !== ".pdf"
      ? ".preview"
      : "";
    finalPath = path.join(parsed.dir, `${parsed.name}${suffix}${kind.extension}`);
    await fs.rename(filePath, finalPath);
  }
  return {
    status,
    path: finalPath,
    bytes: bytes.length,
    via,
    magic: kind.magic,
    media_type: kind.mediaType,
    artifact_kind: kind.mediaType === "application/pdf" ? "original" : "preview",
    looks_like_pdf: kind.mediaType === "application/pdf",
  };
}

function detectKind(bytes) {
  const magic = bytes.subarray(0, 8).toString("utf8");
  if (bytes.subarray(0, 4).toString("utf8") === "%PDF") {
    return { magic, mediaType: "application/pdf", extension: ".pdf" };
  }
  if (bytes.length >= 8 && bytes[0] === 0x89 && bytes.subarray(1, 4).toString("ascii") === "PNG") {
    return { magic, mediaType: "image/png", extension: ".png" };
  }
  if (bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) {
    return { magic, mediaType: "image/jpeg", extension: ".jpg" };
  }
  return { magic, mediaType: "application/octet-stream", extension: "" };
}

async function pageProbe(shareToken) {
  const csrf = document.cookie.split(";").map((x) => x.trim().split("=")).find(([k]) => k === "_csrf_token")?.[1] || "";
  const shareRes = await fetch("/space/api/bitable/form/external/get_share", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
    body: JSON.stringify({ shareToken }),
  });
  const share = await shareRes.json();
  const dataText = share.data?.data || "{}";
  const data = typeof dataText === "string" ? JSON.parse(dataText) : dataText;
  const fieldMap = data.fieldMap || {};
  const fields = Object.entries(fieldMap).map(([id, field]) => ({ id, ...field }));
  return {
    employeeFieldId: fields.find((f) => /工号|emp/i.test(f.name || ""))?.id,
    attachmentFieldId: fields.find((f) => f.type === 17 || /附件|attachment/i.test(f.name || ""))?.id,
    fieldMap,
  };
}

async function queryEmployees({ employeeIds, shareToken, employeeFieldId, attachmentFieldId }) {
  const csrf = document.cookie.split(";").map((x) => x.trim().split("=")).find(([k]) => k === "_csrf_token")?.[1] || "";
  const out = [];
  for (const employeeId of employeeIds) {
    const filter = JSON.stringify({
      conditions: [{
        fieldId: employeeFieldId,
        fieldType: 1,
        operator: "contains",
        value: [employeeId],
        conditionId: "auto",
      }],
      conjunction: "and",
    });
    const res = await fetch("/space/api/bitable/form/external/list_records", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify({ filter, shareToken }),
    });
    const json = await res.json();
    const data = json.data || {};
    const recordId = data.recordIDs?.[0] || null;
    const record = recordId ? data.recordMap?.[recordId] : null;
    const attachments = record?.[attachmentFieldId]?.value || [];
    out.push({
      employee_id: employeeId,
      status: res.status,
      code: json.code,
      msg: json.msg,
      total: data.total || 0,
      record_id: recordId,
      attachments: attachments.map((a) => ({
        name: a.name,
        attachmentToken: a.attachmentToken || a.id,
        mimeType: a.mimeType,
        size: a.size,
        timeStamp: a.timeStamp,
      })),
    });
  }
  return out;
}

async function authorizeAttachments({ recordId, attachmentFieldId, shareToken }) {
  const csrf = document.cookie.split(";").map((x) => x.trim().split("=")).find(([k]) => k === "_csrf_token")?.[1] || "";
  const res = await fetch("/space/api/bitable/form/external/preview_attach", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
    body: JSON.stringify({ recordId, fieldIds: [attachmentFieldId], shareToken }),
  });
  const json = await res.json();
  return json.data?.tokenToCDNInfo || {};
}

async function browserFetchBase64(url) {
  const res = await fetch(url);
  const buffer = await res.arrayBuffer();
  const bytes = new Uint8Array(buffer);
  let binary = "";
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return {
    ok: res.ok,
    status: res.status,
    contentType: res.headers.get("content-type"),
    base64: btoa(binary),
  };
}
