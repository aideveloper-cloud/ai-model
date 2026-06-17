"""Analysis engine (W7) — RAG + Local LLM + guardrails

ขั้นตอน:
  1. retrieve บริบท SKU ที่เกี่ยวข้อง (RAG)
  2. ให้ Local LLM วิเคราะห์ โดยบังคับ output เป็น JSON ตาม schema
  3. validate schema + บังคับ guardrails (BU, confidence, provenance)
  4. ตั้ง status = needs_review ถ้า confidence ต่ำกว่า threshold
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema

from config.settings import PROMPTS_DIR, SCHEMAS_DIR, settings
from src.llm.ollama_client import OllamaClient
from src.rag.retriever import Retriever

_SYSTEM_PROMPT = (PROMPTS_DIR / "analyst_system_prompt.md").read_text(encoding="utf-8")
_SCHEMA = json.loads((SCHEMAS_DIR / "analysis_output.schema.json").read_text(encoding="utf-8"))


class Analyst:
    def __init__(self, retriever: Retriever, llm: OllamaClient) -> None:
        self.retriever = retriever
        self.llm = llm

    def analyze(self, question: str, business_unit: str | None = None) -> dict[str, Any]:
        hits = self.retriever.retrieve(question, business_unit=business_unit)
        context = Retriever.to_context_block(hits)
        allowed_sources = [h.sku_code for h in hits]

        user_msg = (
            f"คำถามจากผู้บริหาร:\n{question}\n\n"
            f"=== CONTEXT (ใช้ได้เฉพาะข้อมูลนี้เท่านั้น) ===\n{context}\n\n"
            f"sku_code ที่อนุญาตให้อ้างใน sources: {allowed_sources}\n\n"
            "ตอบเป็น JSON ตาม schema เท่านั้น"
        )

        try:
            result = self.llm.chat_json(_SYSTEM_PROMPT, user_msg)
        except json.JSONDecodeError:
            return self._fallback("โมเดลตอบกลับไม่เป็น JSON ที่ถูกต้อง")

        return self._enforce_guardrails(result, allowed_sources)

    # ---- Guardrails หลัง LLM ----
    def _enforce_guardrails(
        self, result: dict[str, Any], allowed_sources: list[str]
    ) -> dict[str, Any]:
        # 1. validate ตาม JSON schema
        try:
            jsonschema.validate(result, _SCHEMA)
        except jsonschema.ValidationError as e:
            return self._fallback(f"ผลลัพธ์ไม่ผ่าน schema: {e.message}")

        # 2. provenance — ตัด sources ที่ไม่ได้อยู่ใน context จริง (กัน hallucination)
        cleaned = [s for s in result.get("sources", []) if s in allowed_sources]
        if cleaned != result.get("sources", []):
            result.setdefault("caveats", []).append(
                "ระบบตัด source ที่ไม่พบในบริบทออก (provenance guard)"
            )
        result["sources"] = cleaned

        # 3. ถ้าไม่มี context เลย แต่โมเดลยังตอบ ok -> บังคับ insufficient
        if not allowed_sources and result.get("status") == "ok":
            result["status"] = "insufficient_context"
            result["kgf_ai_confidence"] = min(result.get("kgf_ai_confidence", 0.0), 0.3)

        # 4. confidence ต่ำกว่า threshold -> ส่งให้คนตรวจ
        if (
            result.get("status") == "ok"
            and result.get("kgf_ai_confidence", 0.0) < settings.confidence_review_threshold
        ):
            result["status"] = "needs_review"

        result["_meta"] = {
            "review_threshold": settings.confidence_review_threshold,
            "context_count": len(allowed_sources),
        }
        return result

    @staticmethod
    def _fallback(reason: str) -> dict[str, Any]:
        return {
            "kgf_business_unit": "UNKNOWN",
            "kgf_ai_confidence": 0.0,
            "status": "needs_review",
            "summary": "ไม่สามารถสร้างผลวิเคราะห์ที่เชื่อถือได้",
            "findings": [],
            "sources": [],
            "caveats": [reason],
        }


def build_analyst() -> tuple[Analyst, OllamaClient, Any]:
    """factory — ประกอบ LLM + VectorStore + Retriever + Analyst"""
    from src.db.vector_store import VectorStore

    llm = OllamaClient()
    store = VectorStore()
    retriever = Retriever(llm, store)
    return Analyst(retriever, llm), llm, store
