"""Shared LLM client with Gemini, OpenRouter, and Groq fallback chains."""

from __future__ import annotations

import json
import os
from typing import Any

import requests
from dotenv import load_dotenv

load_dotenv()


def _is_configured(key: str | None, placeholder_tokens: tuple[str, ...]) -> bool:
    if not key:
        return False
    cleaned = key.strip()
    if not cleaned:
        return False
    return not any(tok in cleaned for tok in placeholder_tokens)


def _call_gemini(prompt: str, json_mode: bool = False) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not _is_configured(api_key, ("YourGeminiApiKey",)):
        raise RuntimeError("GEMINI_API_KEY not configured")

    model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip() or "gemini-2.0-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload: dict[str, Any] = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4},
    }
    if json_mode:
        payload["generationConfig"]["responseMimeType"] = "application/json"

    resp = requests.post(url, json=payload, timeout=45)
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()


def _call_openai_compatible(
    url: str,
    api_key: str,
    model: str,
    prompt: str,
    json_mode: bool = False,
) -> str:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.4,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    resp = requests.post(url, headers=headers, json=payload, timeout=45)
    resp.raise_for_status()
    data = resp.json()
    return data["choices"][0]["message"]["content"].strip()


def _call_openrouter(prompt: str, json_mode: bool = False) -> str:
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not _is_configured(api_key, ("yourOpenRouterApiKey",)):
        raise RuntimeError("OPENROUTER_API_KEY not configured")
    model = os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free").strip()
    return _call_openai_compatible(
        "https://openrouter.ai/api/v1/chat/completions",
        api_key,
        model,
        prompt,
        json_mode=json_mode,
    )


def _call_groq(prompt: str, json_mode: bool = False) -> str:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not _is_configured(api_key, ("yourGroqApiKey",)):
        raise RuntimeError("GROQ_API_KEY not configured")
    model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()
    return _call_openai_compatible(
        "https://api.groq.com/openai/v1/chat/completions",
        api_key,
        model,
        prompt,
        json_mode=json_mode,
    )


def call_llm_with_fallback(
    prompt: str,
    json_mode: bool = False,
    provider_order: tuple[str, ...] = ("gemini", "groq", "openrouter"),
) -> str:
    """Invoke configured LLM providers in order until one succeeds."""
    dispatch = {
        "gemini": _call_gemini,
        "openrouter": _call_openrouter,
        "groq": _call_groq,
    }
    errors: list[str] = []
    for provider in provider_order:
        fn = dispatch.get(provider)
        if fn is None:
            continue
        try:
            return fn(prompt, json_mode=json_mode)
        except Exception as exc:
            errors.append(f"{provider}: {exc}")

    raise RuntimeError("All LLM providers failed: " + " | ".join(errors))


def parse_json_response(raw_text: str) -> dict[str, Any]:
    """Extract and parse a JSON object from an LLM response."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return json.loads(cleaned)
