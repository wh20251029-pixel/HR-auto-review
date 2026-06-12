# Lark Base Query Page Notes

Use these notes for authorized Lark/Feishu Base query share pages like:

```text
https://<tenant>.larkoffice.com/share/base/query/<shareToken>
```

## Runtime Access

Prefer an authenticated or authorized browser page context. A reliable local workflow is:

1. Start Chrome with remote debugging:

```bash
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
  --remote-debugging-port=9222 \
  --user-data-dir=/tmp/hr-auto-review-chrome \
  --no-first-run \
  --no-default-browser-check \
  "<query-page-url>"
```

2. Let the user log in if the page asks for login.
3. Use Chrome DevTools Protocol to run `fetch` inside that page context.

Do not read local browser cookie databases. Read only `document.cookie` from the authorized page context.

## Query Records

The query page may expose a single employee ID input, but the underlying endpoint can be called in a loop:

```http
POST /space/api/bitable/form/external/list_records
Content-Type: application/json
X-CSRFToken: <value from _csrf_token cookie>
```

Body:

```json
{
  "filter": "{\"conditions\":[{\"fieldId\":\"<employee_id_field_id>\",\"fieldType\":1,\"operator\":\"contains\",\"value\":[\"EMP0001\"],\"conditionId\":\"auto\"}],\"conjunction\":\"and\"}",
  "shareToken": "<shareToken>"
}
```

Discover `employee_id_field_id` from `get_share` or the first successful `list_records` response. For the ByteDance exercise observed during development, the employee ID field was `fld5RwTHmj` and the attachment field was `fldjBLY77O`, but skill users must discover and pass fields dynamically where possible.

## Attachments

The `list_records` response contains an attachment field with:

- `name`
- `attachmentToken`
- `mimeType`
- `size`
- `timeStamp`

Use the returned attachment array to compute attachment count. Do not assume exactly three attachments unless the current task explicitly requires exactly three categories and validation confirms them.

## Attachment Authorization

For preview/download authorization, call:

```http
POST /space/api/bitable/form/external/preview_attach
Content-Type: application/json
X-CSRFToken: <value from _csrf_token cookie>
```

Body:

```json
{
  "recordId": "<record id>",
  "fieldIds": ["<attachment field id>"],
  "shareToken": "<shareToken>"
}
```

The response can include `tokenToCDNInfo` entries:

```json
{
  "url": "https://.../object/...",
  "secret": "base64-key",
  "nonce": "base64-iv",
  "cipherType": "1"
}
```

When the CDN file is encrypted, decrypt it with AES-256-GCM using:

- key = `base64(secret)`
- iv = `base64(nonce)`
- auth tag = last 16 bytes of the downloaded blob
- ciphertext = all preceding bytes

If only preview images are returned for PDFs, use them for OCR/visual checks and try the original download endpoint exposed by the page UI for full PDFs. Treat unsupported original download as a run warning, not a reason to fake results.

## Observed Query-Share Permission Behavior

On the internal HR simulation query page tested during development:

- `preview_attach` returned encrypted CDN objects that decrypted to PNG preview images, not original PDFs.
- `/space/api/box/stream/download/all/<attachmentToken>/` returned HTTP 403 from the query share context.
- `/space/api/box/file/cdn_url_v2/` with `allow_down` returned `permitted:false`.

When this happens, keep the downloaded preview image, name it with a preview suffix such as `EMP0001_ID_Combined.preview.png`, and record `artifact_kind: preview` in the download summary or verification output. Do not treat the original PDF as downloaded unless file magic bytes start with `%PDF`.
