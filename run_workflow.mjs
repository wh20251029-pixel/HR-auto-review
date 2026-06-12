#!/usr/bin/env node
/**
 * Run the full HR auto-review workflow end to end.
 */

import path from "node:path";
import fs from "node:fs";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

const args = parseArgs(process.argv.slice(2));
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const employeeFile = required(args["employee-file"], "--employee-file");
const queryUrl = required(args["query-url"], "--query-url");
const artifactDir = args["artifact-dir"] || "output/hr-auto-review-run";
const reportDir = args["report-dir"] || "output";
const cdpBase = args["cdp-base"] || "http://127.0.0.1:9222";
const shareToken = args["share-token"] || null;
const limit = args.limit || null;
const debugDir = args["debug-dir"] || null;
const webhookUrl = args["webhook-url"] || process.env.FEISHU_BOT_WEBHOOK || process.env.FEISHU_WEBHOOK_URL || process.env.LARK_WEBHOOK_URL || null;
const bitableTableId = args["bitable-table-id"] || null;
const bitableAppToken = args["bitable-app-token"] || args["bitable-app"] || null;
const bitableApi = args["bitable-api"] === "true" || Boolean(process.env.FEISHU_USER_ACCESS_TOKEN);
const skipBitable = args["skip-bitable"] === "true";
const skipWebhook = args["skip-webhook"] === "true";

const employeeIdsJson = path.join(artifactDir, "employee_ids.json");
const attachmentRecordsJson = path.join(artifactDir, "attachment_records.json");
const downloadsDir = path.join(artifactDir, "downloads");
const downloadVerificationJson = path.join(artifactDir, "download_verification.json");
const extractedJson = path.join(artifactDir, "extracted_records.json");
const auditJson = path.join(artifactDir, "audit_result.json");
const ocrMode = args.ocr || "apple-vision";

run("python3", [script("hr-auto-review/scripts/read_employee_ids.py"), employeeFile, "--out", employeeIdsJson]);

const downloaderArgs = [
  script("hr-auto-review/scripts/lark_query_downloader.mjs"),
  "--url", queryUrl,
  "--employee-ids", employeeIdsJson,
  "--out", artifactDir,
  "--cdp-base", cdpBase,
];
if (shareToken) downloaderArgs.push("--share-token", shareToken);
if (limit) downloaderArgs.push("--limit", String(limit));
run("node", downloaderArgs);

run("python3", [
  script("hr-auto-review/scripts/verify_downloads.py"),
  "--records", attachmentRecordsJson,
  "--downloads", downloadsDir,
  "--out", downloadVerificationJson,
]);

if (ocrMode === "apple-vision") {
  const imageFiles = findFiles(downloadsDir, [".png", ".jpg", ".jpeg"]);
  if (!imageFiles.length) {
    throw new Error(`No image files found for Apple Vision OCR under ${downloadsDir}`);
  }
  const ocrBin = path.join(artifactDir, "vision_ocr");
  const ocrJson = path.join(artifactDir, "vision_ocr_results.json");
  run("clang", [
    "-fobjc-arc",
    "-fblocks",
    "-framework",
    "Foundation",
    "-framework",
    "AppKit",
    "-framework",
    "Vision",
    script("hr-auto-review/scripts/vision_ocr.m"),
    "-o",
    ocrBin,
  ]);
  runToFile(ocrBin, imageFiles, ocrJson);
  run("python3", [
    script("hr-auto-review/scripts/extract_fields_from_vision_ocr.py"),
    "--downloads",
    downloadsDir,
    "--ocr-json",
    ocrJson,
    "--out",
    extractedJson,
  ]);
} else {
  run("python3", [
    script("hr-auto-review/scripts/extract_fields.py"),
    downloadsDir,
    "--out",
    extractedJson,
    ...(debugDir ? ["--debug-dir", debugDir] : []),
  ]);
}

run("python3", [
  script("hr-auto-review/scripts/audit_rules.py"),
  extractedJson,
  "--out",
  auditJson,
]);

run("python3", [
  script("hr-auto-review/scripts/build_review_outputs.py"),
  auditJson,
  "--out-dir",
  reportDir,
]);

if (!skipBitable && bitableTableId) {
  if (bitableApi && bitableAppToken) {
    run("node", [
      script("hr-auto-review/scripts/write_results_to_bitable_openapi.mjs"),
      "--input",
      auditJson,
      "--app-token",
      bitableAppToken,
      "--table-id",
      bitableTableId,
    ]);
  } else {
    run("node", [
      script("hr-auto-review/scripts/write_results_to_bitable.mjs"),
      "--input",
      auditJson,
      "--table-id",
      bitableTableId,
    ]);
  }
}

if (!skipWebhook && webhookUrl) {
  run("node", [
    script("hr-auto-review/scripts/send_lark_webhook.mjs"),
    "--input",
    auditJson,
    "--webhook-url",
    webhookUrl,
  ]);
}

console.log(JSON.stringify({
  artifact_dir: artifactDir,
  report_dir: reportDir,
  employee_ids: employeeIdsJson,
  attachment_records: attachmentRecordsJson,
  download_verification: downloadVerificationJson,
  extracted: extractedJson,
  audit: auditJson,
}, null, 2));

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

function script(relPath) {
  return path.join(root, relPath);
}

function run(cmd, args) {
  const result = spawnSync(cmd, args, { stdio: "inherit" });
  if (result.status !== 0) {
    throw new Error(`${cmd} ${args.join(" ")} failed with status ${result.status}`);
  }
}

function runToFile(cmd, args, outPath) {
  const result = spawnSync(cmd, args, { encoding: "utf8", maxBuffer: 1024 * 1024 * 50 });
  if (result.status !== 0) {
    if (result.stderr) process.stderr.write(result.stderr);
    throw new Error(`${cmd} ${args.join(" ")} failed with status ${result.status}`);
  }
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.writeFileSync(outPath, result.stdout, "utf8");
}

function findFiles(dir, extensions) {
  const out = [];
  const wanted = new Set(extensions.map((ext) => ext.toLowerCase()));
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const fullPath = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...findFiles(fullPath, extensions));
    if (entry.isFile() && wanted.has(path.extname(entry.name).toLowerCase())) out.push(fullPath);
  }
  return out.sort();
}
