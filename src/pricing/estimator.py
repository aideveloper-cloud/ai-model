"""W6 Pricing Estimator — orchestrate: (LLM ถอดคำถาม) -> Price Engine -> output schema

แยกชัดเจน:
  - estimate_project(items)     : deterministic ล้วน (เทสต์ได้โดยไม่ต้องใช้ LLM)
  - estimate_from_query(query)  : ใช้ LLM ถอดคำถามก่อน แล้วเรียก estimate_project
ตัวเลขราคาทั้งหมดมาจาก Price Engine — LLM ไม่แตะตัวเลข
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from config.settings import PROMPTS_DIR, settings
from src.pricing.price_book import Estimate, PriceBook

# ประตู/รั้ว = BU5 Construction
_BU = "BU5"


def _num(v: Any) -> float | None:
    """แปลงเป็น float อย่างปลอดภัย — LLM อาจคืน None/ข้อความ"""
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def new_pricing_run_id(date_str: str) -> str:
    """รหัสเวอร์ชันการประเมิน เช่น PR-20260604-a1b2c3d4

    date_str: 'YYYYMMDD' — ส่งเข้ามาจากภายนอกเพื่อให้ deterministic/ทดสอบได้
    """
    return f"PR-{date_str}-{uuid.uuid4().hex[:8]}"


class PricingEstimator:
    def __init__(self, price_book: PriceBook, llm: Any | None = None) -> None:
        self.book = price_book
        self.llm = llm

    # ---- deterministic core ----
    def estimate_project(
        self, items: list[dict[str, Any]], pricing_run_id: str,
        agent_source: str = "w5_pricing/direct-params",
    ) -> dict[str, Any]:
        line_items: list[dict[str, Any]] = []
        confidences: list[float] = []
        needs_review = False
        grand_total = 0
        total_is_valid = True

        for it in items:
            qty = int(it.get("quantity", 1) or 1)
            h, w = _num(it.get("height_m")), _num(it.get("width_m"))
            if h is None or w is None:
                # LLM ถอดขนาดไม่ครบ — ไม่ประเมิน (กันการเดา) ให้คนตรวจ
                est = Estimate(
                    status="insufficient", price=None,
                    rail=it.get("rail", "single"), scope=it.get("scope", "bare"),
                    subcategory=it.get("subcategory") or it.get("gate_type") or "?",
                    height_m=h, width_m=w, method="ระบุขนาดไม่ครบ (สูง/กว้าง)",
                    confidence=0.0, caveats=["ต้องระบุความสูงและความกว้างให้ครบ"],
                )
            else:
                est = self.book.estimate(
                    width_m=w, height_m=h,
                    subcategory=it.get("subcategory"),
                    gate_type=it.get("gate_type"),
                    rail=it.get("rail", "single"),
                    scope=it.get("scope", "bare"),
                )
            unit_price = est.price
            line_total = unit_price * qty if unit_price is not None else None
            if line_total is None:
                total_is_valid = False
                needs_review = True
            else:
                grand_total += line_total

            if est.status not in ("exact",) or est.confidence < settings.confidence_review_threshold:
                needs_review = True

            confidences.append(est.confidence)
            line_items.append({
                "subcategory": est.subcategory,
                "height_m": est.height_m,
                "width_m": est.width_m,
                "rail": est.rail,
                "scope": est.scope,
                "quantity": qty,
                "unit_price": unit_price,
                "line_total": line_total,
                "status": est.status,
                "confidence": est.confidence,
                "method": est.method,
                "basis": est.basis,
                "caveats": est.caveats,
            })

        overall_conf = round(min(confidences), 3) if confidences else 0.0
        status = self._roll_up_status(line_items, needs_review)
        return {
            "kgf_pricing_run_id": pricing_run_id,
            "kgf_agent_source": agent_source,
            "kgf_business_unit": _BU,
            "kgf_ai_confidence": overall_conf,
            "status": status,
            "currency": "THB",
            "line_items": line_items,
            "grand_total": grand_total if total_is_valid else None,
            "needs_human_review": needs_review,
            "summary": self._summary(line_items, grand_total if total_is_valid else None),
        }

    @staticmethod
    def _roll_up_status(line_items: list[dict[str, Any]], needs_review: bool) -> str:
        statuses = {li["status"] for li in line_items}
        if statuses == {"exact"} and not needs_review:
            return "exact"
        if "insufficient" in statuses or "out_of_range" in statuses:
            return "needs_review"
        if "ambiguous" in statuses:
            return "needs_review"
        if "interpolated" in statuses:
            return "interpolated"
        return "needs_review" if needs_review else "exact"

    @staticmethod
    def _summary(line_items: list[dict[str, Any]], grand_total: int | None) -> str:
        n = len(line_items)
        if grand_total is None:
            return f"ประเมิน {n} รายการ — มีบางรายการประเมินไม่ได้ ต้องให้คนตรวจ"
        return f"ประเมิน {n} รายการ รวม {grand_total:,} บาท (ราคาอ้างอิง ก่อนยืนยัน)"

    # ---- LLM-assisted ----
    def estimate_from_query(self, query: str, pricing_run_id: str) -> dict[str, Any]:
        if self.llm is None:
            raise RuntimeError("ต้องมี LLM client สำหรับ estimate_from_query")
        agent_source = f"w5_pricing/{settings.llm_model}"
        items = self._extract_items(query)
        if not items:
            return {
                "kgf_pricing_run_id": pricing_run_id, "kgf_agent_source": agent_source,
                "kgf_business_unit": _BU,
                "kgf_ai_confidence": 0.0, "status": "insufficient", "currency": "THB",
                "line_items": [], "grand_total": None, "needs_human_review": True,
                "summary": "ถอดคำถามไม่ได้ ต้องระบุประเภท/ขนาดให้ชัด",
            }
        return self.estimate_project(items, pricing_run_id, agent_source=agent_source)

    def _extract_items(self, query: str) -> list[dict[str, Any]]:
        prompt = (PROMPTS_DIR / "pricing_extractor_prompt.md").read_text(encoding="utf-8")
        prompt = prompt.replace("{รายการหมวดที่อนุญาต}", ", ".join(self.book.subcategories()))
        out = self.llm.chat_json(prompt, query)
        return out.get("items", []) if isinstance(out, dict) else []


def build_price_book(source_file: str | Path) -> PriceBook:
    """โหลด Price Book จากไฟล์ราคาประตู (xlsx)"""
    from src.ingest.gate_price_loader import load_gate_price_list

    return PriceBook.from_records(load_gate_price_list(source_file))
