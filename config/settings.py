"""รวมศูนย์ config โหลดจาก .env — ใช้ร่วมกันทุกโมดูล"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _int(key: str, default: int) -> int:
    return int(os.getenv(key, default))


def _float(key: str, default: float) -> float:
    return float(os.getenv(key, default))


@dataclass(frozen=True)
class Settings:
    # Local LLM (Ollama)
    ollama_host: str = os.getenv("OLLAMA_HOST", "http://localhost:11434")
    llm_model: str = os.getenv("LLM_MODEL", "qwen2.5:14b-instruct")
    embed_model: str = os.getenv("EMBED_MODEL", "bge-m3")
    embed_dim: int = _int("EMBED_DIM", 1024)

    # Vector DB
    pg_host: str = os.getenv("PG_HOST", "localhost")
    pg_port: int = _int("PG_PORT", 5432)
    pg_db: str = os.getenv("PG_DB", "kgf_ai")
    pg_user: str = os.getenv("PG_USER", "kgf")
    pg_password: str = os.getenv("PG_PASSWORD", "change_me_in_prod")

    # Guardrails / RAG
    confidence_review_threshold: float = _float("CONFIDENCE_REVIEW_THRESHOLD", 0.65)
    rag_top_k: int = _int("RAG_TOP_K", 8)

    @property
    def pg_conninfo(self) -> str:
        # connect_timeout: ถ้า Postgres ล่ม ให้ fail เร็ว (5s) แทนค้างยาว
        return (
            f"host={self.pg_host} port={self.pg_port} dbname={self.pg_db} "
            f"user={self.pg_user} password={self.pg_password} connect_timeout=5"
        )


settings = Settings()

# paths ที่ใช้บ่อย
PROMPTS_DIR = ROOT / "prompts"
SCHEMAS_DIR = ROOT / "schemas"
DATA_DIR = ROOT / "data"
