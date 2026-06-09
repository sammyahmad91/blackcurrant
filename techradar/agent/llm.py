"""Ollama LLM client for research synthesis."""

from __future__ import annotations

import json

import httpx

from techradar.config import load_settings
from techradar.utils.logging import get_logger

logger = get_logger(__name__)


class OllamaClient:
    def __init__(self):
        cfg = load_settings().agent
        self.base_url = cfg.ollama_base_url.rstrip("/")
        self.model = cfg.ollama_model

    def generate(self, prompt: str, system: str | None = None) -> str:
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.2},
        }
        if system:
            payload["system"] = system

        with httpx.Client(timeout=120) as client:
            resp = client.post(f"{self.base_url}/api/generate", json=payload)
            resp.raise_for_status()
            return resp.json().get("response", "").strip()

    def generate_json(self, prompt: str, system: str | None = None) -> dict:
        text = self.generate(prompt, system)
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end == -1:
            raise ValueError(f"LLM did not return JSON: {text[:200]}")
        return json.loads(text[start : end + 1])
