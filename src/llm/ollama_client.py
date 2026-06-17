"""Client คุยกับ Local LLM ผ่าน Ollama HTTP API (chat + embeddings).

ทุกอย่างวิ่งบนเครื่อง/ใน LAN ขององค์กร — ข้อมูลไม่ออกนอก KGF
"""
from __future__ import annotations

import json
from typing import Any

import httpx

from config.settings import settings


class OllamaClient:
    def __init__(self, host: str | None = None, timeout: float = 120.0) -> None:
        self.host = (host or settings.ollama_host).rstrip("/")
        self._client = httpx.Client(base_url=self.host, timeout=timeout)

    # ---- Embeddings ----
    def embed(self, text: str, model: str | None = None) -> list[float]:
        resp = self._client.post(
            "/api/embeddings",
            json={"model": model or settings.embed_model, "prompt": text},
        )
        resp.raise_for_status()
        return resp.json()["embedding"]

    def embed_batch(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        # Ollama embeddings เป็น single-prompt; วน loop ให้เรียบง่ายและ deterministic
        return [self.embed(t, model=model) for t in texts]

    # ---- Chat (JSON mode) ----
    def chat_json(
        self,
        system: str,
        user: str,
        model: str | None = None,
        temperature: float = 0.1,
    ) -> dict[str, Any]:
        """เรียกโมเดลแบบบังคับ JSON output (Ollama format=json) แล้ว parse กลับมา"""
        resp = self._client.post(
            "/api/chat",
            json={
                "model": model or settings.llm_model,
                "format": "json",
                "stream": False,
                "options": {"temperature": temperature},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
        resp.raise_for_status()
        content = resp.json()["message"]["content"]
        return json.loads(content)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "OllamaClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
