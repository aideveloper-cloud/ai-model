"""Human-in-the-Loop staging store (Postgres)

ผลจาก W5 ที่จะกลายเป็น Quotation ต้องลง "ตารางพัก" รอคนอนุมัติก่อนเสมอ
(กฎ Roadmap ข้อ 4: งานการเงินต้องมีคนอนุมัติ) — AI ห้ามเขียนเข้า ERPNext ตรง

สถานะ: pending -> approved | rejected (เปลี่ยนได้ครั้งเดียว จาก pending เท่านั้น)
"""
from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from config.settings import settings

_DDL = """
CREATE TABLE IF NOT EXISTS kgf_w5_staging (
    id              BIGSERIAL PRIMARY KEY,
    pricing_run_id  TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending',
    business_unit   TEXT,
    grand_total     BIGINT,
    needs_review    BOOLEAN,
    payload         JSONB NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at      TIMESTAMPTZ,
    decided_by      TEXT,
    reject_reason   TEXT,
    quotation_ref   TEXT
)
"""


class StagingError(Exception):
    """ใช้แยกกรณี not-found / สถานะไม่ถูกต้อง ให้ service map เป็น HTTP code ได้"""

    def __init__(self, code: str, message: str) -> None:
        self.code = code  # not_found | already_decided
        super().__init__(message)


class StagingStore:
    def __init__(self, conninfo: str | None = None) -> None:
        self.conninfo = conninfo or settings.pg_conninfo

    def _conn(self) -> psycopg.Connection:
        return psycopg.connect(self.conninfo, row_factory=dict_row)

    def init_schema(self) -> None:
        with self._conn() as c:
            c.execute(_DDL)
            c.execute("CREATE INDEX IF NOT EXISTS idx_w5_staging_status ON kgf_w5_staging(status)")

    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._conn() as c:
            return c.execute(
                """
                INSERT INTO kgf_w5_staging
                    (pricing_run_id, status, business_unit, grand_total, needs_review, payload)
                VALUES (%s, 'pending', %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    payload.get("kgf_pricing_run_id"),
                    payload.get("kgf_business_unit"),
                    payload.get("grand_total"),
                    payload.get("needs_human_review"),
                    Jsonb(payload),
                ),
            ).fetchone()

    def get(self, staging_id: int) -> dict[str, Any]:
        with self._conn() as c:
            row = c.execute("SELECT * FROM kgf_w5_staging WHERE id = %s", (staging_id,)).fetchone()
        if row is None:
            raise StagingError("not_found", f"ไม่พบ staging id {staging_id}")
        return row

    def list(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._conn() as c:
            if status:
                rows = c.execute(
                    "SELECT * FROM kgf_w5_staging WHERE status = %s ORDER BY created_at DESC LIMIT %s",
                    (status, limit),
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT * FROM kgf_w5_staging ORDER BY created_at DESC LIMIT %s", (limit,)
                ).fetchall()
        return rows

    def _decide(
        self, staging_id: int, new_status: str, decided_by: str, reason: str | None = None
    ) -> dict[str, Any]:
        with self._conn() as c:
            row = c.execute(
                """
                UPDATE kgf_w5_staging
                SET status = %s, decided_at = now(), decided_by = %s, reject_reason = %s
                WHERE id = %s AND status = 'pending'
                RETURNING *
                """,
                (new_status, decided_by, reason, staging_id),
            ).fetchone()
            if row is not None:
                return row
            # ไม่ได้อัปเดต — แยกว่าไม่มี หรือถูกตัดสินไปแล้ว
            existing = c.execute(
                "SELECT status FROM kgf_w5_staging WHERE id = %s", (staging_id,)
            ).fetchone()
        if existing is None:
            raise StagingError("not_found", f"ไม่พบ staging id {staging_id}")
        raise StagingError(
            "already_decided",
            f"staging id {staging_id} ถูกตัดสินไปแล้ว (status={existing['status']})",
        )

    def approve(self, staging_id: int, decided_by: str) -> dict[str, Any]:
        return self._decide(staging_id, "approved", decided_by)

    def reject(self, staging_id: int, decided_by: str, reason: str) -> dict[str, Any]:
        return self._decide(staging_id, "rejected", decided_by, reason=reason)
