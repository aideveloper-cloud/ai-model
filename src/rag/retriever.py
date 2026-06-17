"""RAG retriever — แปลงคำถามเป็น embedding แล้วดึงบริบท SKU ที่เกี่ยวข้อง"""
from __future__ import annotations

from src.db.vector_store import SkuHit, VectorStore
from src.llm.ollama_client import OllamaClient


class Retriever:
    def __init__(self, llm: OllamaClient, store: VectorStore) -> None:
        self.llm = llm
        self.store = store

    def retrieve(
        self,
        question: str,
        top_k: int | None = None,
        business_unit: str | None = None,
    ) -> list[SkuHit]:
        q_emb = self.llm.embed(question)
        return self.store.search(q_emb, top_k=top_k, business_unit=business_unit)

    @staticmethod
    def to_context_block(hits: list[SkuHit]) -> str:
        """รวม hits เป็นบล็อก CONTEXT ที่ป้อนให้ LLM (พร้อม provenance)"""
        if not hits:
            return "(ไม่พบบริบทที่เกี่ยวข้องในคลังความรู้)"
        blocks = []
        for h in hits:
            blocks.append(f"[{h.sku_code} | {h.business_unit}]\n{h.content}")
        return "\n\n---\n\n".join(blocks)
