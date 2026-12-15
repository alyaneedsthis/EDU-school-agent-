from __future__ import annotations

import json
import os
from typing import Any

from openai import OpenAI
from anthropic import Anthropic


class AIConfigError(RuntimeError):
    pass


def _openai_key() -> str:
    return (os.getenv("OPENAI_API_KEY") or "").strip()


def _anthropic_key() -> str:
    return (os.getenv("ANTHROPIC_API_KEY") or "").strip()


def provider_status() -> dict[str, Any]:
    openai_ok = bool(_openai_key()) and not _openai_key().startswith("sk-your-")
    anthropic_ok = bool(_anthropic_key()) and not _anthropic_key().startswith("sk-ant-your-")
    active = "openai" if openai_ok else ("anthropic" if anthropic_ok else None)
    return {
        "configured": bool(active),
        "provider": active,
        "openai_model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        "anthropic_model": os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-5"),
    }


def complete(
    system: str,
    user: str,
    *,
    json_mode: bool = False,
    temperature: float = 0.4,
    max_tokens: int = 2500,
) -> str:
    status = provider_status()
    if not status["configured"]:
        raise AIConfigError(
            "No live AI key found. Copy .env.example to .env and set OPENAI_API_KEY "
            "(or ANTHROPIC_API_KEY), then restart the server."
        )

    if status["provider"] == "openai":
        return _openai_complete(system, user, json_mode=json_mode, temperature=temperature, max_tokens=max_tokens)
    return _anthropic_complete(system, user, json_mode=json_mode, temperature=temperature, max_tokens=max_tokens)


def _openai_complete(system: str, user: str, json_mode: bool, temperature: float, max_tokens: int) -> str:
    client = OpenAI(api_key=_openai_key())
    kwargs: dict[str, Any] = {
        "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    response = client.chat.completions.create(**kwargs)
    return (response.choices[0].message.content or "").strip()


def _anthropic_complete(system: str, user: str, json_mode: bool, temperature: float, max_tokens: int) -> str:
    client = Anthropic(api_key=_anthropic_key())
    prompt = user
    if json_mode:
        prompt = user + "\n\nRespond with a single valid JSON object only."
    response = client.messages.create(
        model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-5"),
        max_tokens=max_tokens,
        temperature=temperature,
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    parts = []
    for block in response.content:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
    return "\n".join(parts).strip()


def parse_json(raw: str) -> dict:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re_strip_fence(raw)
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
        return {"data": data}
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            return json.loads(raw[start : end + 1])
        raise


def re_strip_fence(raw: str) -> str:
    lines = raw.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()
