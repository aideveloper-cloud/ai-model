"""W5 Pricing Agent — HTTP service ที่ n8n เรียกใช้

n8n เป็นแค่ orchestrator: ยิง HTTP มา -> ได้ JSON ที่ validate แล้ว + guardrails ครบ
สมองราคา (Price Engine + LLM) อยู่ในนี้ทั้งหมด (in-house owns the AI agent)

Flow ครบ (Human-in-the-Loop):
  /w5/price       -> ดูราคาเฉยๆ (ไม่ลง staging)
  /w5/quotation   -> คิดราคา + ลงตารางพัก (pending) รอคนอนุมัติ
  /w5/staging     -> Front-end/n8n ดึงรายการรออนุมัติ
  /w5/staging/{id}/approve|reject  -> คนตัดสิน (AI ไม่เขียน ERPNext ตรง)

รัน: uvicorn src.service.app:app --host 0.0.0.0 --port 8000   (docs: /docs)
ตั้ง env W5_API_TOKEN=... เพื่อบังคับ header X-API-Key (ถ้าไม่ตั้ง = เปิด dev mode)
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from typing import Any

import httpx
import jsonschema
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from config.settings import DATA_DIR, SCHEMAS_DIR
from src.pricing.estimator import PricingEstimator, build_price_book, new_pricing_run_id
from src.staging.store import StagingError, StagingStore

_SCHEMA = json.loads((SCHEMAS_DIR / "pricing_output.schema.json").read_text(encoding="utf-8"))
_PRICE_FILE = str(DATA_DIR / "raw" / "Gate_Price_List.xlsx")
_API_TOKEN = os.getenv("W5_API_TOKEN")  # ถ้าตั้งไว้ = บังคับ auth

app = FastAPI(
    title="KGF W5 Pricing Agent",
    description="AI Pricing/Quotation agent (W5) — deterministic pricing + LLM extraction + HITL staging",
    version="1.1.0",
)

# โหลดครั้งเดียวตอน start
_book = build_price_book(_PRICE_FILE)
_staging = StagingStore()


@app.on_event("startup")
def _startup() -> None:
    _staging.init_schema()


# ---------- auth (optional) ----------
def require_token(x_api_key: str | None = Header(default=None)) -> None:
    if _API_TOKEN and x_api_key != _API_TOKEN:
        raise HTTPException(status_code=401, detail="invalid or missing X-API-Key")


# ---------- models ----------
class LineItemIn(BaseModel):
    subcategory: str | None = None
    gate_type: str | None = None
    height_m: float | None = None
    width_m: float | None = None
    rail: str = "single"
    scope: str = "bare"
    quantity: int = 1


class PriceRequest(BaseModel):
    query: str | None = Field(None, description="คำถามราคาภาษาไทย (ใช้ LLM ถอด)")
    items: list[LineItemIn] | None = Field(None, description="params ตรง (ข้าม LLM)")


class ApproveIn(BaseModel):
    decided_by: str = Field(..., description="ผู้อนุมัติ (ชื่อ/อีเมล)")


class RejectIn(BaseModel):
    decided_by: str
    reason: str = Field(..., description="เหตุผลที่ปฏิเสธ")


# ---------- core compute ----------
def _compute(req: PriceRequest) -> dict[str, Any]:
    if not req.query and not req.items:
        raise HTTPException(status_code=422, detail="ต้องส่ง query หรือ items อย่างใดอย่างหนึ่ง")
    run_id = new_pricing_run_id(datetime.now().strftime("%Y%m%d"))
    t0 = time.time()

    if req.items:
        out = PricingEstimator(_book).estimate_project([it.model_dump() for it in req.items], run_id)
    else:
        from src.llm.ollama_client import OllamaClient

        llm = OllamaClient()
        try:
            out = PricingEstimator(_book, llm=llm).estimate_from_query(req.query, run_id)  # type: ignore[arg-type]
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise HTTPException(
                status_code=503,
                detail=f"Local LLM (Ollama) ไม่ตอบสนอง — ตรวจว่า ollama serve รันอยู่ ({e})",
            )
        finally:
            llm.close()

    try:
        jsonschema.validate(out, _SCHEMA)
    except jsonschema.ValidationError as e:
        raise HTTPException(status_code=500, detail=f"output ไม่ผ่าน schema: {e.message}")

    out["_meta"] = {"latency_ms": round((time.time() - t0) * 1000)}
    return out


# ---------- routes ----------
@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "skus_loaded": len(_book.variants),
            "auth": "on" if _API_TOKEN else "off (dev)"}


@app.get("/w5/subcategories")
def subcategories() -> dict[str, list[str]]:
    return {"subcategories": _book.subcategories()}


@app.post("/w5/price", dependencies=[Depends(require_token)])
def price(req: PriceRequest) -> dict[str, Any]:
    """คิดราคา/ดูราคา — ไม่ลง staging (ใช้สำหรับ lookup)"""
    out = _compute(req)
    _log_execution(out, req, staged=False)
    return out


@app.post("/w5/quotation", dependencies=[Depends(require_token)])
def quotation(req: PriceRequest) -> dict[str, Any]:
    """คิดราคา + ลงตารางพัก (pending) รอคนอนุมัติ — ขั้นแรกของ Human-in-the-Loop"""
    out = _compute(req)
    rec = _staging.create(out)
    _log_execution(out, req, staged=True, staging_id=rec["id"])
    return {"staging_id": rec["id"], "status": rec["status"], "result": out}


@app.get("/w5/staging", dependencies=[Depends(require_token)])
def list_staging(status: str | None = None, limit: int = 50) -> dict[str, Any]:
    return {"items": _staging.list(status=status, limit=limit)}


@app.get("/w5/staging/{staging_id}", dependencies=[Depends(require_token)])
def get_staging(staging_id: int) -> dict[str, Any]:
    try:
        return _staging.get(staging_id)
    except StagingError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/w5/staging/{staging_id}/approve", dependencies=[Depends(require_token)])
def approve(staging_id: int, body: ApproveIn) -> dict[str, Any]:
    try:
        return _staging.approve(staging_id, body.decided_by)
    except StagingError as e:
        raise HTTPException(status_code=404 if e.code == "not_found" else 409, detail=str(e))


@app.post("/w5/staging/{staging_id}/reject", dependencies=[Depends(require_token)])
def reject(staging_id: int, body: RejectIn) -> dict[str, Any]:
    try:
        return _staging.reject(staging_id, body.decided_by, body.reason)
    except StagingError as e:
        raise HTTPException(status_code=404 if e.code == "not_found" else 409, detail=str(e))


# ---------- execution log (W5 DoD) ----------
def _log_execution(out: dict[str, Any], req: PriceRequest, staged: bool,
                   staging_id: int | None = None) -> None:
    log_dir = DATA_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "run_id": out.get("kgf_pricing_run_id"),
        "agent_source": out.get("kgf_agent_source"),
        "bu": out.get("kgf_business_unit"),
        "status": out.get("status"),
        "confidence": out.get("kgf_ai_confidence"),
        "needs_review": out.get("needs_human_review"),
        "grand_total": out.get("grand_total"),
        "staged": staged,
        "staging_id": staging_id,
        "input": req.model_dump(exclude_none=True),
    }
    with open(log_dir / "w5_executions.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
