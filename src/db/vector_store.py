"""จัดการ Postgres + pgvector — สร้าง schema, upsert SKU, semantic search.

ตาราง kgf_sku_kb เก็บคลังความรู้ 100 SKU (Pareto) เป็นบริบทอ้างอิงของ RAG
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import psycopg
from pgvector.psycopg import register_vector

from config.settings import settings


@dataclass
class SkuHit:
    sku_code: str
    business_unit: str
    content: str
    metadata: dict[str, Any]
    distance: float


class VectorStore:
    def __init__(self, conninfo: str | None = None) -> None:
        self.conn = psycopg.connect(conninfo or settings.pg_conninfo, autocommit=True)
        self.conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        register_vector(self.conn)

    def init_schema(self) -> None:
        self.conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS kgf_sku_kb (
                sku_code      TEXT PRIMARY KEY,
                business_unit TEXT NOT NULL,
                content       TEXT NOT NULL,
                metadata      JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                embedding     vector({settings.embed_dim}),
                updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        # ดัชนีสำหรับ cosine similarity + filter ตาม BU
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_sku_kb_embedding "
            "ON kgf_sku_kb USING hnsw (embedding vector_cosine_ops)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_sku_kb_bu ON kgf_sku_kb (business_unit)"
        )

    def upsert(
        self,
        sku_code: str,
        business_unit: str,
        content: str,
        metadata: dict[str, Any],
        embedding: list[float],
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO kgf_sku_kb (sku_code, business_unit, content, metadata, embedding, updated_at)
            VALUES (%s, %s, %s, %s, %s, now())
            ON CONFLICT (sku_code) DO UPDATE SET
                business_unit = EXCLUDED.business_unit,
                content       = EXCLUDED.content,
                metadata      = EXCLUDED.metadata,
                embedding     = EXCLUDED.embedding,
                updated_at    = now()
            """,
            (sku_code, business_unit, content, psycopg.types.json.Jsonb(metadata), embedding),
        )

    def search(
        self,
        query_embedding: list[float],
        top_k: int | None = None,
        business_unit: str | None = None,
    ) -> list[SkuHit]:
        top_k = top_k or settings.rag_top_k
        params: list[Any] = [query_embedding]
        where = ""
        if business_unit:
            where = "WHERE business_unit = %s"
            params.append(business_unit)
        params.append(top_k)
        rows = self.conn.execute(
            f"""
            SELECT sku_code, business_unit, content, metadata,
                   embedding <=> %s AS distance
            FROM kgf_sku_kb
            {where}
            ORDER BY distance ASC
            LIMIT %s
            """,
            tuple(params),
        ).fetchall()
        return [
            SkuHit(sku_code=r[0], business_unit=r[1], content=r[2], metadata=r[3], distance=r[4])
            for r in rows
        ]

    def count(self) -> int:
        return self.conn.execute("SELECT count(*) FROM kgf_sku_kb").fetchone()[0]

    def close(self) -> None:
        self.conn.close()
