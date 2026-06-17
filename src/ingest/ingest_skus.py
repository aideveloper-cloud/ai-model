"""โหลดไฟล์ SKU -> embed -> เก็บลง pgvector

ใช้งาน:
    # ไฟล์ SKU แบบ flat (CSV/JSON)
    python -m src.ingest.ingest_skus --file data/raw/skus.csv

    # price list ประตู/รั้ว (Excel หลายชีต/หลายชั้นราคา)
    python -m src.ingest.ingest_skus --file Gate_Price_List.xlsx --source gate

    # ตรวจการ parse โดยไม่ต้องเปิด Ollama/Postgres (เขียน CSV ให้ตรวจ)
    python -m src.ingest.ingest_skus --file Gate_Price_List.xlsx --source gate \
        --dry-run --dump-csv data/raw/gates_normalized.csv
"""
from __future__ import annotations

import argparse
import sys

# Windows console ใช้ cp1252 เป็น default — บังคับ UTF-8 เพื่อพิมพ์ภาษาไทยได้
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from src.ingest.sku_loader import SkuRecord, load_skus


def _load(source: str, path: str) -> list[SkuRecord]:
    if source == "gate":
        from src.ingest.gate_price_loader import load_gate_price_list

        return load_gate_price_list(path)
    return load_skus(path)


def _dump_csv(records: list[SkuRecord], path: str) -> None:
    import csv

    # รวมทุก field key ที่โผล่ (เรียงตามที่พบครั้งแรก)
    field_keys: list[str] = []
    for r in records:
        for k in r.fields:
            if k not in field_keys:
                field_keys.append(k)
    cols = ["sku_code", "name", "business_unit", *field_keys]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in records:
            w.writerow(
                [r.sku_code, r.name, r.business_unit, *[r.fields.get(k, "") for k in field_keys]]
            )


def _summary(records: list[SkuRecord]) -> None:
    from collections import Counter

    by_bu = Counter(r.business_unit for r in records)
    by_type = Counter(r.fields.get("gate_type", r.fields.get("หมวด", "-")) for r in records)
    by_section = Counter(r.fields.get("ประเภท", "-") for r in records)
    print(f"      รวม {len(records)} รายการ")
    print(f"      ตาม BU: {dict(by_bu)}")
    print(f"      ตามประเภท: {dict(by_type)}")
    print(f"      ตามหมวด: {dict(by_section)}")

    # data-quality: ขนาดซ้ำแต่ราคาต่าง (size ไม่ใช่ unique key)
    seen: dict[str, str] = {}
    dups: list[tuple[str, str]] = []
    for r in records:
        size = str(r.fields.get("ขนาด", ""))
        if not size:
            continue
        key = f"{r.fields.get('ประเภท','')}|{size}"
        if key in seen:
            dups.append((seen[key], r.sku_code))
        else:
            seen[key] = r.sku_code
    if dups:
        print(f"      ⚠ พบ {len(dups)} คู่ที่ 'ประเภท+ขนาด' ซ้ำ (เก็บแยกตาม source #):")
        for a, b in dups[:10]:
            print(f"         {a} ↔ {b}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest KGF knowledge base into pgvector")
    parser.add_argument("--file", required=True, help="path ไฟล์ข้อมูล (CSV/JSON/XLSX)")
    parser.add_argument(
        "--source",
        choices=["generic", "gate"],
        default="generic",
        help="generic = SKU flat (default); gate = price list ประตู/รั้ว (Excel)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="parse + สรุป (+CSV ถ้าระบุ) โดยไม่แตะ Ollama/Postgres",
    )
    parser.add_argument("--dump-csv", default=None, help="เขียน normalized CSV ไว้ตรวจสอบ")
    args = parser.parse_args()

    print(f"[1/4] อ่านไฟล์ {args.file} (source={args.source}) ...")
    records = _load(args.source, args.file)
    _summary(records)

    if args.dump_csv:
        _dump_csv(records, args.dump_csv)
        print(f"      เขียน normalized CSV -> {args.dump_csv}")

    if args.dry_run:
        print("[dry-run] ข้ามการ embed/เก็บ DB — ตรวจผลการ parse ได้จาก CSV ด้านบน")
        if records:
            print("\n--- ตัวอย่างบริบทที่จะถูก embed (record แรก) ---")
            print(records[0].to_content())
        return 0

    # ---- ทางจริง: ต้องมี Ollama + Postgres ----
    from src.db.vector_store import VectorStore
    from src.llm.ollama_client import OllamaClient

    print("[2/4] เชื่อม Vector DB + สร้าง schema ...")
    store = VectorStore()
    store.init_schema()

    print("[3/4] สร้าง embeddings (Local LLM) + เก็บลง DB ...")
    llm = OllamaClient()
    for i, rec in enumerate(records, 1):
        embedding = llm.embed(rec.to_content())
        store.upsert(
            sku_code=rec.sku_code,
            business_unit=rec.business_unit,
            content=rec.to_content(),
            metadata=rec.to_metadata(),
            embedding=embedding,
        )
        if i % 10 == 0 or i == len(records):
            print(f"      {i}/{len(records)}")

    total = store.count()
    llm.close()
    store.close()
    print(f"[4/4] เสร็จสิ้น — คลังความรู้มีทั้งหมด {total} รายการ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
