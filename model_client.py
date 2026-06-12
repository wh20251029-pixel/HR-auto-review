#!/usr/bin/env python3
"""Generic multimodal model client for HR attachment extraction.

This module is intentionally provider-neutral. It only assumes an HTTP
endpoint that accepts a chat/completions-style request with an image_url
payload. The concrete provider, endpoint, and auth header are all configured
through environment variables.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ModelClientConfig:
    base_url: str
    model_name: str
    api_key: str
    api_key_header: str
    api_key_prefix: str
    chat_path: str
    timeout: int
    temperature: float


def load_config() -> ModelClientConfig | None:
    base_url = os.environ.get("HR_MM_MODEL_BASE_URL", "").strip()
    model_name = os.environ.get("HR_MM_MODEL_NAME", "").strip()
    if not base_url or not model_name:
        return None
    api_key = os.environ.get("HR_MM_MODEL_API_KEY", "").strip()
    api_key_header = os.environ.get("HR_MM_MODEL_API_KEY_HEADER", "Authorization").strip() or "Authorization"
    api_key_prefix = os.environ.get("HR_MM_MODEL_API_KEY_PREFIX", "Bearer ").strip()
    chat_path = os.environ.get("HR_MM_MODEL_CHAT_PATH", "/chat/completions").strip() or "/chat/completions"
    timeout = int(os.environ.get("HR_MM_MODEL_TIMEOUT", "90"))
    temperature = float(os.environ.get("HR_MM_MODEL_TEMPERATURE", "0"))
    return ModelClientConfig(
        base_url=base_url,
        model_name=model_name,
        api_key=api_key,
        api_key_header=api_key_header,
        api_key_prefix=api_key_prefix,
        chat_path=chat_path,
        timeout=timeout,
        temperature=temperature,
    )


def image_data_url(path: Path) -> str:
    mime = "image/png"
    suffix = path.suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        mime = "image/jpeg"
    elif suffix == ".webp":
        mime = "image/webp"
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{data}"


def extract_json_blob(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    if not text:
        return {}
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0 or end <= start:
        return {}
    try:
        parsed = json.loads(text[start : end + 1])
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def call_multimodal_model(path: Path, prompt: dict[str, Any]) -> dict[str, Any]:
    config = load_config()
    if not config:
        return {
            "ok": False,
            "error": "model_not_configured",
            "raw_text": "",
            "parsed": {},
            "model_name": "",
            "model_hash": "",
        }

    body = {
        "model": config.model_name,
        "temperature": config.temperature,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": "You extract structured data from HR document images and return only valid JSON.",
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": json.dumps(prompt, ensure_ascii=False)},
                    {"type": "image_url", "image_url": {"url": image_data_url(path)}},
                ],
            },
        ],
    }

    request = urllib.request.Request(
        f"{config.base_url.rstrip('/')}{config.chat_path}",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    if config.api_key:
        value = f"{config.api_key_prefix}{config.api_key}" if config.api_key_header.lower() == "authorization" else config.api_key
        request.add_header(config.api_key_header, value)

    try:
        with urllib.request.urlopen(request, timeout=config.timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {
            "ok": False,
            "error": f"http_{exc.code}",
            "raw_text": exc.read().decode("utf-8", "ignore"),
            "parsed": {},
            "model_name": config.model_name,
            "model_hash": "",
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
            "raw_text": "",
            "parsed": {},
            "model_name": config.model_name,
            "model_hash": "",
        }

    content = ""
    try:
        content = payload["choices"][0]["message"]["content"]
    except Exception:
        content = ""
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)

    parsed = extract_json_blob(content)
    return {
        "ok": bool(parsed),
        "error": "" if parsed else "empty_or_invalid_json",
        "raw_text": content,
        "parsed": parsed,
        "model_name": config.model_name,
        "model_hash": hashlib.sha256(content.encode("utf-8")).hexdigest()[:12] if content else "",
    }
