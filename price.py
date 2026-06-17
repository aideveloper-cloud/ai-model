"""CLI สำหรับ W6 Pricing Estimator

ใช้งาน:
    # ถามด้วยภาษาธรรมชาติ (ต้องเปิด Ollama)
    python price.py "บานเลื่อนเหล็ก สูง 2 เมตร กว้าง 4 รางคู่ รวมติดตั้ง 2 บาน"

    # คิดราคาตรงจาก params (ไม่ต้องใช้ LLM) — เหมาะกับทดสอบ/ระบบเรียกตรง
    python price.py --params '{"items":[{"subcategory":"บานเลื่อนเหล็ก","height_m":2,"width_m":4,"rail":"double","scope":"installed","quantity":2}]}'
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from config.settings import DATA_DIR, settings
from src.pricing.estimator import PricingEstimator, build_price_book, new_pricing_run_id


def _print_human(out: dict) -> None:
    print(f"\n  Pricing Run: {out['kgf_pricing_run_id']}  |  BU: {out['kgf_business_unit']}  |  "
          f"confidence: {out['kgf_ai_confidence']:.2f}  |  status: {out['status']}")
    print(f"\n  {out['summary']}\n")
    for i, li in enumerate(out["line_items"], 1):
        up = f"{li['unit_price']:,}" if li["unit_price"] is not None else "—"
        lt = f"{li['line_total']:,}" if li["line_total"] is not None else "ประเมินไม่ได้"
        print(f"  {i}. {li['subcategory']} {li['height_m']}×{li['width_m']} "
              f"[{li['rail']}/{li['scope']}] x{li['quantity']}")
        print(f"     ราคา/หน่วย {up}  →  รวม {lt}   ({li['status']}, conf {li['confidence']:.2f})")
        if li.get("basis"):
            print(f"     └ อ้างอิง: {', '.join(li['basis'])}")
        for c in li.get("caveats", []):
            print(f"     ⚠ {c}")
    if out["grand_total"] is not None:
        print(f"\n  รวมทั้งสิ้น: {out['grand_total']:,} บาท")
    if out["needs_human_review"]:
        print("\n  ⚠ ต้องให้คนตรวจสอบ/ยืนยันก่อนเสนอลูกค้า (Human-in-the-Loop)")


def main() -> int:
    parser = argparse.ArgumentParser(description="KGF W6 Pricing Estimator")
    parser.add_argument("query", nargs="?", help="คำถามราคาภาษาธรรมชาติ")
    parser.add_argument("--params", help="JSON params ตรง (ข้าม LLM)")
    parser.add_argument("--file", default=None, help="ไฟล์ราคา (default: data/raw หรือระบุเอง)")
    parser.add_argument("--json", action="store_true", help="พิมพ์ JSON ดิบ")
    args = parser.parse_args()

    source = args.file or str(DATA_DIR / "raw" / "Gate_Price_List.xlsx")
    book = build_price_book(source)
    run_id = new_pricing_run_id(datetime.now().strftime("%Y%m%d"))

    if args.params:
        items = json.loads(args.params).get("items", [])
        estimator = PricingEstimator(book)
        out = estimator.estimate_project(items, run_id)
    else:
        if not args.query:
            parser.error("ต้องระบุ query หรือ --params")
        from src.llm.ollama_client import OllamaClient

        llm = OllamaClient()
        estimator = PricingEstimator(book, llm=llm)
        try:
            out = estimator.estimate_from_query(args.query, run_id)
        finally:
            llm.close()

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        _print_human(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
